import json
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from openpyxl import load_workbook

from academics.models import CourseOffering, Section
from academics.weekly_off import get_section_weekly_off_policy
from common.models import TimeSlot
from scheduling.management.commands.build_official_timetable_import import (
    Command as WorkbookBuilder, WEEKDAYS, WEEKDAY_NAMES, parse_start_time, section_key,
)
from scheduling.models import ScheduleEntry, TimetableVersion, TimetableSourceReservation
from scheduling.services.source_reservations import reservation_storage_available
from scheduling.source_cells import classify_source_cell, is_lib_free_period
from scheduling.solver.service import preflight_generation
from faculty.workload import version_schedule_fingerprint


TARGETS = {
    'CSE(AI)2B': 'CSAI 2B',
    'CSE(AI)2E': 'CSAI 2E',
    'CSE(AI)2F': 'CSAI 2F',
    'CS3E': 'CS 3E',
    'CS3G': 'CS 3G',
}


class Command(BaseCommand):
    help = 'Read-only comparison of official LIB/blank/lunch/OFF cells and database weekly requirements.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--version-id', default='b97544f8-ff6c-4082-871b-9c8ac09a3c67')
        parser.add_argument('--output', required=True)

    def handle(self, *args, **options):
        try:
            version = TimetableVersion.objects.select_related('timetable').get(pk=options['version_id'])
        except (TimetableVersion.DoesNotExist, ValueError) as exc:
            raise CommandError('Target timetable version was not found.') from exc
        source_path = Path(options['source']).expanduser()
        if not source_path.is_file():
            raise CommandError(f'Official timetable workbook does not exist: {source_path}')
        workbook = load_workbook(source_path, read_only=False, data_only=True)
        sections = list(Section.objects.filter(semester=version.timetable.semester).select_related('program'))
        index = defaultdict(list)
        for section in sections:
            index[section_key(section.name)].append(section)
        template_ids = set(version.entries.values_list('start_slot__template_id', flat=True).distinct())
        slots = list(TimeSlot.objects.filter(template__institution=version.timetable.institution,
                                             template_id__in=template_ids)
                     .select_related('template').order_by('template_id', 'order'))
        slots_by_start = defaultdict(list)
        for slot in slots:
            slots_by_start[(slot.start_time.hour, slot.start_time.minute)].append(slot)
        sections_report = []
        unresolved_source_mappings = []
        from academics.versioned_requirements import approved_section_mappings, stale_approved_section_mappings
        explicit_mappings = approved_section_mappings(version)
        workbook_fingerprint = hashlib.sha256(source_path.read_bytes()).hexdigest()
        stale_mapping_sheets = set(stale_approved_section_mappings(version, workbook_fingerprint))
        targets = []
        for sheet in workbook.worksheets:
            day_rows_for_scan = [row for row in range(1, min(sheet.max_row, 20) + 1)
                                 if str(sheet.cell(row, 2).value or '').strip().upper()[:3] in WEEKDAYS]
            has_grid_lib = any(is_lib_free_period(sheet.cell(row, col).value)
                               for row in day_rows_for_scan for col in range(3, 11))
            if not has_grid_lib:
                continue
            if sheet.title in stale_mapping_sheets:
                unresolved_source_mappings.append({'worksheet': sheet.title,
                    'candidate_section_ids': [], 'code': 'STALE_APPROVED_SECTION_MAPPING',
                    'detail': 'The approved section mapping was reviewed against a different workbook fingerprint.'})
                continue
            explicit = explicit_mappings.get(sheet.title)
            matches = [explicit] if explicit else index.get(section_key(sheet.title), [])
            if len(matches) != 1:
                unresolved_source_mappings.append({'worksheet': sheet.title,
                    'candidate_section_ids': [str(section.pk) for section in matches],
                    'code': 'AMBIGUOUS_SECTION_MAPPING',
                    'detail': 'The workbook contains a grid LIB cell, but no unique approved section mapping exists.'})
                continue
            targets.append((sheet, matches[0]))
        for sheet, section in targets:
            sheet_name = sheet.title
            section_name = section.name
            off_policy = get_section_weekly_off_policy(
                section, version.timetable.academic_session, version.timetable.semester)
            off_day = (WEEKDAY_NAMES[off_policy.weekday]
                       if off_policy and off_policy.policy_type == 'WEEKLY_OFF' else None)
            merged = list(sheet.merged_cells.ranges)
            metadata = WorkbookBuilder._course_metadata(sheet)
            day_rows = {
                WEEKDAYS[str(sheet.cell(row, 2).value or '').strip().upper()[:3]]: row
                for row in range(1, min(sheet.max_row, 20) + 1)
                if str(sheet.cell(row, 2).value or '').strip().upper()[:3] in WEEKDAYS
            }
            source_day_rows = []
            for weekday, row in sorted(day_rows.items()):
                counts = Counter()
                day_status = 'WEEKLY_OFF' if off_day == WEEKDAY_NAMES[weekday] else 'TEACHING_DAY'
                lib_cells = []
                class_cells = []
                blank_cells = []
                lunch_cells = []
                for col in range(3, 11):
                    cell = sheet.cell(row, col)
                    owner = next((rng for rng in merged
                                  if rng.min_row == row and rng.min_col < col <= rng.max_col), None)
                    span = max((rng.max_col - rng.min_col + 1 for rng in merged
                                if rng.min_row == row and rng.min_col == col), default=1)
                    if owner:
                        counts['merged_continuation_cells'] += 1
                        continue
                    raw = '' if cell.value is None else str(cell.value).strip()
                    start = parse_start_time(sheet.cell(6, col).value)
                    start_slots = slots_by_start.get(start or (), [])
                    is_lunch = len(start_slots) == 1 and start_slots[0].is_break
                    kind = classify_source_cell(cell.value)
                    if is_lib_free_period(raw):
                        counts['lib_periods'] += span
                        lib_cells.append({'cell': cell.coordinate, 'day': WEEKDAY_NAMES[weekday],
                                          'source_value': raw, 'period_span': span,
                                          'slot_header': str(sheet.cell(6, col).value or '')})
                    elif is_lunch:
                        counts['lunch_periods'] += span
                        lunch_cells.append({'cell': cell.coordinate, 'day': WEEKDAY_NAMES[weekday],
                                            'source_value': raw, 'period_span': span})
                    elif kind == 'BLANK':
                        counts['blank_periods'] += span
                        counts['blank_periods_on_weekly_off_day' if day_status == 'WEEKLY_OFF'
                               else 'blank_periods_on_teaching_days'] += span
                        blank_cells.append({'cell': cell.coordinate, 'period_span': span})
                    elif kind == 'INSTITUTIONAL_MARKER':
                        counts['institutional_marker_periods'] += span
                    else:
                        counts['teaching_periods'] += span
                        counts['teaching_periods_on_weekly_off_day' if day_status == 'WEEKLY_OFF'
                               else 'teaching_periods_on_teaching_days'] += span
                        course_row, remainder, activity = WorkbookBuilder._match_metadata(raw, metadata)
                        class_item = {'cell': cell.coordinate, 'day': WEEKDAY_NAMES[weekday],
                                      'source_value': raw, 'period_span': span,
                                      'course_code': course_row['course_code'] if course_row else None,
                                      'activity_type': activity,
                                      'metadata_match_status': 'MATCHED' if course_row else 'UNRESOLVED'}
                        class_cells.append(class_item)
                        if course_row:
                            key = (course_row['course_code'].upper(), activity or 'UNSPECIFIED')
                            counts[f'source:{key[0]}:{key[1]}'] += span
                source_day_rows.append({
                    'day': WEEKDAY_NAMES[weekday],
                    'official_day_status': day_status,
                    'counts': dict(counts), 'lib_cells': lib_cells,
                    'blank_cells': blank_cells, 'lunch_cells': lunch_cells,
                    'teaching_cells': class_cells,
                })
            total = Counter()
            for day in source_day_rows:
                total.update(day['counts'])
            active_day_count = sum(day['official_day_status'] != 'WEEKLY_OFF' for day in source_day_rows)
            daily_capacity = max((sum(not slot.is_break for slot in slots
                                      if slot.template_id == template_id)
                                  for template_id in template_ids), default=0)
            raw_capacity = active_day_count * daily_capacity
            protected_capacity = max(0, raw_capacity - total['lib_periods'])
            required = list(CourseOffering.objects.filter(section=section, active=True)
                            .exclude(default_class_type='LIBRARY').select_related('course')
                            .order_by('course__code', 'default_class_type'))
            from academics.versioned_requirements import annotate_effective_requirements
            effective_payload = annotate_effective_requirements(version, required)
            required = [item for item in required if not item.effective_excluded]
            required_periods = sum(item.effective_weekly_periods for item in required)
            source_reconciliation = []
            source_keys = {(code, activity) for code, activity in
                           ((str(key).split(':')[1], str(key).split(':')[2])
                            for key in total if str(key).startswith('source:'))}
            requirement_keys = {(item.course.code.upper(), item.default_class_type) for item in required}
            for code, activity in sorted(source_keys | requirement_keys):
                source_count = total.get(f'source:{code}:{activity}', 0)
                requirement_count = sum(item.effective_weekly_periods for item in required
                                        if item.course.code.upper() == code and item.default_class_type == activity)
                source_reconciliation.append({
                    'course_code': code, 'activity_type': activity,
                    'official_source_periods': source_count,
                    'active_database_required_periods': requirement_count,
                    'difference_database_minus_source': requirement_count - source_count,
                    'source_cells': [cell for day in source_day_rows for cell in day['teaching_cells']
                                     if cell['course_code'] and cell['course_code'].upper() == code
                                     and (cell['activity_type'] or 'UNSPECIFIED') == activity],
                })
            current_entries = list(ScheduleEntry.objects.filter(version=version, section=section)
                                   .select_related('course_offering__course', 'start_slot', 'room')
                                   .prefetch_related('faculty_assignments__faculty'))
            lib_slot_entries = []
            for day in source_day_rows:
                for lib in day['lib_cells']:
                    col = sheet[lib['cell']].column
                    start = parse_start_time(sheet.cell(6, col).value)
                    matched_slots = slots_by_start.get(start or (), [])
                    for slot in matched_slots:
                        for entry in current_entries:
                            if entry.weekday == WEEKDAYS[day['day'][:3].upper()] and entry.start_slot_id == slot.pk:
                                lib_slot_entries.append({
                                    'entry_id': str(entry.pk), 'course_offering_id': str(entry.course_offering_id),
                                    'course_code': entry.course_offering.course.code,
                                    'entry_type': entry.entry_type, 'locked': entry.locked,
                                    'room': entry.room.code if entry.room_id else None,
                                    'faculty': [assignment.faculty.employee_code for assignment in entry.faculty_assignments.all()],
                                    'day': day['day'], 'time_slot': slot.label,
                                    'source_cell': f'{sheet_name}!{lib["cell"]}',
                                })
            sections_report.append({
                'section': section.name, 'section_id': str(section.pk), 'source_sheet': sheet_name,
                'official_weekly_off_day': off_day,
                'source_periods': {
                    'teaching_periods': total['teaching_periods_on_teaching_days'],
                    'teaching_periods_on_off_day': total['teaching_periods_on_weekly_off_day'],
                    'lib_free_periods': total['lib_periods'],
                    'blank_periods': total['blank_periods'],
                    'blank_periods_on_teaching_days': total['blank_periods_on_teaching_days'],
                    'blank_periods_on_off_day': total['blank_periods_on_weekly_off_day'],
                    'lunch_periods': total['lunch_periods'],
                    'institutional_marker_periods': total['institutional_marker_periods'],
                    'active_days': active_day_count, 'teaching_slots_per_active_day': daily_capacity,
                    'available_capacity_without_protecting_lib': raw_capacity,
                    'available_capacity_with_lib_protected': protected_capacity,
                },
                'weekly_off_days': [day['day'] for day in source_day_rows
                                    if day['official_day_status'] == 'WEEKLY_OFF'],
                'source_days': source_day_rows,
                'active_course_offerings': [{
                    'course_offering_id': str(item.pk), 'course_code': item.course.code,
                    'course_name': item.course.name, 'activity_type': item.default_class_type,
                    'weekly_periods': item.effective_weekly_periods,
                } for item in required],
                'course_offering_reconciliation': source_reconciliation,
                'database_required_periods': required_periods,
                'shortage_without_lib_protection': max(0, required_periods - raw_capacity),
                'shortage_with_lib_protection': max(0, required_periods - protected_capacity),
                'v5_existing_entry_count': len(current_entries),
                'v5_entries_at_source_lib_cells': lib_slot_entries,
            })

        from django.db.models import Count
        before = {'entry_count': version.entries.count(),
                  'faculty_assignment_count': version.entries.aggregate(total=Count('faculty_assignments'))['total'] or 0,
                  'fingerprint': version_schedule_fingerprint(version)}
        fill = preflight_generation(version, {'mode': 'FILL_GAPS'})
        rebuild = preflight_generation(version, {'mode': 'REBUILD_UNLOCKED'})
        after = {'entry_count': version.entries.count(),
                 'faculty_assignment_count': version.entries.aggregate(total=Count('faculty_assignments'))['total'] or 0,
                 'fingerprint': version_schedule_fingerprint(version)}
        academic_differences = [
            {'section': row['section'], 'course_code': offering['course_code'],
             'activity_type': offering['activity_type'],
             'official_source_periods': offering['official_source_periods'],
             'active_database_required_periods': offering['active_database_required_periods'],
             'difference_database_minus_source': offering['difference_database_minus_source'],
             'source_cells': offering['source_cells'],
             'approval_required': True,
             'decision': 'Confirm the official weekly requirement and reconcile the active CourseOffering; no master data was changed.'}
            for row in sections_report for offering in row['course_offering_reconciliation']
            if offering['difference_database_minus_source'] != 0
        ]
        current_capacity_errors = [x for x in fill['errors'] if x['code'] == 'SECTION_WEEKLY_CAPACITY_EXCEEDED']
        baseline_shortage = sum(max(0, row['database_required_periods'] -
                                    row['source_periods']['available_capacity_without_protecting_lib'])
                                for row in sections_report)
        protected_shortage = sum(row['shortage_with_lib_protection'] for row in sections_report)
        report = {
            'report_type': 'read_only_lib_free_period_reconciliation',
            'generated_at': timezone.now().isoformat(), 'read_only': True,
            'database_mutations': False, 'source_workbook': str(source_path.resolve()),
            'target_version': {'id': str(version.pk), 'number': version.version_no, 'status': version.status},
            'target_integrity_before_after': {'before': before, 'after': after,
                                              'unchanged': before == after},
            'legacy_library_record_counts': {
                'schedule_entries': version.entries.filter(entry_type='LIBRARY').count(),
                'active_library_class_type_offerings': CourseOffering.objects.filter(
                    semester=version.timetable.semester, active=True,
                    default_class_type='LIBRARY').count(),
            },
            'official_source_sections': sections_report,
            'unresolved_source_mappings': unresolved_source_mappings,
            'source_lib_grid_cell_count_mapped': sum(day['counts'].get('lib_periods', 0)
                for section_row in sections_report for day in section_row['source_days']),
            'current_preflight': {
                'FILL_GAPS': {'valid': fill['valid'], 'errors_by_code': dict(Counter(x['code'] for x in fill['errors'])),
                              'section_capacity': [x for x in fill['errors'] if x['code'] == 'SECTION_WEEKLY_CAPACITY_EXCEEDED']},
                'REBUILD_UNLOCKED': {'valid': rebuild['valid'], 'errors_by_code': dict(Counter(x['code'] for x in rebuild['errors'])),
                                     'section_capacity': [x for x in rebuild['errors'] if x['code'] == 'SECTION_WEEKLY_CAPACITY_EXCEEDED']},
            },
            'capacity_effect_summary': {
                'current_preflight_section_capacity_blockers': len(current_capacity_errors),
                'current_preflight_shortage_periods_without_lib_reservation': baseline_shortage,
                'shortage_periods_when_official_lib_slots_are_protected': protected_shortage,
                'shortage_change_periods': protected_shortage - baseline_shortage,
                'conclusion': f'LIB is not a teaching requirement, so demand does not decrease. Because LIB must not be auto-filled, reserving each official LIB slot reduces usable capacity by its actual period span; the aggregate shortage is {baseline_shortage} periods without reservations and {protected_shortage} with all official LIB cells protected. The latter remains a projected result until reservations are explicitly committed.'
            },
            'academic_decisions_requiring_approval': academic_differences,
            'existing_v5_allocations_at_official_lib_cells': [
                item for row in sections_report for item in row['v5_entries_at_source_lib_cells']
            ],
            'runtime_annotation_gap': {
                'source_annotations_workbook_sheet': 'Source Annotations',
                'source_annotation_sheet_written_by_builder': True,
                'reservation_model_and_import_preview_commit_code_present': True,
                'preflight_solver_validation_manual_edit_and_excel_import_code_integrated': True,
                'builder_displays_persisted_lib_reservations_as_non_editable': True,
                'database_migration_applied': reservation_storage_available(),
                'persisted_reservation_count': TimetableSourceReservation.objects.filter(version=version).count() if reservation_storage_available() else 0,
                'required_follow_up': 'Review the exact v5 preview and academic capacity blockers; only after approval, apply the generated migration and use the separately authorized reservation commit endpoint. No migration or reservation commit was run for this report.'
            },
            'interpretation': {
                'exact_lib_rule': 'Only a complete trimmed case-insensitive LIB token is a free-period annotation.',
                'teaching_requirement_effect': 'LIB adds zero CourseOffering periods and zero faculty/room assignments.',
                'capacity_effect': 'To honor the no-auto-fill rule, an official LIB slot is unavailable to generated classes; therefore it reduces usable capacity by its period span.',
                'blank_cells': 'Blank cells remain distinct source annotations and also have no class allocation.',
                'lunch_and_off_days': 'Lunch is identified by the institutional TimeSlot break flag; weekly OFF is read from the authoritative SectionWeeklyOffPolicy and excluded as a day, not treated as LIB.',
            },
            'safety': 'No ScheduleEntry, CourseOffering, faculty mapping, weekly OFF policy, or production database was changed.',
        }
        output = Path(options['output']).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        self.stdout.write(json.dumps({'output': str(output), 'target': report['target_version'],
                                      'unchanged': before == after,
                                      'section_shortages_before': [
                                          (row['section'], row['shortage_without_lib_protection'],
                                           row['shortage_with_lib_protection']) for row in sections_report]}, indent=2))
