from datetime import datetime, timedelta
import hashlib
import json

from faculty.models import FacultyWorkloadPolicy, FacultyWorkloadOverride


MAX_DAILY_TEACHING_MINUTES = 5 * 60
MAX_CONSECUTIVE_TEACHING_MINUTES = 3 * 60


def slot_duration_minutes(slot):
    """Return actual wall-clock duration; handle a slot crossing midnight."""
    start = datetime.combine(datetime.min.date(), slot.start_time)
    end = datetime.combine(datetime.min.date(), slot.end_time)
    if end <= start:
        end += timedelta(days=1)
    return int((end - start).total_seconds() // 60)


def faculty_load_from_slots(slots):
    """Measure assigned clock minutes and longest uninterrupted teaching run."""
    unique = {(slot.pk, slot.start_time, slot.end_time): slot for slot in slots}
    ordered = sorted(unique.values(), key=lambda slot: (slot.start_time, slot.end_time, slot.order, str(slot.template_id)))
    daily_minutes = sum(slot_duration_minutes(slot) for slot in ordered if not slot.is_break)
    longest = run = 0
    previous_end = None
    for slot in ordered:
        if slot.is_break:
            run = 0
            previous_end = None
            continue
        duration = slot_duration_minutes(slot)
        if previous_end is None or slot.start_time != previous_end:
            run = duration
        else:
            run += duration
        longest = max(longest, run)
        previous_end = slot.end_time
    return {'daily_minutes': daily_minutes, 'longest_consecutive_minutes': longest}


def format_hours(minutes):
    return round(int(minutes) / 60, 2)


def workload_limits(faculty_id):
    """Return effective daily/consecutive caps in clock minutes.

    Stored period-based values are legacy and never override the hour-based
    institutional caps. A configured limit may make policy stricter, but may
    not raise it above five daily or three consecutive teaching hours.
    """
    return workload_limits_by_faculty([faculty_id]).get(
        str(faculty_id), (MAX_DAILY_TEACHING_MINUTES, MAX_CONSECUTIVE_TEACHING_MINUTES)
    )


def workload_limits_by_faculty(faculty_ids):
    """Resolve effective clock-minute limits, keeping weekly policy separate."""
    ids = {str(value) for value in faculty_ids if value is not None}
    if not ids:
        return {}
    policy = FacultyWorkloadPolicy.objects.order_by('pk').first()
    daily_default = _capped_limit(
        getattr(policy, 'max_daily_minutes', None), MAX_DAILY_TEACHING_MINUTES
    )
    consecutive_default = _capped_limit(
        getattr(policy, 'max_consecutive_minutes', None), MAX_CONSECUTIVE_TEACHING_MINUTES
    )
    result = {faculty_id: (daily_default, consecutive_default) for faculty_id in ids}
    overrides = FacultyWorkloadOverride.objects.filter(
        faculty_id__in=ids, enabled=True
    ).values('faculty_id', 'max_daily_minutes', 'max_consecutive_minutes')
    for row in overrides:
        faculty_id = str(row['faculty_id'])
        result[faculty_id] = (
            _capped_limit(row['max_daily_minutes'], daily_default),
            _capped_limit(row['max_consecutive_minutes'], consecutive_default),
        )
    return result


def version_schedule_fingerprint(version):
    """Hash allocations and faculty links; approvals go stale after any edit."""
    entries = list(version.entries.order_by('id').values(
        'id', 'section_id', 'course_offering_id', 'weekday', 'start_slot_id',
        'block_length', 'room_id', 'entry_type', 'delivery_mode', 'locked',
    ))
    links = list(version.entries.order_by('id', 'faculty_assignments__faculty_id', 'faculty_assignments__role').values_list(
        'id', 'faculty_assignments__faculty_id', 'faculty_assignments__role'
    ))
    payload = {'entries': entries, 'faculty': links}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str, separators=(',', ':')).encode()).hexdigest()


