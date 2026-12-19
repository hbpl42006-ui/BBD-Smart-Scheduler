import json
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from academics.models import CourseOffering, Section
from academics.weekly_off import get_section_weekly_off_policy
from common.models import TimeSlot
from scheduling.models import ScheduleEntry, TimetableVersion
from scheduling.solver.service import preflight_generation
from scheduling.weekdays import WEEKDAY_NAMES


class Command(BaseCommand):
    help = 'Generate a read-only, source-aware report of timetable generation preflight blockers.'

    def add_arguments(self, parser):
        parser.add_argument('--version-id', action='append', required=True)
        parser.add_argument('--output', required=True)
        parser.add_argument('--source-workbook')
        parser.add_argument('--offering-reconciliation')

    def handle(self, *args, **options):
        versions = []
        for version_id in options['version_id']:
            try:
                version = TimetableVersion.objects.select_related('timetable').get(pk=version_id)
            except (TimetableVersion.DoesNotExist, ValueError) as exc:
                raise CommandError(f'Unknown timetable version: {version_id}') from exc
            versions.append(version)

        source = self._read_source(options.get('source_workbook'))
        offering_evidence = self._read_offering_reconciliation(options.get('offering_reconciliation'))
        results = []
        for version in versions:
            fill = preflight_generation(version, {'mode': 'FILL_GAPS'})
            rebuild = preflight_generation(version, {'mode': 'REBUILD_UNLOCKED'})
            errors = fill.get('errors', [])
            results.append({
                'version': {'id': str(version.pk), 'number': version.version_no,
                            'status': version.status, 'entry_count': version.entries.count()},
                'preflight_by_mode': {
                    'FILL_GAPS': self._counts(errors),
                    'REBUILD_UNLOCKED': self._counts(rebuild.get('errors', [])),
                },
                'findings': [self._enrich(version, error, source, offering_evidence) for error in errors],
            })

        unique = {}
        for item in results:
            for finding in item['findings']:
                key = finding['root_cause_key']
                unique.setdefault(key, finding)
        categories = Counter(item['category'] for item in unique.values())
        report = {
            'report_type': 'generation_preflight_blocker_reconciliation',
            'generated_at': timezone.now().isoformat(),
            'read_only': True,
            'database_mutations': False,
            'source_workbook': source['source'],
            'related_offering_reconciliation': offering_evidence.get('source'),
            'versions': results,
            'unique_root_cause_count': len(unique),
            'unique_root_causes_by_category': dict(categories),
            'independent_correction_actions_minimum': self._minimum_actions(list(unique.values())),
            'caveats': [
                'The available workbook is a revised conversion explicitly marked NOT IMPORT READY; it is corroborating worksheet evidence, not a substitute for the original signed/official workbook.',
                'FILL_GAPS preserves all current entries; REBUILD_UNLOCKED preserves only locked/out-of-scope entries.',
                'A blocker disappearing in REBUILD_UNLOCKED means the unlocked source rows would be rebuilt, not that their academic issue is approved or corrected.',
                'No candidate allocation is applied by this audit. Alternative placements require a reviewed generation preview.',
            ],
        }
        output = Path(options['output']).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        self.stdout.write(json.dumps({
            'output': str(output), 'versions': [r['version'] for r in results],
            'unique_root_cause_count': report['unique_root_cause_count'],
            'unique_root_causes_by_category': report['unique_root_causes_by_category'],
            'minimum_independent_correction_actions': report['independent_correction_actions_minimum'],
        }, indent=2))

    @staticmethod
    def _counts(errors):
        counts = Counter(item.get('code', 'UNKNOWN') for item in errors)
        return {'error_count': len(errors), 'by_code': dict(counts)}

    @staticmethod
    def _read_source(path):
        if not path:
            return {'source': None, 'sheets': {}}
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            raise CommandError(f'Unable to read source workbook {path}: {exc}') from exc
        return {'source': str(path), 'sheets': {name: workbook[name] for name in workbook.sheetnames}}

    @staticmethod
    def _read_offering_reconciliation(path):
        if not path:
            return {'source': None, 'items': {}}
        try:
            payload = json.loads(Path(path).expanduser().read_text(encoding='utf-8'))
        except Exception as exc:
            raise CommandError(f'Unable to read offering reconciliation {path}: {exc}') from exc
        return {'source': str(path), 'items': {str(item.get('offering_id')): item
                                               for item in payload.get('proposed_items', [])}}

    def _enrich(self, version, error, source, offering_evidence):
        code = error.get('code')
        offering_id = error.get('course_offering_id')
        offering = (CourseOffering.objects.select_related('course', 'section')
                    .filter(pk=offering_id).first()) if offering_id else None
        entry_ids = set(error.get('source_entry_ids') or [])
        if error.get('entry_id'):
            entry_ids.add(error['entry_id'])
        if not entry_ids and offering:
            entry_ids.update(str(value) for value in ScheduleEntry.objects.filter(
                version=version, course_offering=offering).values_list('pk', flat=True))
        entries = list(ScheduleEntry.objects.filter(version=version, pk__in=entry_ids)
                       .select_related('section', 'course_offering__course', 'start_slot__template', 'room')
                       .prefetch_related('faculty_assignments__faculty').order_by('weekday', 'start_slot__order'))
        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION' and error.get('entry_id'):
            entry = next((row for row in entries if str(row.pk) == str(error['entry_id'])), None)
            if entry:
                policy = get_section_weekly_off_policy(entry.section, version.timetable.academic_session,
                                                       version.timetable.semester)
                error = {**error, 'official_off_day': WEEKDAY_NAMES[policy.weekday] if policy else None,
                         'locked': entry.locked}
        section = (entries[0].section if entries else offering.section if offering else
                   Section.objects.filter(pk=error.get('section_id')).first())
        section_name = section.name if section else error.get('section')
        evidence = self._source_evidence(section_name, error, source)
        root_key, category = self._root_key(error, entries)
        return {
            'category': category, 'code': code, 'root_cause_key': root_key,
            'version_id': str(version.pk), 'source_record': error,
            'offering': self._offering_data(offering),
            'offering_reconciliation_evidence': offering_evidence['items'].get(str(offering_id)),
            'section_offerings': self._section_offerings(section, version, source, offering_evidence)
                if code == 'SECTION_WEEKLY_CAPACITY_EXCEEDED' and section else [],
            'entries': [self._entry_with_alternatives(version, row, error)
                        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION' else self._entry_data(row)
                        for row in entries],
            'source_evidence': evidence,
            'cause_assessment': self._cause_assessment(code, error, entries, evidence),
            'proposed_correction': self._proposal(code, error, entries),
            'approval_required': True,
            'historical_version_impact': 'No historical timetable is edited by this report; CourseOffering changes require version-scoped approval because offerings may be referenced by v1-v5.',
        }

    @staticmethod
    def _offering_data(offering):
        if not offering:
            return None
        faculty = list(offering.faculties.select_related('faculty').values_list(
            'faculty__id', 'faculty__name', 'faculty__employee_code', 'role'))
        return {'id': str(offering.pk), 'course_code': offering.course.code,
                'course_name': offering.course.name, 'section': offering.section.name,
                'weekly_periods': offering.weekly_periods, 'active': offering.active,
                'activity_type': offering.default_class_type,
                'required_block_size': offering.required_block_size,
                'allow_remainder_period': offering.allow_remainder_period,
                'faculty': [{'id': str(fid), 'name': name, 'employee_code': employee, 'role': role}
                            for fid, name, employee, role in faculty]}

    def _section_offerings(self, section, version, source, offering_evidence):
        scheduled = defaultdict(list)
        for row in ScheduleEntry.objects.filter(version=version, section=section).select_related(
                'course_offering__course', 'start_slot').prefetch_related('faculty_assignments__faculty'):
            scheduled[row.course_offering_id].append(self._entry_data(row))
        result = []
        for offering in CourseOffering.objects.filter(section=section, active=True).select_related(
                'course', 'section').prefetch_related('faculties__faculty').order_by('course__code', 'default_class_type'):
            item = self._offering_data(offering)
            item['scheduled_periods'] = sum(entry['block_length'] for entry in scheduled[offering.pk])
            item['scheduled_entries'] = scheduled[offering.pk]
            item['official_course_list_evidence'] = self._course_list_evidence(section.name, offering.course.code, source)
            item['offering_reconciliation_evidence'] = offering_evidence['items'].get(str(offering.pk))
            result.append(item)
        return result

    @staticmethod
    def _course_list_evidence(section_name, course_code, source):
        normalized = ''.join(c for c in str(section_name or '').upper() if c.isalnum())
        normalized = normalized.replace('CSAI', 'CSEAI').replace('IOTBC', 'CSEIOTBC')
        sheet = next((value for name, value in source['sheets'].items()
                      if ''.join(c for c in name.upper() if c.isalnum()) == normalized), None)
        if sheet is None:
            return {'status': 'NOT_MATCHED'}
        for row in range(1, sheet.max_row + 1):
            if str(sheet.cell(row, 3).value or '').strip().upper() == str(course_code).upper():
                return {'status': 'COURSE_LISTED', 'sheet': sheet.title, 'row': row,
                        'course_name': str(sheet.cell(row, 4).value or '').strip(),
                        'credit_value': sheet.cell(row, 2).value,
                        'note': 'The worksheet course list does not itself establish weekly period requirements.'}
        return {'status': 'COURSE_NOT_FOUND_IN_SHEET', 'sheet': sheet.title}

    @staticmethod
    def _entry_data(entry):
        slots = list(TimeSlot.objects.filter(template=entry.start_slot.template,
                    order__gte=entry.start_slot.order).order_by('order')[:entry.block_length])
        assignments = entry.faculty_assignments.select_related('faculty').all()
        end = slots[-1].end_time.isoformat() if slots else None
        return {'id': str(entry.pk), 'offering_id': str(entry.course_offering_id),
                'section_id': str(entry.section_id), 'section': entry.section.name,
                'course_code': entry.course_offering.course.code,
                'weekday': entry.weekday, 'day': WEEKDAY_NAMES[entry.weekday],
                'start_slot_id': str(entry.start_slot_id), 'start': entry.start_slot.start_time.isoformat(),
                'end': end, 'slot_labels': [slot.label for slot in slots],
                'block_length': entry.block_length, 'room_id': str(entry.room_id) if entry.room_id else None,
                'room': entry.room.code if entry.room_id else None,
                'faculty': [{'id': str(a.faculty_id), 'name': a.faculty.name,
                             'employee_code': a.faculty.employee_code, 'role': a.role} for a in assignments],
                'locked': entry.locked, 'entry_type': entry.entry_type}

    def _entry_with_alternatives(self, version, entry, error):
        result = self._entry_data(entry)
        block = (entry.course_offering.required_block_size
                 if entry.entry_type == 'PRACTICAL' else 1)
        group = [entry]
        if block > entry.block_length:
            rows = list(ScheduleEntry.objects.filter(
                version=version, course_offering_id=entry.course_offering_id,
                weekday=entry.weekday, entry_type='PRACTICAL'
            ).select_related('start_slot__template').prefetch_related(
                'faculty_assignments').order_by('start_slot__order'))
            target_faculty = sorted(str(a.faculty_id) for a in entry.faculty_assignments.all())
            same_resource_rows = [row for row in rows if row.room_id == entry.room_id and
                                  sorted(str(a.faculty_id) for a in row.faculty_assignments.all()) == target_faculty]
            position = next((i for i, row in enumerate(same_resource_rows) if row.pk == entry.pk), -1)
            if position >= 0:
                start = position
                while start > 0 and same_resource_rows[start - 1].start_slot.order + 1 == same_resource_rows[start].start_slot.order:
                    start -= 1
                group = same_resource_rows[start:start + block]
                if len(group) != block or group[0].pk != entry.pk or any(
                        group[i].start_slot.order + 1 != group[i + 1].start_slot.order
                        for i in range(len(group) - 1)):
                    result['alternative_slots'] = []
                    result['alternative_note'] = f'No contiguous {block}-period source block could be established; do not split this practical.'
                    return result
        if sum(row.block_length for row in group) != block:
            result['alternative_slots'] = []
            result['alternative_note'] = f'This {entry.entry_type.lower()} placement does not form its required {block}-period block.'
            return result

        from scheduling.services.validation import validate_entry
        excluded_day = error.get('weekday', entry.weekday)
        slots = list(entry.start_slot.template.slots.filter(is_break=False).order_by('order'))
        faculty_ids = [str(a.faculty_id) for a in entry.faculty_assignments.all()]
        candidates = []
        blocked_by = Counter()
        for day in range(5):
            if day == excluded_day:
                continue
            for slot in slots:
                checked = list(entry.start_slot.template.slots.filter(
                    order__gte=slot.order).order_by('order')[:block])
                if len(checked) != block or any(item.is_break for item in checked) or any(
                        checked[i].end_time != checked[i + 1].start_time for i in range(block - 1)):
                    continue
                payload = {'weekday': day, 'start_slot': str(slot.pk), 'block_length': block,
                           'section': str(entry.section_id), 'course_offering': str(entry.course_offering_id),
                           'room': str(entry.room_id) if entry.room_id else None,
                           'faculty_ids': faculty_ids, 'entry_type': entry.entry_type}
                conflicts = validate_entry(version, payload, exclude=entry.pk)
                if not conflicts:
                    candidates.append({'weekday': day, 'day': WEEKDAY_NAMES[day],
                                       'start_slot_id': str(slot.pk), 'start': slot.start_time.isoformat(),
                                       'end': checked[-1].end_time.isoformat(),
                                       'slot_labels': [item.label for item in checked],
                                       'room_id': str(entry.room_id) if entry.room_id else None,
                                       'room': entry.room.code if entry.room_id else None,
                                       'faculty_ids': faculty_ids, 'moves_source_entry_ids': [str(row.pk) for row in group]})
                    if len(candidates) >= 3:
                        break
                else:
                    blocked_by.update(conflict.get('type', 'UNKNOWN') for conflict in conflicts)
            if len(candidates) >= 3:
                break
        result['alternative_slots'] = candidates
        result['candidate_blockers_when_no_option'] = dict(blocked_by) if not candidates else {}
        result['alternative_note'] = ('Candidates pass current row-level availability, overlap and room validation independently; '
                                      'a full timetable preview is still required because proposed moves can conflict with each other.'
                                      if candidates else 'No slot passed row-level validation while all other current allocations were retained; this does not prove the section is globally unschedulable because a coordinated reflow may free slots.')
        return result

    @staticmethod
    def _source_evidence(section_name, error, source):
        sheets = source['sheets']
        normalized = ''.join(c for c in str(section_name or '').upper() if c.isalnum())
        normalized = normalized.replace('CSAI', 'CSEAI').replace('IOTBC', 'CSEIOTBC')
        sheet = next((value for name, value in sheets.items()
                      if ''.join(c for c in name.upper() if c.isalnum()) == normalized), None)
        if sheet is None:
            return {'status': 'NOT_MATCHED', 'note': 'No matching section worksheet was identified.'}
        day = error.get('weekday')
        if day is None and error.get('day'):
            day = next((i for i, name in enumerate(WEEKDAY_NAMES) if name.lower() == error['day'].lower()), None)
        if day is None or not 0 <= int(day) < 5:
            return {'status': 'SHEET_MATCHED', 'sheet': sheet.title}
        target = WEEKDAY_NAMES[int(day)][:3].title()
        day_row = next((row for row in range(1, sheet.max_row + 1)
                        if str(sheet.cell(row, 2).value or '').strip().title() == target), None)
        if day_row is None:
            return {'status': 'DAY_NOT_FOUND', 'sheet': sheet.title, 'day': target}
        values = [sheet.cell(day_row, column).value for column in range(3, min(sheet.max_column, 11) + 1)]
        if error.get('code') == 'SECTION_WEEKLY_OFF_DAY_VIOLATION':
            occupied = [str(value).strip() for value in values if value and str(value).strip() not in {'L', 'U', 'N', 'C', 'H'}]
            return {'status': 'CONFIRMS_OFF_DAY' if not occupied else 'CONTAINS_SCHEDULED_ACTIVITY',
                    'sheet': sheet.title, 'day': target, 'row': day_row,
                    'official_row_values': [str(v).strip() if v is not None else None for v in values],
                    'note': 'Official worksheet row is empty apart from lunch markers.' if not occupied else 'Official worksheet contains timetable cells; manually reconcile before moving entries.'}
        return {'status': 'SHEET_AND_DAY_MATCHED', 'sheet': sheet.title,
                'day': target, 'row': day_row,
                'official_row_values': [str(v).strip() if v is not None else None for v in values]}

    @staticmethod
    def _root_key(error, entries):
        code = error.get('code', 'UNKNOWN')
        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION':
            return f"{code}:{error.get('section_id')}:{error.get('weekday')}", 'OFFICIAL_WEEKLY_OFF_DAY'
        if code == 'SECTION_WEEKLY_CAPACITY_EXCEEDED':
            return f"{code}:{error.get('section_id')}", 'SECTION_CAPACITY'
        if code in {'FIXED_PERIODS_EXCEED_REQUIREMENT', 'INVALID_SESSION_PATTERN'}:
            return f"{code}:{error.get('course_offering_id')}", code
        return f"{code}:{error.get('course_offering_id') or error.get('section_id')}", code

    @staticmethod
    def _cause_assessment(code, error, entries, evidence):
        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION':
            source_confirms = evidence.get('status') == 'CONFIRMS_OFF_DAY'
            return ('Saved timetable allocation conflicts with the official OFF-day mapping; the provided official workbook row is blank.'
                    if source_confirms else 'Saved allocation conflicts with the configured official OFF day; workbook evidence needs manual confirmation.')
        if code == 'SECTION_WEEKLY_CAPACITY_EXCEEDED':
            return ('Active CourseOffering requirements exceed available teaching capacity after accounting for the OFF day. '
                    'Suspected extra lecture offerings from prior reconciliation are not excluded without academic approval.')
        if code == 'FIXED_PERIODS_EXCEED_REQUIREMENT':
            unlocked = sum(not row.locked for row in entries)
            locked = sum(row.locked for row in entries)
            return (f"Preflight mode preserves {len(entries)} rows ({locked} locked, {unlocked} unlocked) whose total periods exceed the offering requirement. "
                    'In FILL_GAPS, unlocked rows are preserved too; this does not prove the underlying requirement is wrong.')
        if code == 'INVALID_SESSION_PATTERN':
            return 'The remaining requirement is smaller than the configured practical block and cannot form a valid block; source rows/configuration must be reconciled, not split.'
        return 'Requires manual record and source review.'

    @staticmethod
    def _proposal(code, error, entries):
        if code == 'SECTION_WEEKLY_OFF_DAY_VIOLATION':
            return {'action': 'Review each affected allocation and schedule it on a non-OFF weekday in a validated slot; keep the OFF-day mapping unchanged.',
                    'entries_to_review': [str(row.pk) for row in entries]}
        if code == 'SECTION_WEEKLY_CAPACITY_EXCEEDED':
            return {'action': 'Reconcile offering-by-offering against the official workbook; request version-scoped academic approval for any exclusion or authorized capacity change.',
                    'shortfall_periods': max(0, error.get('remaining_periods', 0) - error.get('available_periods', 0))}
        if code == 'FIXED_PERIODS_EXCEED_REQUIREMENT':
            return {'action': 'Review source rows and actual generation mode. Do not delete/unlock automatically; approve an explicit draft-only reallocation if rows are stale or duplicated.',
                    'excess_periods': abs(error.get('remaining_periods', 0))}
        if code == 'INVALID_SESSION_PATTERN':
            return {'action': 'Review the offering weekly periods, preserved practical entries and block-size configuration; only an academic approval can authorize a remainder or requirement correction.'}
        return {'action': 'Manual review required.'}

    @staticmethod
    def _minimum_actions(findings):
        return {
            'off_day_allocation_groups': sum(x['category'] == 'OFFICIAL_WEEKLY_OFF_DAY' for x in findings),
            'capacity_sections': sum(x['category'] == 'SECTION_CAPACITY' for x in findings),
            'over_requirement_offerings': sum(x['category'] == 'FIXED_PERIODS_EXCEED_REQUIREMENT' for x in findings),
            'invalid_practical_patterns': sum(x['category'] == 'INVALID_SESSION_PATTERN' for x in findings),
            'note': 'Count is a minimum number of distinct review/correction groups, not permission to apply changes. One OFF-day group may require several individual entry moves.'}
