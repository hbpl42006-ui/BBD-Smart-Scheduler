"""Shared policy for persisted source-only timetable reservations."""
from common.models import TimeSlot
from scheduling.models import ScheduleEntry, TimetableSourceReservation


RESERVED_LIB_SLOT_OCCUPIED = 'RESERVED_LIB_SLOT_OCCUPIED'


def reservation_storage_available():
    from django.db import connection
    return TimetableSourceReservation._meta.db_table in connection.introspection.table_names()


def reservation_keys(version, section_ids=None):
    if not reservation_storage_available():
        return {}
    rows = TimetableSourceReservation.objects.filter(version=version)
    if section_ids is not None:
        rows = rows.filter(section_id__in=section_ids)
    return {(str(row.section_id), row.weekday, str(row.time_slot_id)): row
            for row in rows.select_related('section', 'time_slot')}


def occupied_slot_ids(entry):
    if not entry.start_slot_id:
        return []
    slots = TimeSlot.objects.filter(template_id=entry.start_slot.template_id,
                                    order__gte=entry.start_slot.order).order_by('order')
    return list(slots.values_list('id', flat=True)[:entry.block_length])


def conflicts_for_entry(version, section_id, weekday, slot_ids, *, entry_id=None, reservations=None):
    keys = reservations if reservations is not None else reservation_keys(version, [section_id])
    conflicts = []
    for slot_id in slot_ids:
        row = keys.get((str(section_id), int(weekday), str(slot_id)))
        if row:
            conflicts.append({
                'code': RESERVED_LIB_SLOT_OCCUPIED,
                'type': RESERVED_LIB_SLOT_OCCUPIED,
                'severity': 'ERROR',
                'entry_id': str(entry_id) if entry_id else None,
                'section_id': str(section_id), 'weekday': int(weekday),
                'time_slot_id': str(slot_id), 'time_slot': row.time_slot.label,
                'annotation_type': row.annotation_type,
                'source': {'workbook': row.original_workbook, 'worksheet': row.worksheet,
                           'cell': row.source_cell, 'anchor_cell': row.source_anchor_cell},
                'message': f'{row.section.name} {row.time_slot.label} is reserved LIB — FREE PERIOD '
                           f'by {row.worksheet}!{row.source_cell}.',
            })
    return conflicts


def entry_reservation_conflicts(entry, reservations=None):
    if entry.entry_type == 'LIBRARY':
        return []
    keys=reservations if reservations is not None else reservation_keys(entry.version,[entry.section_id])
    if not any(key[0]==str(entry.section_id) and key[1]==entry.weekday for key in keys):
        return []
    return conflicts_for_entry(entry.version, entry.section_id, entry.weekday,
                               occupied_slot_ids(entry), entry_id=entry.pk, reservations=keys)


def version_reservation_conflicts(version, *, section_ids=None, locked_only=False):
    rows = version.entries.exclude(entry_type='LIBRARY').select_related(
        'section', 'start_slot', 'start_slot__template', 'course_offering__course')
    if section_ids is not None:
        rows = rows.filter(section_id__in=section_ids)
    if locked_only:
        rows = rows.filter(locked=True)
    result = []
    reservations=reservation_keys(version,section_ids)
    for entry in rows:
        result.extend(entry_reservation_conflicts(entry,reservations))
    return result


def slot_map_for_reservations(version, *, section_ids=None):
    """Map (section, weekday, slot) to reserved provenance for solver use."""
    return reservation_keys(version, section_ids)


def reservation_capacity_minutes(version, section_id, weekly_off_policy=None):
    if not reservation_storage_available():
        return 0
    rows = TimetableSourceReservation.objects.filter(version=version, section_id=section_id).select_related('time_slot')
    from faculty.workload import slot_duration_minutes
    return sum(slot_duration_minutes(row.time_slot) for row in rows
               if not (weekly_off_policy and weekly_off_policy.policy_type == 'WEEKLY_OFF'
                       and row.weekday == weekly_off_policy.weekday))
