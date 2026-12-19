import json
import re
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from academics.models import CourseOffering, Section
from common.course_offering_import import canonical_room_code
from common.models import TimeSlot
from faculty.models import Faculty
from rooms.models import Room
from scheduling.models import TimetableVersion
from scheduling.services.timetable_import import parse
from scheduling.services.faculty_names import faculty_name_match_kind
from scheduling.source_cells import classify_source_cell


WEEKDAYS = {'MON': 0, 'TUE': 1, 'WED': 2, 'THU': 3, 'FRI': 4}
WEEKDAY_NAMES = {0: 'Monday', 1: 'Tuesday', 2: 'Wednesday', 3: 'Thursday', 4: 'Friday'}
IMPORT_HEADERS = ['Section', 'Course Code', 'Credit', 'Employee Code', 'Faculty Name',
                  'Day', 'Time Slot', 'Room No.', 'Entry Type', 'Block Length']
NON_CLASS_MARKERS = {'', 'L', 'U', 'N', 'C', 'H'}


def norm(value):
    return re.sub(r'/+', '/', re.sub(r'\s+', '', str(value or ''))).upper()


def name_key(value):
    return re.sub(r'[^A-Z0-9]', '', str(value or '').upper())


def section_key(value):
    key = re.sub(r'[^A-Z0-9]', '', str(value or '').upper())
    for prefix, replacement in (('CSEAIBC', 'AIBC'), ('CSAIBC', 'AIBC'),
                                ('CSCCML', 'CCML'), ('CSEAI', 'CSAI'), ('CSEIOTBC', 'IOTBC'),
                                ('CSECCML', 'CCML'), ('MTECH', 'MTCSAI')):
        if key.startswith(prefix):
            key = replacement + key[len(prefix):]
            break
    return key


def canonical_faculty_name(faculty):
    linked = f'{faculty.user.first_name} {faculty.user.last_name}'.strip() if faculty.user_id else ''
    return linked or faculty.name or faculty.initials or faculty.employee_code or ''


def parse_start_time(label):
    value = str(label or '').strip().upper().replace('.', '')
    match = re.search(r'(\d{1,2})(?::(\d{2}))?\s*(AM|PM)?', value)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = match.group(3)
    if meridiem == 'PM' and hour != 12:
        hour += 12
    if meridiem == 'AM' and hour == 12:
        hour = 0
    if not meridiem and hour <= 7:
        hour += 12
    return hour, minute


