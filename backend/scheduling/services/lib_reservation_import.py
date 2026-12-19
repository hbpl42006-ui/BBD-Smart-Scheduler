"""Preview/commit exact LIB cells without constructing ScheduleEntry rows."""
import hashlib
from collections import defaultdict

from openpyxl import load_workbook

from academics.models import Section
from common.models import TimeSlot
from scheduling.management.commands.build_official_timetable_import import (
    WEEKDAYS, parse_start_time, section_key,
)
from scheduling.models import ScheduleEntry, TimetableSourceReservation
from scheduling.services.source_reservations import occupied_slot_ids
from scheduling.source_cells import is_lib_free_period


def preview_lib_reservations(version, workbook_file, workbook_name):
    content = workbook_file.read()
    workbook_file.seek(0)
    digest = hashlib.sha256(content).hexdigest()
    book = load_workbook(workbook_file, data_only=True, read_only=False)
    sections_by_key = defaultdict(list)
    for section in Section.objects.filter(semester=version.timetable.semester):
        sections_by_key[section_key(section.name)].append(section)
    from academics.versioned_requirements import approved_section_mappings, stale_approved_section_mappings
    explicit_sheet_mappings = approved_section_mappings(version)
    stale_mapping_sheets = set(stale_approved_section_mappings(version, digest))
    known_template_ids=set(ScheduleEntry.objects.filter(version__timetable=version.timetable)
                           .values_list('start_slot__template_id',flat=True).distinct())
    slots_qs=TimeSlot.objects.filter(template__institution=version.timetable.institution)
    if known_template_ids:
        slots_qs=slots_qs.filter(template_id__in=known_template_ids)
    slot_index = defaultdict(list)
    for slot in slots_qs.select_related('template'):
        slot_index[(slot.start_time.hour, slot.start_time.minute)].append(slot)

    annotations, issues = [], []
    for sheet in book.worksheets:
        key = section_key(sheet.title)
        if sheet.title in stale_mapping_sheets:
            if any(is_lib_free_period(cell.value) for row in sheet.iter_rows() for cell in row):
                issues.append({'worksheet': sheet.title, 'code': 'STALE_APPROVED_SECTION_MAPPING',
                               'detail': 'The approved section mapping was reviewed against a different workbook fingerprint.'})
            continue
        explicit = explicit_sheet_mappings.get(sheet.title)
        matches = [explicit] if explicit else sections_by_key.get(key, [])
        if len(matches) != 1:
            if any(is_lib_free_period(cell.value) for row in sheet.iter_rows() for cell in row):
                issues.append({'worksheet': sheet.title, 'code': 'AMBIGUOUS_SECTION_MAPPING',
                               'match_count': len(matches)})
            continue
        section = matches[0]
        day_rows = {}
        for row in range(1, min(sheet.max_row, 20) + 1):
            day = str(sheet.cell(row, 2).value or '').strip().upper()[:3]
            if day in WEEKDAYS:
                day_rows[WEEKDAYS[day]] = row
        merged = list(sheet.merged_cells.ranges)
        for weekday, row in day_rows.items():
            for column in range(3, 11):
                cell = sheet.cell(row, column)
                if not is_lib_free_period(cell.value):
                    continue
                owner = next((rng for rng in merged if rng.min_row == row and rng.min_col < column <= rng.max_col), None)
                if owner:
                    continue
                span = max((rng.max_col-rng.min_col+1 for rng in merged
                            if rng.min_row == row and rng.min_col == column), default=1)
                slots_in_span = []
                for col in range(column, column + span):
                    start = parse_start_time(sheet.cell(6, col).value)
                    candidates = slot_index.get(start or (), [])
                    if len(candidates) != 1 or candidates[0].is_break:
                        issues.append({'worksheet': sheet.title, 'cell': cell.coordinate,
                                       'column': col, 'code': 'AMBIGUOUS_OR_BREAK_SLOT_MAPPING',
                                       'candidate_count': len(candidates)})
                        slots_in_span = []
                        break
                    slots_in_span.append(candidates[0])
                if not slots_in_span:
                    continue
                if len({slot.template_id for slot in slots_in_span}) != 1:
                    issues.append({'worksheet': sheet.title, 'cell': cell.coordinate,
                                   'code': 'CROSS_TEMPLATE_MERGED_RESERVATION'})
                    continue
                if any(slots_in_span[index].order+1 != slots_in_span[index+1].order
                       or slots_in_span[index].end_time != slots_in_span[index+1].start_time
                       for index in range(len(slots_in_span)-1)):
                    issues.append({'worksheet': sheet.title, 'cell': cell.coordinate,
                                   'code': 'NONCONTIGUOUS_MERGED_RESERVATION'})
                    continue
                annotations.append({'section': section, 'weekday': weekday,
                    'source_cell': cell.coordinate, 'anchor_cell': cell.coordinate,
                    'source_value': str(cell.value).strip(), 'period_span': span,
                    'slots': slots_in_span, 'worksheet': sheet.title})

    duplicates = set()
    inserts = []
    planned_rows = []
    from scheduling.services.source_reservations import reservation_storage_available
    existing_keys = set(TimetableSourceReservation.objects.filter(version=version).values_list(
        'section_id', 'weekday', 'time_slot_id', 'annotation_type')) if reservation_storage_available() else set()
    for annotation in annotations:
        for slot in annotation['slots']:
            key = (annotation['section'].pk, annotation['weekday'], slot.pk,
                   TimetableSourceReservation.AnnotationType.LIB)
            if key in duplicates:
                issues.append({'worksheet': annotation['worksheet'], 'cell': annotation['source_cell'],
                               'code': 'DUPLICATE_SOURCE_RESERVATION', 'time_slot_id': str(slot.pk)})
                continue
            duplicates.add(key)
            planned_rows.append((annotation,slot))
            if key not in existing_keys:
                inserts.append((annotation, slot))
    conflicts = []
    for annotation, slot in planned_rows:
        rows = ScheduleEntry.objects.filter(version=version, section=annotation['section'],
                 weekday=annotation['weekday'], start_slot__template=slot.template,
                 start_slot__order__lte=slot.order).exclude(entry_type='LIBRARY').select_related(
                 'start_slot','course_offering__course')
        for entry in rows:
            occupied = occupied_slot_ids(entry)
            if slot.pk in occupied:
                item={'entry_id': str(entry.pk), 'section_id': str(entry.section_id),
                    'section': entry.section.name, 'course_code': entry.course_offering.course.code,
                    'weekday': entry.weekday, 'time_slot': slot.label,
                    'time_slot_id':str(slot.pk),
                    'source': f"{annotation['worksheet']}!{annotation['source_cell']}"}
                if item not in conflicts:
                    conflicts.append(item)
    return {'version_id': str(version.pk), 'workbook': workbook_name, 'workbook_sha256': digest,
        'annotation_count': len(annotations), 'reservation_count': len(duplicates),
        'new_reservation_count': len(inserts), 'existing_reservation_count': len(duplicates)-len(inserts),
        'annotations': [{'section_id': str(a['section'].pk), 'section': a['section'].name,
            'weekday': a['weekday'], 'worksheet': a['worksheet'], 'source_cell': a['source_cell'],
            'source_value': a['source_value'], 'period_span': a['period_span'],
            'time_slots': [{'id': str(slot.pk), 'label': slot.label} for slot in a['slots']]}
            for a in annotations], 'issues': issues, 'existing_entry_conflicts': conflicts,
        '_insert_rows': inserts}