def workload_limits_by_version(faculty_ids, version):
    """Return base faculty limits plus version/day-specific approved limits.

    Entries in this mapping use both ``faculty_id`` and ``(faculty_id, day)``
    keys so older non-versioned callers remain compatible.
    """
    faculty_ids = list(faculty_ids)
    base = workload_limits_by_faculty(faculty_ids)
    limits = dict(base)
    from faculty.models import FacultyWorkloadOverrideRequest
    from django.db import connection
    if FacultyWorkloadOverrideRequest._meta.db_table not in connection.introspection.table_names():
        return limits
    overrides = FacultyWorkloadOverrideRequest.objects.filter(
        version=version, status=FacultyWorkloadOverrideRequest.Status.APPROVED,
        faculty_id__in=[value for value in faculty_ids if value is not None],
    ).values('faculty_id', 'weekday', 'requested_daily_limit_minutes')
    for row in overrides:
        faculty_id = str(row['faculty_id'])
        _daily, consecutive = base.get(faculty_id, (MAX_DAILY_TEACHING_MINUTES, MAX_CONSECUTIVE_TEACHING_MINUTES))
        limits[(faculty_id, int(row['weekday']))] = (int(row['requested_daily_limit_minutes']), consecutive)
    return limits


def effective_workload_limits(limits, faculty_id, weekday):
    """Resolve an approved day override, falling back to the normal cap."""
    key = (str(faculty_id), int(weekday))
    return limits.get(key, limits.get(str(faculty_id),
        (MAX_DAILY_TEACHING_MINUTES, MAX_CONSECUTIVE_TEACHING_MINUTES)))


def daily_workload_detail(version, faculty_id, weekday):
    """Measure lecture/practical/total and uninterrupted minutes for a day."""
    from common.models import TimeSlot
    from scheduling.models import ScheduleEntry
    entries = list(ScheduleEntry.objects.filter(
        version=version, weekday=weekday,
        faculty_assignments__faculty_id=faculty_id,
    ).exclude(entry_type='LIBRARY').select_related('start_slot__template').distinct())
    calendars = {}
    by_activity = {'LECTURE': {}, 'PRACTICAL': {}, 'OTHER': {}}
    all_slots = {}
    for entry in entries:
        calendar = calendars.setdefault(entry.start_slot.template_id,
            list(TimeSlot.objects.filter(template_id=entry.start_slot.template_id).order_by('order')))
        start = next((index for index, slot in enumerate(calendar) if slot.pk == entry.start_slot_id), -1)
        for slot in calendar[start:start + entry.block_length] if start >= 0 else []:
            if slot.is_break:
                continue
            all_slots[str(slot.pk)] = slot
            activity = entry.entry_type if entry.entry_type in ('LECTURE', 'PRACTICAL') else 'OTHER'
            by_activity[activity][str(slot.pk)] = slot
    metrics = faculty_load_from_slots(all_slots.values())
    return {
        'lecture_minutes': faculty_load_from_slots(by_activity['LECTURE'].values())['daily_minutes'],
        'practical_minutes': faculty_load_from_slots(by_activity['PRACTICAL'].values())['daily_minutes'],
        'other_teaching_minutes': faculty_load_from_slots(by_activity['OTHER'].values())['daily_minutes'],
        'total_daily_minutes': metrics['daily_minutes'],
        'maximum_uninterrupted_minutes': metrics['longest_consecutive_minutes'],
    }


def _capped_limit(configured, ceiling):
    if configured is None:
        return int(ceiling)
    return max(1, min(int(configured), int(ceiling)))


def workload_violations(slots, daily_limit_minutes=MAX_DAILY_TEACHING_MINUTES,
                        consecutive_limit_minutes=MAX_CONSECUTIVE_TEACHING_MINUTES):
    """Return violations from assigned teaching slots, independent of activity."""
    load = faculty_load_from_slots(slots)
    violations = []
    if load['daily_minutes'] > daily_limit_minutes:
        violations.append({
            'code': 'DAILY_WORKLOAD_LIMIT_EXCEEDED',
            'daily_minutes': load['daily_minutes'],
            'limit_minutes': daily_limit_minutes,
            'over_by_minutes': load['daily_minutes'] - daily_limit_minutes,
        })
    if load['longest_consecutive_minutes'] > consecutive_limit_minutes:
        violations.append({
            'code': 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED',
            'consecutive_minutes': load['longest_consecutive_minutes'],
            'limit_minutes': consecutive_limit_minutes,
            'over_by_minutes': load['longest_consecutive_minutes'] - consecutive_limit_minutes,
        })
    return load, violations