class Command(BaseCommand):
    help = 'Convert the official section-grid workbook to a validated timetable-import workbook; makes no database writes.'

    def add_arguments(self, parser):
        parser.add_argument('--source', required=True)
        parser.add_argument('--faculty-workbook', required=True)
        parser.add_argument('--context-version-id', required=True,
                            help='Existing version used only for semester/institution lookup; it is not modified.')
        parser.add_argument('--output', required=True)
        parser.add_argument('--room-alias', action='append', default=[], metavar='SOURCE=ROOM',
                            help='Explicitly map a source workbook room label to one canonical database Room code.')

    def handle(self, *args, **options):
        try:
            context = TimetableVersion.objects.select_related('timetable').get(pk=options['context_version_id'])
        except (TimetableVersion.DoesNotExist, ValueError) as exc:
            raise CommandError('The context version was not found.') from exc
        source_path = Path(options['source']).expanduser()
        faculty_path = Path(options['faculty_workbook']).expanduser()
        if not source_path.is_file() or not faculty_path.is_file():
            raise CommandError('Source timetable and faculty workbook must both exist.')
        source_wb = load_workbook(source_path, data_only=True, read_only=False)
        faculty_wb = load_workbook(faculty_path, data_only=True, read_only=True)
        sections_by_key = defaultdict(list)
        for section in Section.objects.filter(semester=context.timetable.semester).select_related('program'):
            sections_by_key[section_key(section.name)].append(section)
            if section.name.upper().endswith('(LE)'):
                sections_by_key[section_key(section.name[:-4])].append(section)
        offerings = defaultdict(list)
        for item in CourseOffering.objects.filter(semester=context.timetable.semester, active=True).select_related(
                'course', 'section').prefetch_related('faculties__faculty'):
            offerings[(item.section_id, item.course.code.upper())].append(item)
        faculty_by_name, faculty_by_code, faculty_data_issues = self._faculty_index(faculty_wb)
        slot_by_start = defaultdict(list)
        all_slot_by_start = defaultdict(list)
        for slot in TimeSlot.objects.filter(template__institution=context.timetable.institution
                                            ).select_related('template').order_by('order'):
            key = (slot.start_time.hour, slot.start_time.minute)
            all_slot_by_start[key].append(slot)
            if not slot.is_break:
                slot_by_start[key].append(slot)
        room_by_code = defaultdict(list)
        for room in Room.objects.all():
            room_by_code[canonical_room_code(room.code)].append(room)
        room_aliases = {}
        for alias in options['room_alias']:
            source_code, separator, target_code = alias.partition('=')
            if not separator or not source_code.strip() or not target_code.strip():
                raise CommandError(f'Invalid --room-alias {alias!r}; expected SOURCE=ROOM.')
            target_matches = room_by_code.get(canonical_room_code(target_code.strip()), [])
            if len(target_matches) != 1 or not target_matches[0].active:
                raise CommandError(f'Room alias target {target_code.strip()!r} must identify exactly one active Room.')
            room_aliases[canonical_room_code(source_code.strip())] = target_matches[0]

        import_rows, review, excluded, source_annotations = [], list(faculty_data_issues), [], []
        faculty_reconciliations, room_reconciliations = [], []
        source_sheets, matched_sheets = 0, 0
        for sheet in source_wb.worksheets:
            match = sections_by_key.get(section_key(sheet.title), [])
            if len(match) != 1:
                if sheet.title.strip().casefold() not in {'summary', 'cover', 'read me'}:
                    review.append({'sheet': sheet.title, 'issue': 'SECTION_MAPPING',
                                   'detail': f'Expected one database section match; found {len(match)}.'})
                continue
            section = match[0]
            from academics.weekly_off import get_section_weekly_off_policy
            weekly_off = get_section_weekly_off_policy(
                section, context.timetable.academic_session, context.timetable.semester)
            source_sheets += 1
            metadata = self._course_metadata(sheet)
            if not metadata:
                review.append({'sheet': sheet.title, 'section': section.name,
                               'issue': 'COURSE_METADATA_NOT_FOUND',
                               'detail': 'No course-code/metadata/faculty roster was recognized.'})
                continue
            matched_sheets += 1
            day_rows = {str(sheet.cell(row, 2).value or '').strip().upper(): row
                        for row in range(1, min(sheet.max_row, 20) + 1)
                        if str(sheet.cell(row, 2).value or '').strip().upper()[:3] in WEEKDAYS}
            merged = [rng for rng in sheet.merged_cells.ranges]
            for day_label, row in day_rows.items():
                weekday = WEEKDAYS[day_label[:3]]
                for column in range(3, 11):
                    cell = sheet.cell(row, column)
                    raw = '' if cell.value is None else str(cell.value).strip()
                    merged_owner = next((rng for rng in merged
                                         if rng.min_row == row and rng.min_col < column <= rng.max_col), None)
                    if merged_owner:
                        source_annotations.append({
                            'sheet': sheet.title, 'section': section.name,
                            'day': day_label.title(), 'cell': cell.coordinate,
                            'source_value': raw, 'annotation_type': 'MERGED_CONTINUATION',
                            'anchor_cell': sheet.cell(row, merged_owner.min_col).coordinate,
                            'period_span': 0,
                            'official_day_status': ('WEEKLY_OFF' if weekly_off
                                                     and weekly_off.policy_type == 'WEEKLY_OFF'
                                                     and weekday == weekly_off.weekday else 'TEACHING_DAY'),
                        })
                        continue
                    block = max((rng.max_col - rng.min_col + 1 for rng in merged
                                 if rng.min_row == row and rng.min_col == column), default=1)
                    header_start = parse_start_time(sheet.cell(6, column).value)
                    header_slots = all_slot_by_start.get(header_start or (), [])
                    is_break_slot = len(header_slots) == 1 and header_slots[0].is_break
                    cell_kind = classify_source_cell(cell.value, is_break_slot=is_break_slot)
                    if cell_kind != 'SCHEDULED_ACTIVITY':
                        annotation_type = cell_kind
                        source_annotations.append({
                            'sheet': sheet.title, 'section': section.name,
                            'day': day_label.title(), 'cell': cell.coordinate,
                            'source_value': raw, 'annotation_type': annotation_type,
                            'anchor_cell': cell.coordinate, 'period_span': block,
                            'official_day_status': ('WEEKLY_OFF' if weekly_off
                                                     and weekly_off.policy_type == 'WEEKLY_OFF'
                                                     and weekday == weekly_off.weekday else 'TEACHING_DAY'),
                        })
                        continue
                    course_row, remainder, entry_type = self._match_metadata(raw, metadata)
                    if not course_row:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'activity': raw, 'issue': 'COURSE_METADATA_UNMATCHED',
                                       'detail': 'Could not uniquely map the timetable cell to its course roster metadata.'})
                        continue
                    course_code = course_row['course_code']
                    offering_options = offerings.get((section.pk, course_code.upper()), [])
                    candidates = ([item for item in offering_options
                                   if item.default_class_type == entry_type]
                                  if entry_type else list(offering_options))
                    if not entry_type and len(candidates) == 1:
                        entry_type = candidates[0].default_class_type
                    if len(candidates) != 1:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'course_code': course_code, 'activity': raw,
                                       'issue': 'COURSE_OFFERING_MAPPING',
                                       'detail': f'Expected one active {entry_type} offering; found {len(candidates)}.',
                                       'candidate_offering_ids': [str(item.pk) for item in candidates]})
                        continue
                    offering = candidates[0]
                    faculty_name = course_row['faculty_name']
                    employee_code = faculty_by_name.get(name_key(faculty_name))
                    if not employee_code:
                        assigned_faculty = list(offering.faculties.select_related('faculty').all())
                        if len(assigned_faculty) == 1:
                            assigned = assigned_faculty[0].faculty
                            if assigned.employee_code in faculty_by_code:
                                employee_code = assigned.employee_code
                                if faculty_name_match_kind(
                                        faculty_name, canonical_faculty_name(assigned)) == 'MISMATCH':
                                    faculty_reconciliations.append({
                                        'sheet': sheet.title, 'section': section.name,
                                        'day': day_label.title(), 'cell': cell.coordinate,
                                        'course_code': course_code, 'source_faculty': faculty_name,
                                        'canonical_faculty': canonical_faculty_name(assigned),
                                        'employee_code': employee_code,
                                        'basis': 'Unique faculty assigned to this active CourseOffering; employee code also exists in supplied faculty workbook.'})
                    if not employee_code:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'course_code': course_code, 'faculty_name': faculty_name,
                                       'issue': 'FACULTY_EMPLOYEE_CODE_MAPPING',
                                       'detail': 'Faculty name did not map uniquely through the supplied faculty workbook.'})
                        continue
                    faculty = faculty_by_code.get(employee_code)
                    if not faculty or not offering.faculties.filter(faculty_id=faculty.pk).exists():
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'course_code': course_code, 'faculty_name': faculty_name,
                                       'employee_code': employee_code, 'offering_id': str(offering.pk),
                                       'issue': 'OFFERING_FACULTY_MISMATCH',
                                       'detail': 'The resolved employee is not assigned to this CourseOffering.'})
                        continue
                    start = self._room_value(remainder)
                    explicit_alias = room_aliases.get(canonical_room_code(start)) if start else None
                    room_matches = ([explicit_alias] if explicit_alias else
                                    room_by_code.get(canonical_room_code(start), []) if start else [])
                    if explicit_alias:
                        room_reconciliations.append({
                            'sheet': sheet.title, 'section': section.name,
                            'day': day_label.title(), 'cell': cell.coordinate,
                            'source_room': start, 'canonical_room': explicit_alias.code,
                            'basis': 'Explicit operator-supplied --room-alias mapping.'})
                    if not room_matches and remainder:
                        suffix_room_matches = {}
                        raw_room_text = str(remainder).strip().upper()
                        parts = re.split(r'[/\-]', raw_room_text)
                        suffixes = ['/'.join(parts[offset:]) for offset in range(1, len(parts))]
                        for prefix in ('HCL', 'UGF', 'LGF', 'HR', 'CL'):
                            if raw_room_text.startswith(prefix):
                                suffixes.append(raw_room_text[len(prefix):].lstrip('/-'))
                        for suffix in suffixes:
                            suffix = self._room_value(suffix)
                            for candidate_room in room_by_code.get(canonical_room_code(suffix), []):
                                suffix_room_matches[candidate_room.pk] = candidate_room
                        if len(suffix_room_matches) == 1:
                            room_matches = list(suffix_room_matches.values())
                            room_reconciliations.append({
                                'sheet': sheet.title, 'section': section.name,
                                'day': day_label.title(), 'cell': cell.coordinate,
                                'source_room': start, 'canonical_room': room_matches[0].code,
                                'basis': 'Source room suffix uniquely matches one existing Room record.'})
                    if len(room_matches) > 1:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'room': start, 'issue': 'AMBIGUOUS_ROOM_MAPPING',
                                       'detail': f'Room code resolves to {len(room_matches)} database rooms.'})
                        continue
                    room_value = room_matches[0].code if room_matches else start
                    if section.year == 4 and not start:
                        room_value = 'ONLINE'
                    elif not room_value:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'course_code': course_code, 'issue': 'ROOM_NOT_SPECIFIED',
                                       'detail': 'An offline source cell has no parseable room.'})
                        continue
                    canonical_slots = slot_by_start.get(header_start or (), [])
                    if len(canonical_slots) != 1:
                        review.append({'sheet': sheet.title, 'section': section.name,
                                       'day': day_label.title(), 'cell': cell.coordinate,
                                       'header': sheet.cell(6, column).value,
                                       'issue': 'TIME_SLOT_MAPPING',
                                       'detail': f'Expected one canonical TimeSlot; found {len(canonical_slots)}.'})
                        continue
                    slot = canonical_slots[0]
                    row_data = {'Section': section.name, 'Course Code': course_code,
                                'Credit': course_row['credit'], 'Employee Code': employee_code,
                                'Faculty Name': canonical_faculty_name(faculty), 'Day': WEEKDAY_NAMES[weekday],
                                'Time Slot': slot.label, 'Room No.': room_value,
                                'Entry Type': entry_type, 'Block Length': block}
                    import_rows.append(row_data)

        # Use an unsaved UUID as the version key: parse performs the production
        # row validations but sees no pre-existing entries and creates nothing.
        preview_version = TimetableVersion(pk=uuid.uuid4(), timetable=context.timetable)
        preview, _ = parse(preview_version, import_rows)
        preview_errors = preview.get('errors', [])
        ready = not review and not preview_errors and bool(import_rows)
        output = Path(options['output']).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        annotation_counts = dict(Counter(item['annotation_type'] for item in source_annotations))
        self._write_workbook(output, import_rows, review, excluded, source_annotations, faculty_reconciliations,
                             room_reconciliations, preview, {
            'source': str(source_path), 'faculty_workbook': str(faculty_path),
            'context_version_id': str(context.pk), 'source_sections': source_sheets,
            'mapped_sections': matched_sheets, 'rows_generated': len(import_rows),
            'unmapped_source_items': len(review), 'non_course_activities_excluded': len(excluded),
            'source_annotation_count': len(source_annotations),
            'source_annotation_counts': annotation_counts,
            'explicit_room_aliases': {key: value.code for key, value in room_aliases.items()},
            'preview_valid': preview.get('valid', 0), 'preview_invalid': preview.get('invalid', 0),
            'import_ready': ready,
        })
        self.stdout.write(json.dumps({
            'output': str(output), 'source_sections_matched': f'{matched_sheets}/{source_sheets}',
            'timetable_rows': len(import_rows), 'preview_valid': preview.get('valid', 0),
            'preview_invalid': preview.get('invalid', 0), 'mapping_review_items': len(review),
            'excluded_non_course_activities': len(excluded), 'import_ready': ready,
            'source_annotation_counts': annotation_counts,
            'explicit_room_aliases': {key: value.code for key, value in room_aliases.items()},
            'preview_error_codes': dict(Counter(error.get('code', 'UNKNOWN') for error in preview_errors)),
        }, indent=2))

    @staticmethod
    def _faculty_index(workbook):
        sheet = workbook[workbook.sheetnames[0]]
        headers = {norm(sheet.cell(1, col).value): col for col in range(1, sheet.max_column + 1)}
        name_col = headers.get('FACULTYNAME')
        code_col = headers.get('EMPLOYEECODE')
        if not name_col or not code_col:
            raise CommandError('Faculty workbook must have Faculty Name and Employee Code columns.')
        by_name, by_code, errors = defaultdict(list), {}, []
        for row in range(2, sheet.max_row + 1):
            name = str(sheet.cell(row, name_col).value or '').strip()
            code = str(sheet.cell(row, code_col).value or '').strip()
            if name and code:
                by_name[name_key(name)].append(code)
                by_code[code] = name
        duplicated = [name for name, codes in by_name.items() if len(set(codes)) != 1]
        if duplicated:
            errors.extend({'issue': 'DUPLICATE_FACULTY_NAME', 'faculty_name_key': key,
                           'detail': 'The supplied faculty workbook maps this name to multiple employee codes.'}
                          for key in duplicated)
        return {name: codes[0] for name, codes in by_name.items() if len(set(codes)) == 1}, \
               {faculty.employee_code: faculty for faculty in Faculty.objects.filter(
                   employee_code__in=[code for codes in by_name.values() for code in codes])}, errors

    @staticmethod
    def _course_metadata(sheet):
        rows = []
        for row in range(14, min(sheet.max_row, 80) + 1):
            code = str(sheet.cell(row, 3).value or '').strip()
            name = str(sheet.cell(row, 4).value or '').strip()
            metadata = str(sheet.cell(row, 7).value or '').strip()
            faculty = str(sheet.cell(row, 9).value or '').strip()
            credit = sheet.cell(row, 2).value
            if code and metadata and faculty:
                rows.append({'row': row, 'course_code': code, 'course_name': name,
                             'metadata': norm(metadata), 'faculty_name': faculty,
                             'credit': credit})
        return rows

    @staticmethod
    def _match_metadata(raw, metadata):
        value = norm(raw)
        matches = []
        for item in metadata:
            meta = item['metadata'].rstrip('/')
            if not meta:
                continue
            if value.startswith(meta) and (len(value) == len(meta) or
                                           value[len(meta)] in '/0123456789-' or
                                           item['metadata'].endswith('/')):
                matches.append((item, len(meta)))
                continue
            # Some official grid cells abbreviate the final metadata token
            # (e.g. P/EG/AA for roster P/EG/AAD) and append the room after it.
            raw_tokens, meta_tokens = value.split('/'), meta.split('/')
            if len(raw_tokens) < len(meta_tokens) or len(meta_tokens) < 2:
                continue
            if raw_tokens[:len(meta_tokens)-1] != meta_tokens[:len(meta_tokens)-1]:
                continue
            raw_last, meta_last = raw_tokens[len(meta_tokens)-1], meta_tokens[-1]
            if len(raw_last) < 2 or not meta_last.startswith(raw_last):
                continue
            matched = '/'.join(raw_tokens[:len(meta_tokens)])
            if len(value) == len(matched) or value[len(matched)] in '/0123456789-':
                matches.append((item, len(matched)))
        if not matches:
            return None, None, None
        longest = max(length for _, length in matches)
        best = [(item, length) for item, length in matches if length == longest]
        if len(best) != 1:
            return None, None, None
        selected, raw_prefix_length = best[0]
        remainder = value[raw_prefix_length:].lstrip('/')
        kind = 'PRACTICAL' if selected['metadata'].startswith('P/') else 'LECTURE' if selected['metadata'].startswith('L/') else None
        return selected, remainder, kind

    @staticmethod
    def _room_value(remainder):
        value = re.sub(r'[^A-Z0-9-]', '', str(remainder or '').upper())
        if value.startswith('ONLINE') or value.startswith('VIRTUAL'):
            return 'ONLINE'
        return value

    @staticmethod
    def _write_workbook(output, rows, review, excluded, source_annotations, faculty_reconciliations,
                        room_reconciliations, preview, summary):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'Timetable Import'
        sheet.append(IMPORT_HEADERS)
        for item in rows:
            sheet.append([item.get(header) for header in IMPORT_HEADERS])
        review_sheet = workbook.create_sheet('Import Mapping Review')
        review_sheet.append(['Sheet', 'Section', 'Day', 'Cell', 'Source Activity', 'Course Code',
                             'Faculty Name', 'Employee Code', 'Issue', 'Details'])
        for item in review:
            review_sheet.append([item.get(key) for key in (
                'sheet', 'section', 'day', 'cell', 'activity', 'course_code',
                'faculty_name', 'employee_code', 'issue', 'detail')])
        excluded_sheet = workbook.create_sheet('Non-Course Activities')
        excluded_sheet.append(['Sheet', 'Section', 'Day', 'Cell', 'Activity', 'Reason'])
        for item in excluded:
            excluded_sheet.append([item.get(key) for key in ('sheet', 'section', 'day', 'cell', 'activity', 'reason')])
        annotations_sheet = workbook.create_sheet('Source Annotations')
        annotations_sheet.append(['Sheet', 'Section', 'Day', 'Cell', 'Source Value',
                                  'Annotation Type', 'Anchor Cell', 'Period Span', 'Official Day Status'])
        for item in source_annotations:
            annotations_sheet.append([item.get(key) for key in (
                'sheet', 'section', 'day', 'cell', 'source_value', 'annotation_type',
                'anchor_cell', 'period_span', 'official_day_status')])
        reconciliation_sheet = workbook.create_sheet('Resolved Faculty Mapping Audit')
        reconciliation_sheet.append(['Sheet', 'Section', 'Day', 'Cell', 'Course Code',
                                     'Source Faculty', 'Canonical Faculty', 'Employee Code', 'Resolution Basis'])
        for item in faculty_reconciliations:
            reconciliation_sheet.append([item.get(key) for key in (
                'sheet', 'section', 'day', 'cell', 'course_code', 'source_faculty',
                'canonical_faculty', 'employee_code', 'basis')])
        room_audit = workbook.create_sheet('Resolved Room Mapping Audit')
        room_audit.append(['Sheet', 'Section', 'Day', 'Cell', 'Source Room', 'Canonical Room', 'Resolution Basis'])
        for item in room_reconciliations:
            room_audit.append([item.get(key) for key in (
                'sheet', 'section', 'day', 'cell', 'source_room', 'canonical_room', 'basis')])
        preview_sheet = workbook.create_sheet('Import Preview')
        preview_sheet.append(['Status', 'Valid Rows', 'Invalid Rows', 'Warnings', 'Mapping Review Items', 'Excluded Non-Course Activities', 'Source Annotations'])
        preview_sheet.append(['IMPORT READY' if summary['import_ready'] else 'NOT IMPORT READY — REVIEW REQUIRED',
                              preview.get('valid', 0), preview.get('invalid', 0), preview.get('warnings', 0),
                              len(review), len(excluded), len(source_annotations)])
        preview_sheet.append(['Only the Timetable Import worksheet is intended for upload. Resolve every review item and obtain a clean application preview first.'])
        detail_sheet = workbook.create_sheet('Parser Preview Detail')
        detail_sheet.append(['Row', 'Status', 'Section', 'Course Code', 'Faculty', 'Employee Code',
                             'Day', 'Time Slot', 'Room', 'Error Code', 'Message'])
        for item in preview.get('rows', []):
            detail_sheet.append([item.get('row'), item.get('status'), item.get('section'),
                                 item.get('course_code'), item.get('faculty_name'),
                                 item.get('employee_code'), item.get('day'), item.get('time_slot'),
                                 item.get('room'), item.get('code'), item.get('message')])
        summary_sheet = workbook.create_sheet('Read Me')
        summary_sheet.append(['Field', 'Value'])
        for key, value in summary.items():
            if isinstance(value, (dict, list, tuple)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            summary_sheet.append([key.replace('_', ' ').title(), value])
        summary_sheet.append(['Parser preview valid', preview.get('valid', 0)])
        summary_sheet.append(['Parser preview invalid', preview.get('invalid', 0)])
        for ws in workbook.worksheets:
            ws.freeze_panes = 'A2'
            ws.auto_filter.ref = ws.dimensions if ws.max_row > 1 else 'A1'
            for cell in ws[1]:
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='17365D')
                cell.alignment = Alignment(wrap_text=True)
            for column in ws.columns:
                letter = column[0].column_letter
                width = min(52, max(12, max(len(str(c.value or '')) for c in column) + 2))
                ws.column_dimensions[letter].width = width
        workbook.save(output)
