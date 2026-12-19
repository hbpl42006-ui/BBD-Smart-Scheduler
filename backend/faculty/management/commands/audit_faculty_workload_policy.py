import json
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from common.models import TimeSlot
from faculty.models import (Faculty, FacultyAvailability, FacultyWorkloadOverride,
                            FacultyWorkloadOverrideRequest, FacultyWorkloadPolicy)
from faculty.workload import (
    MAX_CONSECUTIVE_TEACHING_MINUTES,
    MAX_DAILY_TEACHING_MINUTES,
    faculty_load_from_slots,
    slot_duration_minutes,
    workload_limits_by_faculty,
    workload_limits_by_version,
    effective_workload_limits,
)
from scheduling.models import TimetableVersion
from scheduling.solver.service import fingerprint, preflight_generation
from scheduling.services.validation import validate_version
from scheduling.weekdays import WEEKDAY_NAMES


def _max_teaching_minutes_with_continuous_cap(slots, unavailable_slot_ids, cap_minutes):
    """Capacity-only upper bound over available slots; skips reset teaching runs."""
    states = {0: 0}  # uninterrupted run minutes -> greatest total teaching minutes
    previous = None
    for slot in slots:
        is_gap = (previous is not None and
                  (previous.order + 1 != slot.order or previous.end_time != slot.start_time))
        if slot.is_break or str(slot.pk) in unavailable_slot_ids or is_gap:
            best_total = max(states.values(), default=0)
            states = {0: best_total}
            if slot.is_break or str(slot.pk) in unavailable_slot_ids:
                previous = slot
                continue
        duration = slot_duration_minutes(slot)
        next_states = {0: max(states.values(), default=0)}  # leave this available period free
        for run_minutes, total_minutes in states.items():
            if run_minutes + duration <= cap_minutes:
                new_run = run_minutes + duration
                next_states[new_run] = max(next_states.get(new_run, 0), total_minutes + duration)
        states = next_states
        previous = slot
    return max(states.values(), default=0)


