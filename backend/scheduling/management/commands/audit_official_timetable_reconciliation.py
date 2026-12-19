import json
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from academics.models import Section
from common.models import TimeSlot
from scheduling.management.commands.build_official_timetable_import import (
    NON_CLASS_MARKERS,
    WEEKDAY_NAMES,
    Command as WorkbookBuilder,
    section_key,
)
from scheduling.models import TimetableVersion
from scheduling.services.timetable_import import parse
from scheduling.source_cells import classify_source_cell


class Command(BaseCommand):
    help = 'Read-only source-cell reconciliation of an official timetable workbook and its import candidate.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--candidate', required=True)
        parser.add_argument('--context-version-id', required=True)
        parser.add_argument('--json-report', required=True)
        parser.add_argument('--review-workbook', required=True)

    def handle(self, *args, **options):
        try:
            context = TimetableVersion.objects.select_related('timetable').get(
                pk=options['context_version_id'])
        except (TimetableVersion.DoesNotExist, ValueError) as exc:
            raise CommandError('Context timetable version was not found.') from exc
        source_path, candidate_path = Path(options['source']), Path(options['candidate'])
        if not source_path.is_file() or not candidate_path.is_file():
            raise CommandError('Source workbook and generated candidate workbook must both exist.')

        source_wb = load_workbook(source_path, data_only=True, read_only=False)
        candidate_wb = load_workbook(candidate_path, data_only=True, read_only=True)
        source_slots_by_start = defaultdict(list)
        for slot in TimeSlot.objects.filter(template__institution=context.timetable.institution).select_related('template'):
            source_slots_by_start[(slot.start_time.hour, slot.start_time.minute)].append(slot)
        if 'Timetable Import' not in candidate_wb.sheetnames:
            raise CommandError('Candidate is missing the Timetable Import worksheet.')

        section_index = defaultdict(list)
        for section in Section.objects.filter(semester=context.timetable.semester):
            section_index[section_key(section.name)].append(section)
            if section.name.upper().endswith('(LE)'):
                section_index[section_key(section.name[:-4])].append(section)

        mapping_sheet = candidate_wb['Import Mapping Review']
        mapping_rows = list(mapping_sheet.iter_rows(min_row=2, values_only=True))
        cell_reviews = {(str(row[0] or ''), str(row[3] or '')): row for row in mapping_rows if row[3]}
        section_review_sheets = {str(row[0]) for row in mapping_rows if row[8] == 'SECTION_MAPPING'}
        excluded_sheet = candidate_wb['Non-Course Activities']
        excluded_refs = {(str(row[0] or ''), str(row[3] or '')): row
                         for row in excluded_sheet.iter_rows(min_row=2, values_only=True)}
        annotation_refs = {}
        if 'Source Annotations' in candidate_wb.sheetnames:
            annotation_sheet = candidate_wb['Source Annotations']
            annotation_rows = list(annotation_sheet.iter_rows(min_row=2, values_only=True))
            annotation_refs = {(str(row[0] or ''), str(row[3] or '')): row
                               for row in annotation_rows if row[3]}

        coverage = []
        expected_output_sources = []
        source_allocations = 0
        source_grid_cells_scanned = 0
        source_kind_counts = Counter()
        for source_sheet in source_wb.worksheets:
            sheet_name = source_sheet.title
            matched_sections = section_index.get(section_key(sheet_name), [])
            day_rows = [(row, str(source_sheet.cell(row, 2).value or '').strip().upper())
                        for row in range(1, min(source_sheet.max_row, 20) + 1)
                        if str(source_sheet.cell(row, 2).value or '').strip().upper()[:3]
                        in {'MON', 'TUE', 'WED', 'THU', 'FRI'}]
            merged_ranges = list(source_sheet.merged_cells.ranges)
            if len(matched_sections) != 1:
                for row, day_abbr in day_rows:
                    for col in range(3, 11):
                        if any(rng.min_row == row and rng.min_col < col <= rng.max_col
                               for rng in merged_ranges):
                            continue
                        cell = source_sheet.cell(row, col)
                        raw = '' if cell.value is None else str(cell.value).strip()
                        kind = classify_source_cell(cell.value)
                        source_grid_cells_scanned += 1
                        source_kind_counts[kind] += 1
                        if kind == 'BLANK':
                            continue
                        span = max((rng.max_col - rng.min_col + 1 for rng in merged_ranges
                                    if rng.min_row == row and rng.min_col == col), default=1)
                        source_allocations += 1
                        coverage.append({
                            'source_sheet': sheet_name, 'section': None,
                            'day': WEEKDAY_NAMES[['MON', 'TUE', 'WED', 'THU', 'FRI'].index(day_abbr[:3])],
                            'cell': source_sheet.cell(row, col).coordinate,
                            'source_value': raw, 'period_span': span,
                            'status': 'SECTION_MAPPING_REVIEW',
                            'issue': 'SECTION_MAPPING',
                            'detail': 'No unique section record exists in the selected semester scope.'})
                continue

            section = matched_sections[0]
            from academics.weekly_off import get_section_weekly_off_policy
            weekly_off = get_section_weekly_off_policy(
                section, context.timetable.academic_session, context.timetable.semester)
            for row, day_abbr in day_rows:
                day = WEEKDAY_NAMES[['MON', 'TUE', 'WED', 'THU', 'FRI'].index(day_abbr[:3])]
                weekday = ['MON', 'TUE', 'WED', 'THU', 'FRI'].index(day_abbr[:3])
                day_status = ('WEEKLY_OFF' if weekly_off
                              and weekly_off.policy_type == 'WEEKLY_OFF'
                              and weekly_off.weekday == weekday else 'TEACHING_DAY')
                for col in range(3, 11):
                    cell = source_sheet.cell(row, col)
                    merged_owner = next((rng for rng in merged_ranges
                                         if rng.min_row == row and rng.min_col < col <= rng.max_col), None)
                    source_grid_cells_scanned += 1
                    if merged_owner:
                        coverage.append({
                            'source_sheet': sheet_name, 'section': section.name, 'day': day,
                            'cell': cell.coordinate, 'source_value': str(cell.value or '').strip(),
                            'period_span': 0, 'status': 'MERGED_CONTINUATION',
                            'official_day_status': day_status,
                            'issue': 'MERGED_CELL_CONTINUATION',
                            'detail': f'Covered by merged source cell {source_sheet.cell(row, merged_owner.min_col).coordinate}.'})
                        continue
                    raw = '' if cell.value is None else str(cell.value).strip()
                    header_start = WorkbookBuilder.parse_start_time(source_sheet.cell(6, col).value)
                    header_slots = source_slots_by_start.get(header_start or (), [])
                    is_break_slot = len(header_slots) == 1 and header_slots[0].is_break
                    kind = classify_source_cell(cell.value, is_break_slot=is_break_slot)
                    source_kind_counts[kind] += 1
                    span = max((rng.max_col - rng.min_col + 1 for rng in merged_ranges
                                if rng.min_row == row and rng.min_col == col), default=1)
                    ref = (sheet_name, cell.coordinate)
                    base = {'source_sheet': sheet_name, 'section': section.name, 'day': day,
                            'cell': cell.coordinate, 'source_value': raw, 'period_span': span,
                            'official_day_status': day_status}
                    if kind == 'BLANK':
                        coverage.append({**base, 'status': 'BLANK', 'issue': '',
                                         'detail': 'Blank source cell; no timetable activity or LIB annotation.'})
                        continue
                    if kind == 'LUNCH_OR_BREAK_SLOT':
                        annotation = annotation_refs.get(ref)
                        coverage.append({**base, 'status': 'LUNCH_OR_BREAK_SLOT', 'issue': '',
                                         'source_annotation_preserved': bool(annotation),
                                         'detail': 'Institutional break/lunch slot; not a class, LIB annotation, or weekly OFF-day policy.'})
                        continue
                    source_allocations += 1
                    if kind == 'LIB_FREE_PERIOD':
                        annotation = annotation_refs.get(ref)
                        annotation_kind = str(annotation[5] or '') if annotation else ''
                        coverage.append({**base, 'status': 'FREE_PERIOD',
                                         'issue': 'SOURCE_ONLY_LIB',
                                         'source_annotation_preserved': annotation_kind == 'LIB_FREE_PERIOD',
                                         'detail': ('LIB is a free-period source annotation; no offering, faculty, room, or import row is created.'
                                                    if annotation_kind == 'LIB_FREE_PERIOD' else
                                                    'LIB is a free-period source annotation, but the candidate workbook did not preserve it in Source Annotations.')})
                        continue
                    if kind == 'INSTITUTIONAL_MARKER':
                        annotation = annotation_refs.get(ref)
                        coverage.append({**base, 'status': 'INSTITUTIONAL_MARKER',
                                         'source_annotation_preserved': bool(annotation),
                                         'detail': 'Lunch/institutional marker, not a LIB free period or course allocation.'})
                        continue
                    if ref in excluded_refs:
                        excluded = excluded_refs[ref]
                        coverage.append({**base, 'status': 'NON_COURSE_ACTIVITY',
                                         'issue': 'EXCLUDED_NON_COURSE_ACTIVITY',
                                         'detail': str(excluded[5] or '')})
                    elif ref in cell_reviews:
                        review = cell_reviews[ref]
                        coverage.append({**base, 'status': 'MAPPING_REVIEW',
                                         'issue': str(review[8] or ''),
                                         'detail': str(review[9] or '')})
                    else:
                        expected_output_sources.append(base)

        import_sheet = candidate_wb['Timetable Import']
        import_iter = import_sheet.iter_rows(min_row=2, values_only=True)
        headers = [str(cell.value or '').strip() for cell in import_sheet[1]]
        import_rows = [dict(zip(headers, row)) for row in import_iter]
        if len(import_rows) != len(expected_output_sources):
            raise CommandError(
                f'Source/output reconciliation count mismatch: {len(expected_output_sources)} '
                f'source allocations expect import rows, candidate contains {len(import_rows)}.')

        provenance = {}
        for index, (source, import_row) in enumerate(zip(expected_output_sources, import_rows), start=2):
            source['output_row'] = index
            source['output_section'] = str(import_row.get('Section') or '')
            source['course_code'] = str(import_row.get('Course Code') or '')
            source['employee_code'] = str(import_row.get('Employee Code') or '')
            source['time_slot'] = str(import_row.get('Time Slot') or '')
            source['room'] = str(import_row.get('Room No.') or '')
            provenance[index] = source

        preview_version = TimetableVersion(pk=uuid.uuid4(), timetable=context.timetable)
        preview, _ = parse(preview_version, import_rows)
        errors_by_row = {int(item['row']): item for item in preview.get('errors', []) if item.get('row')}
        preview_by_row = {int(item['row']): item for item in preview.get('rows', []) if item.get('row')}
        conflict_review = []
        proposed = []
        for output_row, source in provenance.items():
            parsed = preview_by_row.get(output_row, {})
            error = errors_by_row.get(output_row)
            state = parsed.get('status', 'UNVERIFIED')
            coverage.append({**{key: source[key] for key in (
                'source_sheet', 'section', 'day', 'cell', 'course_code', 'source_value',
                'period_span', 'output_row', 'time_slot', 'room', 'employee_code',
                'official_day_status')},
                'status': 'IMPORT_VALID' if state == 'VALID' else 'IMPORT_INVALID',
                'issue': (error or {}).get('code', ''),
                'detail': (error or {}).get('message', parsed.get('message', ''))})
            if error:
                conflict = {**{key: source.get(key) for key in (
                    'source_sheet', 'section', 'day', 'cell', 'course_code', 'source_value',
                    'period_span', 'output_row', 'time_slot', 'room', 'employee_code',
                    'official_day_status')},
                    'category': error.get('code', 'UNKNOWN'),
                    'detail': error.get('message', '')}
                conflicting_row = error.get('conflicting_row')
                conflict['conflicting_input_row'] = conflicting_row
                conflict['conflicting_source'] = provenance.get(int(conflicting_row), {}) if conflicting_row else {}
                conflict_review.append(conflict)
                proposed.append({**conflict, 'proposal': self._proposal(error.get('code')),
                                 'approval_or_evidence_required': self._evidence(error.get('code'))})

        coverage_counts = Counter(item['status'] for item in coverage)
        source_counts = Counter()
        for sheet in source_wb.worksheets:
            source_counts[sheet.title] = sum(item['source_sheet'] == sheet.title for item in coverage)
        unresolved_mapping = [dict(sheet=str(row[0] or ''), section=str(row[1] or ''),
                                   day=str(row[2] or ''), cell=str(row[3] or ''),
                                   source_value=str(row[4] or ''), course_code=str(row[5] or ''),
                                   faculty_name=str(row[6] or ''), employee_code=str(row[7] or ''),
                                   issue=str(row[8] or ''), detail=str(row[9] or ''))
                             for row in mapping_rows]
        coverage_by_ref = {(item['source_sheet'], item['cell']): item for item in coverage}
        for item in unresolved_mapping:
            source_item = coverage_by_ref.get((item['sheet'], item['cell']))
            if source_item:
                item['source_value'] = source_item['source_value']
                item['period_span'] = source_item['period_span']
        resolved_faculty = self._sheet_records(candidate_wb, 'Resolved Faculty Mapping Audit')
        resolved_rooms = self._sheet_records(candidate_wb, 'Resolved Room Mapping Audit')
        faculty_reviews = [row for row in unresolved_mapping if 'FACULTY' in row['issue']]
        course_reviews = [row for row in unresolved_mapping
                          if 'COURSE' in row['issue'] or 'METADATA' in row['issue']]
        section_sheet_reviews = [row for row in unresolved_mapping if 'SECTION' in row['issue']]
        section_reviews = [item for item in coverage if item['status'] == 'SECTION_MAPPING_REVIEW']
        for item in coverage:
            if item['status'] in {'MAPPING_REVIEW', 'SECTION_MAPPING_REVIEW'}:
                proposed.append({
                    'source_sheet': item['source_sheet'], 'section': item.get('section'),
                    'day': item['day'], 'cell': item['cell'], 'source_value': item['source_value'],
                    'category': item['issue'], 'detail': item['detail'],
                    'proposal': self._mapping_proposal(item['issue']),
                    'approval_or_evidence_required': self._mapping_evidence(item['issue']),
                })
        non_course_counts = Counter(str(row[4] or '') for row in excluded_sheet.iter_rows(min_row=2, values_only=True))
        annotation_counts = Counter(str(row[5] or '') for row in annotation_refs.values())
        report = {
            'report_type': 'read_only_official_timetable_reconciliation',
            'source_workbook': str(source_path), 'candidate_workbook': str(candidate_path),
            'context_version_id': str(context.pk),
            'source_sheets': len(source_wb.sheetnames),
            'source_allocation_cells': source_allocations,
            'source_grid_cells_scanned': source_grid_cells_scanned,
            'source_cell_kind_counts': dict(source_kind_counts),
            'source_annotation_counts': dict(annotation_counts),
            'coverage_status_counts': dict(coverage_counts),
            'coverage_by_source_sheet': dict(source_counts),
            'import_rows': len(import_rows), 'preview_valid': preview.get('valid', 0),
            'preview_invalid': preview.get('invalid', 0),
            'validation_error_codes': dict(Counter(error.get('code', 'UNKNOWN')
                                                    for error in preview.get('errors', []))),
            'non_course_activity_counts': dict(non_course_counts),
            'faculty_mapping_review_count': len(faculty_reviews),
            'resolved_faculty_mapping_count': len(resolved_faculty),
            'course_metadata_review_count': len(course_reviews),
            'section_mapping_review_count': len(section_sheet_reviews),
            'section_mapping_unresolved_allocation_count': len(section_reviews),
            'resolved_room_mapping_count': len(resolved_rooms),
            'resolved_faculty_mappings': resolved_faculty,
            'resolved_room_mappings': resolved_rooms,
            'mapping_review': unresolved_mapping,
            'coverage': coverage,
            'conflict_review': conflict_review,
            'proposed_corrections_for_review': proposed,
            'import_ready': (preview.get('invalid', 0) == 0 and not unresolved_mapping
                             and coverage_counts.get('SECTION_MAPPING_REVIEW', 0) == 0),
            'safety': 'Read-only audit; no timetable, master-data, policy, or production records were changed.'}

        json_path = Path(options['json_report'])
        workbook_path = Path(options['review_workbook'])
        json_path.parent.mkdir(parents=True, exist_ok=True)
        workbook_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
        self._write_review_workbook(workbook_path, coverage, faculty_reviews, resolved_faculty,
                                    course_reviews, section_reviews, resolved_rooms,
                                    conflict_review, proposed)
        self.stdout.write(json.dumps({
            'json_report': str(json_path), 'review_workbook': str(workbook_path),
            'source_allocation_cells': source_allocations,
            'coverage_status_counts': dict(coverage_counts),
            'import_rows': len(import_rows), 'valid': preview.get('valid', 0),
            'invalid': preview.get('invalid', 0), 'import_ready': report['import_ready'],
        }, indent=2))

    @staticmethod
    def _proposal(code):
        return {
            'FACULTY_CLASH': 'Compare both official source entries; only an approved faculty/time correction can resolve a genuine overlap.',
            'ROOM_CLASH': 'Compare both official source entries; confirm the canonical room or approve a room/time correction.',
            'PRACTICAL_BLOCK_INCOMPLETE': 'Verify the source merge and approved CourseOffering block size; do not split or weaken the practical requirement.',
            'ROOM_TYPE_MISMATCH': 'Reconcile the official room against Room type and CourseOffering requirements; do not substitute silently.',
            'FIXED_ROOM_RESERVED': 'Confirm the fixed-room reservation policy against the official allocation and obtain authorization for any exception.',
        }.get(code, 'Resolve the source-to-master-data discrepancy using an authoritative record.')

    @staticmethod
    def _evidence(code):
        return {
            'FACULTY_CLASH': 'Department-approved correction naming the class to move or the verified replacement faculty.',
            'ROOM_CLASH': 'Approved room/time correction and confirmation of room availability.',
            'PRACTICAL_BLOCK_INCOMPLETE': 'Official block schedule or written approval of the required practical block length.',
            'ROOM_TYPE_MISMATCH': 'Room inventory/room type confirmation and offering room requirement.',
            'FIXED_ROOM_RESERVED': 'Reservation owner approval or corrected official room assignment.',
        }.get(code, 'Official timetable correction or signed master-data confirmation.')

    @staticmethod
    def _mapping_proposal(issue):
        return {
            'SECTION_MAPPING': 'Identify the exact active Section record for this source sheet, or obtain an approved master-data setup decision.',
            'COURSE_METADATA_UNMATCHED': 'Match the source metadata to an official course and activity-type record; do not infer a substitute.',
            'FACULTY_EMPLOYEE_CODE_MAPPING': 'Verify the named instructor against the authoritative faculty roster and record one unique employee code.',
            'ROOM_NOT_SPECIFIED': 'Verify the room from the official signed timetable/source record; do not infer one.',
        }.get(issue, 'Resolve using the authoritative source and master record; do not substitute silently.')

    @staticmethod
    def _mapping_evidence(issue):
        return {
            'SECTION_MAPPING': 'Official section list for the semester and confirmation of the source-sheet-to-section identity.',
            'COURSE_METADATA_UNMATCHED': 'Official course metadata/approved offering record including course code and activity type.',
            'FACULTY_EMPLOYEE_CODE_MAPPING': 'HR/faculty roster showing the exact employee ID for the named instructor.',
            'ROOM_NOT_SPECIFIED': 'Official room assignment for the referenced source cell.',
        }.get(issue, 'Authoritative academic or master-data evidence plus administrator approval where required.')

    @staticmethod
    def _sheet_records(workbook, name):
        if name not in workbook.sheetnames:
            return []
        sheet = workbook[name]
        headers = [str(cell.value or '').strip().lower().replace(' ', '_') for cell in sheet[1]]
        return [dict(zip(headers, row)) for row in sheet.iter_rows(min_row=2, values_only=True)]

    @staticmethod
    def _write_review_workbook(path, coverage, faculty, resolved_faculty, courses,
                               sections, resolved_rooms, conflicts, proposed):
        workbook = Workbook()
        workbook.remove(workbook.active)
        sheets = [
            ('Source Coverage', coverage, ['source_sheet', 'section', 'day', 'cell', 'source_value',
             'period_span', 'status', 'issue', 'detail', 'output_row', 'course_code', 'employee_code', 'time_slot', 'room']),
            ('Faculty Mapping Review', faculty, ['sheet', 'section', 'day', 'cell', 'source_value',
             'faculty_name', 'employee_code', 'issue', 'detail']),
            ('Resolved Faculty Mappings', resolved_faculty, list(resolved_faculty[0].keys())
             if resolved_faculty else ['No verified mappings']),
            ('Course Metadata Review', courses, ['sheet', 'section', 'day', 'cell', 'source_value',
             'course_code', 'issue', 'detail']),
            ('Section Mapping Review', sections, ['sheet', 'section', 'day', 'cell', 'source_value', 'issue', 'detail']),
            ('Resolved Room Mappings', resolved_rooms, list(resolved_rooms[0].keys())
             if resolved_rooms else ['No verified mappings']),
            ('Conflict Review', conflicts, ['source_sheet', 'section', 'day', 'cell', 'course_code',
             'source_value', 'category', 'detail', 'output_row', 'conflicting_input_row', 'conflicting_source']),
            ('Proposed Corrections', proposed, ['source_sheet', 'section', 'day', 'cell', 'course_code',
             'category', 'detail', 'proposal', 'approval_or_evidence_required']),
        ]
        for title, records, keys in sheets:
            sheet = workbook.create_sheet(title)
            sheet.append([key.replace('_', ' ').title() for key in keys])
            for record in records:
                sheet.append([json.dumps(record.get(key), ensure_ascii=False, default=str)
                              if isinstance(record.get(key), (dict, list, tuple))
                              else record.get(key) for key in keys])
        for sheet in workbook.worksheets:
            sheet.freeze_panes = 'A2'
            sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='17365D')
                cell.alignment = Alignment(wrap_text=True)
            for column in sheet.columns:
                letter = column[0].column_letter
                sheet.column_dimensions[letter].width = min(
                    58, max(12, max(len(str(cell.value or '')) for cell in column) + 2))
        workbook.save(path)