def commit_lib_reservations(version, preview, actor, approval_note):
    from django.db import transaction
    if not approval_note or not approval_note.strip():
        raise ValueError('An explicit academic approval note is required.')
    if preview['issues']:
        raise ValueError('Resolve ambiguous or invalid source mappings before committing reservations.')
    if str(version.pk) != preview['version_id']:
        raise ValueError('Preview belongs to a different timetable version.')
    from scheduling.services.source_reservations import reservation_storage_available
    if not reservation_storage_available():
        raise ValueError('Reservation migration has not been applied; preview is available but commit is disabled.')
    with transaction.atomic():
        version.refresh_from_db()
        if version.status != 'DRAFT':
            raise ValueError('Reservations can only be committed to a DRAFT version.')
        created = []
        for annotation, slot in preview['_insert_rows']:
            created.append(TimetableSourceReservation.objects.create(
                version=version, section=annotation['section'], weekday=annotation['weekday'],
                time_slot=slot, annotation_type='LIB', original_workbook=preview['workbook'],
                worksheet=annotation['worksheet'], source_cell=annotation['source_cell'],
                source_anchor_cell=annotation['anchor_cell'], source_value=annotation['source_value'],
                source_period_span=annotation['period_span'], created_by=actor,
                audit_metadata={'workbook_sha256': preview['workbook_sha256'],
                                'approval_note': approval_note.strip(),
                                'approved_by': str(actor.pk)}))
        return created