class Command(BaseCommand):
    help = 'Create a read-only before/after faculty workload policy report for timetable drafts.'

    def add_arguments(self, parser):
        parser.add_argument('--version-id', action='append', required=True)
        parser.add_argument('--output', required=True)

    def handle(self, *args, **options):
        versions = []
        for raw_id in options['version_id']:
            try:
                versions.append(TimetableVersion.objects.select_related('timetable').get(pk=raw_id))
            except (TimetableVersion.DoesNotExist, ValueError) as exc:
                raise CommandError(f'Unknown timetable version: {raw_id}') from exc

        results = [self._version_report(version) for version in versions]
        report = {
            'report_type': 'faculty_workload_policy_before_after',
            'generated_at': timezone.now().isoformat(),
            'read_only': True,
            'database_mutations': False,
            'policy': {
                'max_daily_teaching_minutes': MAX_DAILY_TEACHING_MINUTES,
                'max_consecutive_teaching_minutes': MAX_CONSECUTIVE_TEACHING_MINUTES,
                'weekly_limit_changed': False,
                'counting': 'All assigned activities and delivery modes, deduplicated by occupied slot; actual slot durations and real breaks/gaps are respected.',
            },
            'current_code_behavior': 'Normal daily limit is 300 minutes; only an approved DRAFT-version/faculty/weekday request can raise that day to at most 360 minutes. The 180-minute uninterrupted cap is unconditional.',
            'configuration_audit': {
                'faculty_legacy_daily_period_values': dict(Counter(
                    Faculty.objects.values_list('max_daily_periods', flat=True))),
                'faculty_weekly_period_values_unchanged': dict(Counter(
                    Faculty.objects.values_list('max_weekly_periods', flat=True))),
                'institution_policy_records': list(FacultyWorkloadPolicy.objects.values(
                    'max_daily_periods', 'max_consecutive_periods',
                    'max_daily_minutes', 'max_consecutive_minutes')),
                'individual_override_count': FacultyWorkloadOverride.objects.count(),
                'enabled_individual_override_count': FacultyWorkloadOverride.objects.filter(enabled=True).count(),
                'effective_daily_and_consecutive_caps_are_code_defaults_unless_a_stricter_minute_override_exists': True,
            },
            'versions': results,
            'caveat': 'This report identifies existing draft violations under the proposed hard limits; it does not move entries or claim generation feasibility.',
        }
        output = Path(options['output']).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        self.stdout.write(json.dumps({
            'output': str(output),
            'versions': [{
                'id': row['version_id'], 'entry_count': row['entry_count'],
                'faculty_day_violations': row['policy_after']['violation_count'],
                'preflight_valid': row['preflight_after']['valid'],
            } for row in results],
        }, indent=2))

    @staticmethod
    def _version_report(version):
        slots = list(TimeSlot.objects.filter(template__institution=version.timetable.institution)
                     .select_related('template').order_by('template_id', 'order'))
        fingerprint_before = fingerprint(version)
        assignments_before = version.entries.values_list('faculty_assignments__id', flat=True).count()
        by_template = defaultdict(list)
        slot_by_id = {}
        for slot in slots:
            by_template[slot.template_id].append(slot)
            slot_by_id[str(slot.pk)] = slot
        faculty_slots = defaultdict(dict)
        entry_details = defaultdict(dict)
        assignments_count = 0
        entries = list(version.entries.select_related(
            'section', 'course_offering__course', 'start_slot__template', 'room'
        ).prefetch_related('faculty_assignments__faculty'))
        for entry in entries:
            calendar = by_template.get(entry.start_slot.template_id, [])
            start = next((i for i, slot in enumerate(calendar) if slot.pk == entry.start_slot_id), -1)
            window = calendar[start:start + entry.block_length] if start >= 0 else []
            for assignment in entry.faculty_assignments.all():
                assignments_count += 1
                key = (str(assignment.faculty_id), entry.weekday)
                for slot in window:
                    faculty_slots[key][str(slot.pk)] = slot
                entry_details[key][str(entry.pk)] = {
                    'entry_id': str(entry.pk), 'course_offering_id': str(entry.course_offering_id),
                    'course_code': entry.course_offering.course.code,
                    'section_id': str(entry.section_id), 'section': entry.section.name,
                    'activity_type': entry.entry_type, 'delivery_mode': entry.delivery_mode,
                    'room_id': str(entry.room_id) if entry.room_id else None,
                    'room': entry.room.code if entry.room_id else None,
                    'block_length': entry.block_length, 'locked': entry.locked,
                    'start_slot_id': str(entry.start_slot_id),
                    'start_time': entry.start_slot.start_time.isoformat(),
                    'end_time': window[-1].end_time.isoformat() if window else None,
                }

        faculty_ids = {faculty_id for faculty_id, _day in faculty_slots}
        faculty = {str(item.pk): item for item in Faculty.objects.filter(pk__in=faculty_ids)}
        limits = workload_limits_by_version(faculty_ids, version)
        unavailable = {(str(row.faculty_id), row.weekday, str(row.time_slot_id))
                       for row in FacultyAvailability.objects.filter(
                           faculty_id__in=faculty_ids, is_available=False)}
        slots_by_template = defaultdict(list)
        for slot in slots:
            slots_by_template[slot.template_id].append(slot)
        findings = []
        workload_days = []
        override_proposals = []
        for (faculty_id, day), slot_map in sorted(faculty_slots.items(), key=lambda item: (item[0][0], item[0][1])):
            load = faculty_load_from_slots(slot_map.values())
            daily_limit, consecutive_limit = effective_workload_limits(limits, faculty_id, day)
            daily_exceeded = load['daily_minutes'] > daily_limit
            consecutive_exceeded = load['longest_consecutive_minutes'] > consecutive_limit
            person = faculty.get(faculty_id)
            unavailable_assigned = sorted(
                slot_id for slot_id in slot_map
                if (faculty_id, day, slot_id) in unavailable
            )
            available_capacity_by_template = {}
            capacity_under_continuous_by_template = {}
            for template_id, template_slots in slots_by_template.items():
                available_capacity_by_template[str(template_id)] = sum(
                    slot_duration_minutes(slot) for slot in template_slots
                    if not slot.is_break and (faculty_id, day, str(slot.pk)) not in unavailable
                )
                capacity_under_continuous_by_template[str(template_id)] = (
                    _max_teaching_minutes_with_continuous_cap(
                        template_slots,
                        {slot_id for fid, unavailable_day, slot_id in unavailable
                         if fid == faculty_id and unavailable_day == day},
                        MAX_CONSECUTIVE_TEACHING_MINUTES,
                    )
                )
            best_available_capacity = max(available_capacity_by_template.values(), default=0)
            best_capacity_under_continuous = max(capacity_under_continuous_by_template.values(), default=0)
            workload_days.append({
                'faculty_id': faculty_id,
                'faculty': (person.name or person.initials or person.employee_code) if person else faculty_id,
                'employee_code': person.employee_code if person else None,
                'weekday': day, 'day': WEEKDAY_NAMES[day],
                'assigned_minutes': load['daily_minutes'],
                'normal_daily_limit_minutes': MAX_DAILY_TEACHING_MINUTES,
                'effective_daily_limit_minutes': daily_limit,
                'approved_override_used': MAX_DAILY_TEACHING_MINUTES < load['daily_minutes'] <= daily_limit,
                'continuous_minutes': load['longest_consecutive_minutes'],
                'continuous_limit_minutes': MAX_CONSECUTIVE_TEACHING_MINUTES,
                'available_capacity_minutes_by_template': available_capacity_by_template,
                'best_template_available_minutes': best_available_capacity,
                'max_capacity_respecting_continuous_limit_by_template': capacity_under_continuous_by_template,
                'best_capacity_respecting_continuous_limit_minutes': best_capacity_under_continuous,
                'assigned_unavailable_slot_ids': unavailable_assigned,
                'entry_ids': sorted(entry_details[(faculty_id, day)]),
            })
            if load['daily_minutes'] > MAX_DAILY_TEACHING_MINUTES and daily_limit <= MAX_DAILY_TEACHING_MINUTES:
                if unavailable_assigned:
                    proposal_status = 'BLOCKED_BY_FACULTY_AVAILABILITY'
                elif load['longest_consecutive_minutes'] > MAX_CONSECUTIVE_TEACHING_MINUTES:
                    proposal_status = 'BLOCKED_BY_CONTINUOUS_LIMIT'
                elif load['daily_minutes'] > best_capacity_under_continuous:
                    proposal_status = 'BLOCKED_BY_AVAILABLE_SLOT_CAPACITY'
                else:
                    proposal_status = 'PENDING_EXPLICIT_APPROVAL'
                override_proposals.append({
                    'faculty_id': faculty_id,
                    'faculty': (person.name or person.initials or person.employee_code) if person else faculty_id,
                    'employee_code': person.employee_code if person else None,
                    'timetable_version_id': str(version.pk),
                    'academic_session_id': str(version.timetable.academic_session_id),
                    'weekday': day, 'day': WEEKDAY_NAMES[day],
                    'normal_limit_minutes': MAX_DAILY_TEACHING_MINUTES,
                    'currently_assigned_minutes': load['daily_minutes'],
                    'additional_minutes_over_normal': load['daily_minutes'] - MAX_DAILY_TEACHING_MINUTES,
                    'proposed_approved_limit_minutes': load['daily_minutes'],
                    'actual_slot_capacity_minutes_by_template': available_capacity_by_template,
                    'capacity_respecting_continuous_limit_minutes_by_template': capacity_under_continuous_by_template,
                    'assigned_unavailable_slot_ids': unavailable_assigned,
                    'continuous_minutes': load['longest_consecutive_minutes'],
                    'continuous_limit_minutes': MAX_CONSECUTIVE_TEACHING_MINUTES,
                    'continuous_limit_passes': load['longest_consecutive_minutes'] <= MAX_CONSECUTIVE_TEACHING_MINUTES,
                    'entry_ids': sorted(entry_details[(faculty_id, day)]),
                    'status': proposal_status,
                    'approval_status': 'NOT_REQUESTED',
                    'approval_required': True,
                    'approved_by': None,
                    'reason': None,
                    'note': ('A daily override cannot cure a continuous-limit or availability violation.'
                             if proposal_status.startswith('BLOCKED_') else
                             'Proposal is based on this version’s current allocated minutes; approval is not created or implied.'),
                })
            if not (daily_exceeded or consecutive_exceeded):
                continue
            findings.append({
                'faculty_id': faculty_id,
                'faculty': (person.name or person.initials or person.employee_code) if person else faculty_id,
                'employee_code': person.employee_code if person else None,
                'weekday': day, 'day': WEEKDAY_NAMES[day],
                'daily_minutes': load['daily_minutes'], 'daily_limit_minutes': daily_limit,
                'daily_exceeded': daily_exceeded,
                'longest_consecutive_minutes': load['longest_consecutive_minutes'],
                'consecutive_limit_minutes': consecutive_limit,
                'consecutive_exceeded': consecutive_exceeded,
                'entry_ids': sorted(entry_details[(faculty_id, day)]),
                'entries': sorted(entry_details[(faculty_id, day)].values(), key=lambda item: item['start_time']),
            })
        preflight = preflight_generation(version, {'mode': 'FILL_GAPS'})
        preflight_errors = preflight.get('errors', [])
        all_error_codes = Counter(item.get('code', 'UNKNOWN') for item in preflight_errors)
        workload_errors = [item for item in preflight_errors if item.get('code') in {
            'DAILY_WORKLOAD_LIMIT_EXCEEDED', 'DAILY_WORKLOAD_OVERRIDE_REQUIRED',
            'FACULTY_DAILY_LIMIT_EXCEEDED', 'FACULTY_CONSECUTIVE_LIMIT_EXCEEDED',
            'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED',
            'FACULTY_DAILY_CAPACITY_INSUFFICIENT',
        }]
        by_code = Counter(item.get('code') for item in workload_errors)
        rebuild_scope = [str(value) for value in version.timetable.semester.sections.values_list('id', flat=True)]
        rebuild_preflight = preflight_generation(version, {
            'mode': 'REBUILD_UNLOCKED', 'section_ids': rebuild_scope,
        })
        rebuild_capacity_findings = [item for item in rebuild_preflight.get('errors', [])
                                     if item.get('code') in {
                                         'FACULTY_DAILY_CAPACITY_INSUFFICIENT',
                                         'SECTION_WEEKLY_CAPACITY_EXCEEDED',
                                     }]
        faculty_weekly_capacity_scenarios = []
        for finding in rebuild_capacity_findings:
            if finding.get('code') != 'FACULTY_DAILY_CAPACITY_INSUFFICIENT':
                continue
            faculty_id = str(finding.get('faculty_id'))
            day_capacity = {}
            for day in range(5):
                unavailable_day_slots = {slot_id for fid, unavailable_day, slot_id in unavailable
                                         if fid == faculty_id and unavailable_day == day}
                value = max((
                    _max_teaching_minutes_with_continuous_cap(
                        template_slots, unavailable_day_slots,
                        MAX_CONSECUTIVE_TEACHING_MINUTES,
                    ) for template_slots in slots_by_template.values()
                ), default=0)
                if value:
                    day_capacity[day] = value
            required_minutes = int(finding.get('remaining_required_minutes') or
                                   round(float(finding.get('remaining_required_hours') or 0) * 60))
            normal_capacity = sum(min(MAX_DAILY_TEACHING_MINUTES, value)
                                  for value in day_capacity.values())
            total_capacity_under_continuous = sum(day_capacity.values())
            extra_needed = max(0, required_minutes - normal_capacity)
            override_days = []
            sorted_days = sorted(day_capacity.items(),
                                 key=lambda item: (-(item[1] - MAX_DAILY_TEACHING_MINUTES), item[0]))
            eligible_days = sorted(day for day, max_minutes in day_capacity.items()
                                   if max_minutes > MAX_DAILY_TEACHING_MINUTES)
            minimum_override_day_count = 0
            capacity_accumulator = 0
            for _day, max_minutes in sorted_days:
                if max_minutes <= MAX_DAILY_TEACHING_MINUTES:
                    continue
                capacity_accumulator += max_minutes - MAX_DAILY_TEACHING_MINUTES
                minimum_override_day_count += 1
                if capacity_accumulator >= extra_needed:
                    break
            for day, max_minutes in sorted_days:
                extra_room = max(0, max_minutes - MAX_DAILY_TEACHING_MINUTES)
                if extra_needed <= 0 or extra_room <= 0:
                    continue
                approved_increment = min(extra_needed, extra_room)
                override_days.append({
                    'weekday': day, 'day': WEEKDAY_NAMES[day],
                    'normal_limit_minutes': MAX_DAILY_TEACHING_MINUTES,
                    'proposed_limit_minutes': MAX_DAILY_TEACHING_MINUTES + approved_increment,
                    'additional_minutes': approved_increment,
                    'capacity_under_180_minute_continuous_rule': max_minutes,
                    'approval_status': 'NOT_REQUESTED',
                })
                extra_needed -= approved_increment
            person = faculty.get(faculty_id) or Faculty.objects.filter(pk=faculty_id).first()
            faculty_weekly_capacity_scenarios.append({
                'faculty_id': faculty_id,
                'faculty': finding.get('faculty') or (person.name if person else faculty_id),
                'employee_code': person.employee_code if person else None,
                'required_remaining_minutes': required_minutes,
                'required_remaining_hours': round(required_minutes / 60, 2),
                'normal_daily_capacity_minutes': normal_capacity,
                'capacity_with_availability_and_180_minute_continuous_cap': total_capacity_under_continuous,
                'available_capacity_days': [WEEKDAY_NAMES[day] for day in sorted(day_capacity)],
                'days_with_capacity_above_normal_limit': [WEEKDAY_NAMES[day] for day in eligible_days],
                'minimum_override_day_count_capacity_only': minimum_override_day_count,
                'listed_day_set_is_example_not_a_selected_schedule': True,
                'daily_override_scenario': override_days if extra_needed == 0 else None,
                'scenario_status': ('CAPACITY_ONLY_SCENARIO_REQUIRES_APPROVAL_AND_SOLVER'
                                    if extra_needed == 0 else
                                    'NOT_SUPPORTED_BY_AVAILABLE_SLOTS_AND_CONTINUOUS_LIMIT'),
                'uncovered_minutes': extra_needed,
                'legacy_weekly_period_limit': person.max_weekly_periods if person else None,
                'legacy_weekly_limit_enforced_by_generation': False,
                'daily_overrides_approved': False,
                'solver_feasibility_proven': False,
                'note': 'Capacity-only distribution, not a timetable allocation. Offering, section, room, availability, and overlap constraints still require the real global solver.',
            })
        full_validation = validate_version(version)
        validation_by_code = Counter(item.get('code') or item.get('type') or 'UNKNOWN'
                                     for item in full_validation.get('conflicts', []))
        enabled_override_rows = list(FacultyWorkloadOverride.objects.filter(
            faculty_id__in=faculty_ids, enabled=True).values(
                'faculty_id', 'max_daily_minutes', 'max_consecutive_minutes'))
        override_table_available = FacultyWorkloadOverrideRequest._meta.db_table in connection.introspection.table_names()
        if override_table_available:
            approved_requests = FacultyWorkloadOverrideRequest.objects.filter(
                version=version, status=FacultyWorkloadOverrideRequest.Status.APPROVED)
            pending_requests = FacultyWorkloadOverrideRequest.objects.filter(
                version=version, status=FacultyWorkloadOverrideRequest.Status.PENDING)
            approved_count = approved_requests.count()
            pending_count = pending_requests.count()
            pending_ids = [str(value) for value in pending_requests.values_list('id', flat=True)]
        else:
            approved_count = pending_count = None
            pending_ids = []
        fingerprint_after = fingerprint(version)
        assignments_after = version.entries.values_list('faculty_assignments__id', flat=True).count()
        return {
            'version_id': str(version.pk), 'version_no': version.version_no,
            'status': version.status, 'entry_count': len(entries),
            'faculty_assignment_count': assignments_count,
            'policy_before': {'daily_limit_enforced': False, 'consecutive_limit_enforced': False,
                              'violation_count': 0},
            'policy_after': {'daily_limit_minutes': MAX_DAILY_TEACHING_MINUTES,
                             'consecutive_limit_minutes': MAX_CONSECUTIVE_TEACHING_MINUTES,
                             'violation_count': len(findings),
                             'by_violation_type': {
                                 'daily': sum(item['daily_exceeded'] for item in findings),
                                 'consecutive': sum(item['consecutive_exceeded'] for item in findings),
                             },
                             'faculty_day_findings': findings},
            'workload_day_inventory': workload_days,
            'daily_override_proposals': override_proposals,
            'override_state': {
                'approval_storage_table_available': override_table_available,
                'existing_approved_version_day_overrides': approved_count,
                'pending_database_requests': pending_count,
                'pending_database_request_ids': pending_ids,
                'existing_legacy_enabled_faculty_overrides': len(enabled_override_rows),
                'legacy_override_rows': enabled_override_rows,
                'approval_workflow_supported_by_current_schema': True,
                'note': 'Legacy rows remain unchanged and cannot raise normal limits. Only approved requests scoped to this draft version, faculty and weekday grant up to 360 daily minutes; continuous teaching remains capped at 180 minutes.',
                'proposals_created_in_database': False,
                'approval_granted': False,
            },
            'integrity': {
                'entry_count': len(entries),
                'faculty_assignment_count_before': assignments_before,
                'faculty_assignment_count_after': assignments_after,
                'fingerprint_before': fingerprint_before,
                'fingerprint_after': fingerprint_after,
                'unchanged': fingerprint_before == fingerprint_after and assignments_before == assignments_after,
                'database_mutations': False,
            },
            'preflight_after': {'valid': preflight.get('valid'),
                                'error_count': len(preflight_errors),
                                'all_errors_by_code': dict(all_error_codes),
                                'workload_errors_by_code': dict(by_code),
                                'workload_errors': workload_errors},
            'rebuild_unlocked_preflight': {
                'valid': rebuild_preflight.get('valid'),
                'errors_by_code': dict(Counter(item.get('code', 'UNKNOWN')
                                               for item in rebuild_preflight.get('errors', []))),
                'capacity_findings': rebuild_capacity_findings,
                'faculty_weekly_capacity_scenarios': faculty_weekly_capacity_scenarios,
                'solver_was_run': False,
            },
            'full_validation': {
                'valid': full_validation.get('valid'),
                'error_count': full_validation.get('error_count'),
                'errors_by_code': dict(validation_by_code),
                'conflicts': full_validation.get('conflicts', []),
            },
        }
