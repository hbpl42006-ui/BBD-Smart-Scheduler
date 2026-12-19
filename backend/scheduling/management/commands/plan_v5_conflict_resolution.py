import json
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from common.models import TimeSlot
from rooms.models import Room
from scheduling.models import ScheduleEntry, TimetableVersion
from scheduling.services.validation import validate_entry, validate_version
from scheduling.solver.service import fingerprint, preflight_generation
from faculty.workload import (faculty_load_from_slots, slot_duration_minutes,
                              workload_limits_by_version, effective_workload_limits)


TARGET_V5_ID = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67'


class Command(BaseCommand):
    help = 'Create a read-only conflict inventory and conservative local move preview for local v5 DRAFT.'

    def add_arguments(self, parser):
        parser.add_argument('--audit', required=True, help='Existing faculty workload audit JSON.')
        parser.add_argument('--academic-audit', default='../artifacts/course-offering-reconciliation-2026-27.json')
        parser.add_argument('--output', required=True)
        parser.add_argument('--max-candidates-per-entry', type=int, default=5)
        parser.add_argument('--max-entry-searches', type=int, default=8,
                            help='Bound slow per-entry database validation trials; conflict inventory remains complete.')
        parser.add_argument('--max-solve-seconds', type=int, default=90,
                            help='CP-SAT time budget, only used after a clean REBUILD_UNLOCKED preflight.')

    def handle(self, *args, **opts):
        if opts['max_candidates_per_entry'] < 1 or opts['max_entry_searches'] < 0 or opts['max_solve_seconds'] < 1:
            raise CommandError('Candidate limit and solve time must be positive; entry-search limit cannot be negative.')
        try:
            version = TimetableVersion.objects.select_related('timetable').get(pk=TARGET_V5_ID)
        except TimetableVersion.DoesNotExist as exc:
            raise CommandError(f'Expected local v5 {TARGET_V5_ID} is absent from this database.') from exc
        if version.version_no != 5 or version.status != TimetableVersion.Status.DRAFT:
            raise CommandError('Target UUID is not a v5 DRAFT; refusing to plan against another version.')
        audit_path = Path(opts['audit']).expanduser()
        try:
            audit = json.loads(audit_path.read_text(encoding='utf-8'))
            v5_audit = next(row for row in audit['versions'] if row['version_id'] == TARGET_V5_ID)
        except (OSError, ValueError, KeyError, StopIteration, TypeError) as exc:
            raise CommandError('Audit JSON is unreadable or does not contain the exact v5 UUID.') from exc

        before_fingerprint = fingerprint(version)
        before_count = version.entries.count()
        before_assignments = version.entries.values_list('faculty_assignments__id', flat=True).count()
        slots = list(TimeSlot.objects.filter(template__institution=version.timetable.institution)
                     .select_related('template').order_by('template_id', 'order'))
        slots_by_template = defaultdict(list)
        for slot in slots:
            slots_by_template[slot.template_id].append(slot)
        # Rooms are institution-independent master rows in this schema; the
        # shared eligibility service validates academic scope/reservations.
        room_rows = list(Room.objects.filter(active=True).select_related('reserved_program').order_by('code'))
        validation = validate_version(version)
        preflight = preflight_generation(version, {'mode': 'FILL_GAPS'})
        rebuild_scope = [str(value) for value in version.timetable.semester.sections.values_list('id', flat=True)]
        rebuild_preflight = preflight_generation(version, {
            'mode': 'REBUILD_UNLOCKED', 'section_ids': rebuild_scope,
        })
        academic_audit_path = Path(opts['academic_audit']).expanduser()
        try:
            academic_audit = json.loads(academic_audit_path.read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError):
            academic_audit = None

        entries = {str(row.pk): row for row in version.entries.select_related(
            'section', 'course_offering__course', 'start_slot__template', 'room'
        ).prefetch_related('faculty_assignments__faculty')}
        current_faculty_slots = defaultdict(dict)
        current_room_slots = defaultdict(dict)
        entry_windows = {}
        for item in entries.values():
            calendar = slots_by_template.get(item.start_slot.template_id, [])
            pos = next((i for i, row in enumerate(calendar) if row.pk == item.start_slot_id), -1)
            window = calendar[pos:pos + item.block_length] if pos >= 0 else []
            entry_windows[str(item.pk)] = window
            for slot in window:
                if item.room_id:
                    current_room_slots[str(item.room_id)][str(slot.pk)] = slot
                for assignment in item.faculty_assignments.all():
                    current_faculty_slots[(str(assignment.faculty_id), item.weekday)][str(slot.pk)] = slot
        audit_days = {}
        for finding in v5_audit['policy_after']['faculty_day_findings']:
            for entry_id in finding['entry_ids']:
                audit_days.setdefault(entry_id, []).append({
                    'faculty_id': finding['faculty_id'], 'employee_code': finding['employee_code'],
                    'faculty': finding['faculty'], 'day': finding['day'],
                    'daily_minutes': finding['daily_minutes'],
                    'daily_limit_minutes': finding['daily_limit_minutes'],
                    'continuous_minutes': finding['longest_consecutive_minutes'],
                    'continuous_limit_minutes': finding['consecutive_limit_minutes'],
                })

        conflicts_by_entry = defaultdict(list)
        root_groups = defaultdict(list)
        for conflict in validation['conflicts']:
            entry_id = conflict.get('entry_id') or conflict.get('conflicting_entry_id')
            if entry_id:
                conflicts_by_entry[str(entry_id)].append(conflict)
            key = (conflict.get('type') or conflict.get('code') or 'UNKNOWN',
                   conflict.get('faculty_id'), conflict.get('weekday'))
            root_groups[key].append(conflict)

        affected_ids = set(conflicts_by_entry) | set(audit_days)
        inventory = []
        for entry_id in sorted(affected_ids):
            entry = entries.get(entry_id)
            if not entry:
                continue
            assignments = [{
                'faculty_id': str(item.faculty_id), 'employee_code': item.faculty.employee_code,
                'faculty': item.faculty.name or item.faculty.initials,
            } for item in entry.faculty_assignments.all()]
            row_conflicts = conflicts_by_entry.get(entry_id, [])
            inventory.append({
                'schedule_entry_id': entry_id,
                'course_offering_id': str(entry.course_offering_id),
                'course_code': entry.course_offering.course.code,
                'section_id': str(entry.section_id), 'section': entry.section.name,
                'faculty': assignments,
                'room_id': str(entry.room_id) if entry.room_id else None,
                'room': entry.room.code if entry.room_id else None,
                'room_metadata': ({'room_type': entry.room.room_type, 'capacity': entry.room.capacity,
                                   'active': entry.room.active,
                                   'exclusive_reservation': entry.room.exclusive_reservation,
                                   'reserved_program_id': str(entry.room.reserved_program_id) if entry.room.reserved_program_id else None,
                                   'reserved_year': entry.room.reserved_year} if entry.room_id else None),
                'weekday': entry.weekday, 'start_slot_id': str(entry.start_slot_id),
                'time': entry.start_slot.label, 'activity_type': entry.entry_type,
                'block_length': entry.block_length, 'locked': entry.locked,
                'offering_requirements': {
                    'weekly_periods': entry.course_offering.weekly_periods,
                    'activity_type': entry.course_offering.default_class_type,
                    'required_block_size': entry.course_offering.required_block_size,
                    'allow_remainder_period': entry.course_offering.allow_remainder_period,
                    'room_type_requirement': entry.course_offering.room_type_requirement,
                    'preferred_room_id': str(entry.course_offering.preferred_room_id) if entry.course_offering.preferred_room_id else None,
                },
                'faculty_workload_findings': audit_days.get(entry_id, []),
                'validation_conflicts': row_conflicts,
                'root_cause_keys': sorted({str(item.get('type') or item.get('code')) for item in row_conflicts}
                                          | ({'FACULTY_WORKLOAD'} if entry_id in audit_days else set())),
            })

        proposals = []
        # Candidate checks use the same interactive validator as manual edits/import.
        # They are explicitly local only: other pre-existing errors make the full
        # proposed timetable NOT FEASIBLE until a global solver validates the set.
        workload_ids = set(audit_days)
        room_problem_ids = {entry_id for entry_id, rows in conflicts_by_entry.items()
                            if any((row.get('type') or '').startswith('ROOM_') or
                                   row.get('type') in {'ROOM_TYPE_MISMATCH', 'ROOM_CAPACITY_EXCEEDED', 'ROOM_INACTIVE',
                                                       'REQUIRED_ROOM_MISMATCH', 'REQUIRED_ROOM_TYPE_MISMATCH'}
                                   for row in rows)}
        prioritized_search_ids = sorted(workload_ids) + sorted(room_problem_ids - workload_ids)
        # A rebuild preflight is the gate for any placement search.  If demand
        # exceeds approved section/faculty capacity, local moves cannot be
        # advertised as a feasible plan and are not searched.
        local_search_budget = opts['max_entry_searches'] if rebuild_preflight.get('valid') else 0
        for search_index, entry_id in enumerate(prioritized_search_ids):
            entry = entries.get(entry_id)
            if not entry:
                continue
            proposal = {'schedule_entry_id': entry_id, 'locked': entry.locked,
                        'status': 'NOT FEASIBLE', 'candidates': [],
                        'note': 'Candidate must pass global CP-SAT and full-version validation before approval.'}
            if entry.locked:
                proposal['reason'] = 'Locked entry is preserved; no move proposed.'
                proposals.append(proposal)
                continue
            if search_index >= local_search_budget:
                proposal['reason'] = ('Candidate search not run: REBUILD_UNLOCKED preflight has unresolved hard blockers.'
                                      if not rebuild_preflight.get('valid') else
                                      'Candidate search not run: bounded read-only preview budget reached.')
                proposal['search_complete'] = False
                proposal['candidate_checks'] = 0
                proposals.append(proposal)
                continue
            faculty_ids = [str(item.faculty_id) for item in entry.faculty_assignments.all()]
            template_slots = slots_by_template.get(entry.start_slot.template_id, [])
            attempts = []
            if entry.delivery_mode == 'OFFLINE' and entry_id in room_problem_ids:
                # First test a room-only replacement, preserving the exact slot.
                from rooms.services.eligibility import room_eligibility_error
                calendar = slots_by_template.get(entry.start_slot.template_id, [])
                pos = next((i for i, row in enumerate(calendar) if row.pk == entry.start_slot_id), -1)
                window = calendar[pos:pos + entry.block_length] if pos >= 0 else []
                candidate_slot_ids = [str(row.pk) for row in window]
                for room in room_rows:
                    if room.pk == entry.room_id:
                        continue
                    if room_eligibility_error(room, entry.course_offering, entry.section,
                                              activity_type=entry.entry_type,
                                              weekday=entry.weekday, slot_ids=candidate_slot_ids):
                        continue
                    attempts.append((entry.weekday, entry.start_slot, room.pk))
            # Then test time/day moves while retaining the assigned room.
            room_id = None if entry.delivery_mode == 'ONLINE' else entry.room_id
            attempts.extend((weekday, slot, room_id) for weekday in range(5) for slot in template_slots
                            if weekday != entry.weekday or slot.pk != entry.start_slot_id)
            tried = set()
            checks = 0
            rejected_source_workload = 0
            for weekday, slot, candidate_room_id in attempts:
                signature = (weekday, str(slot.pk), str(candidate_room_id))
                if signature in tried:
                    continue
                tried.add(signature)
                if checks >= 2:
                    break
                checks += 1
                data = {
                    'weekday': weekday, 'start_slot': str(slot.pk),
                    'block_length': entry.block_length,
                    'room': str(candidate_room_id) if candidate_room_id else None,
                    'course_offering': str(entry.course_offering_id), 'section': str(entry.section_id),
                    'entry_type': entry.entry_type, 'delivery_mode': entry.delivery_mode,
                    'faculty_ids': faculty_ids,
                }
                errors = validate_entry(version, data, exclude=entry.pk)
                if not errors:
                    candidate_calendar = slots_by_template.get(slot.template_id, [])
                    candidate_pos = next((i for i, row in enumerate(candidate_calendar) if row.pk == slot.pk), -1)
                    candidate_window = candidate_calendar[candidate_pos:candidate_pos + entry.block_length]
                    workload_after = []
                    for faculty_id in faculty_ids:
                        source_key = (faculty_id, entry.weekday)
                        target_key = (faculty_id, weekday)
                        source_slots = dict(current_faculty_slots[source_key])
                        target_slots = dict(current_faculty_slots[target_key])
                        for old_slot in entry_windows.get(entry_id, []):
                            source_slots.pop(str(old_slot.pk), None)
                            if source_key == target_key:
                                target_slots.pop(str(old_slot.pk), None)
                        for new_slot in candidate_window:
                            target_slots[str(new_slot.pk)] = new_slot
                        workload_after.append({
                            'faculty_id': faculty_id,
                            'before_source_day': faculty_load_from_slots(current_faculty_slots[source_key].values()),
                            'after_source_day': faculty_load_from_slots(source_slots.values()),
                            'before_target_day': faculty_load_from_slots(current_faculty_slots[target_key].values()),
                            'after_target_day': faculty_load_from_slots(target_slots.values()),
                        })
                    limits = workload_limits_by_version(faculty_ids, version)
                    residual_source_violation = any(
                        row['after_source_day']['daily_minutes'] > effective_workload_limits(limits, row['faculty_id'], entry.weekday)[0]
                        or row['after_source_day']['longest_consecutive_minutes'] > effective_workload_limits(limits, row['faculty_id'], entry.weekday)[1]
                        or row['after_target_day']['daily_minutes'] > effective_workload_limits(limits, row['faculty_id'], weekday)[0]
                        or row['after_target_day']['longest_consecutive_minutes'] > effective_workload_limits(limits, row['faculty_id'], weekday)[1]
                        for row in workload_after
                    )
                    if residual_source_violation:
                        rejected_source_workload += 1
                        continue
                    room_before_slots = dict(current_room_slots.get(str(entry.room_id), {})) if entry.room_id else {}
                    for old_slot in entry_windows.get(entry_id, []):
                        room_before_slots.pop(str(old_slot.pk), None)
                    room_after_slots = dict(room_before_slots)
                    if candidate_room_id:
                        room_after_slots = dict(current_room_slots.get(str(candidate_room_id), {}))
                        if str(candidate_room_id) == str(entry.room_id):
                            for old_slot in entry_windows.get(entry_id, []):
                                room_after_slots.pop(str(old_slot.pk), None)
                        for new_slot in candidate_window:
                            room_after_slots[str(new_slot.pk)] = new_slot
                    proposal['candidates'].append({
                        'weekday': weekday, 'start_slot_id': str(slot.pk), 'time': slot.label,
                        'room_id': str(candidate_room_id) if candidate_room_id else None,
                        'room': next((room.code for room in room_rows if room.pk == candidate_room_id), None),
                        'check': 'LOCALLY VALID ONLY', 'status': 'NOT FEASIBLE',
                        'faculty_workload_before_after': workload_after,
                        'room_utilization_before_after': {
                            'source_room_id': str(entry.room_id) if entry.room_id else None,
                            'source_room_occupied_minutes_before': sum(slot_duration_minutes(x) for x in current_room_slots.get(str(entry.room_id), {}).values()) if entry.room_id else 0,
                            'source_room_occupied_minutes_after': sum(slot_duration_minutes(x) for x in room_before_slots.values()) if entry.room_id else 0,
                            'target_room_id': str(candidate_room_id) if candidate_room_id else None,
                            'target_room_occupied_minutes_before': sum(slot_duration_minutes(x) for x in current_room_slots.get(str(candidate_room_id), {}).values()) if candidate_room_id else 0,
                            'target_room_occupied_minutes_after': sum(slot_duration_minutes(x) for x in room_after_slots.values()) if candidate_room_id else 0,
                            'whole_timetable_after_not_computed': True,
                        },
                    })
                    if len(proposal['candidates']) >= opts['max_candidates_per_entry']:
                        break
            if not proposal['candidates']:
                proposal['reason'] = 'No locally valid move found while preserving faculty, course, section, activity, practical block and both source/target-day workload caps.'
            else:
                proposal['reason'] = 'Moves pass entry-level checks only; global combination has not been proven.'
            proposal['candidate_checks'] = checks
            proposal['rejected_for_residual_workload'] = rejected_source_workload
            proposal['search_complete'] = checks < 2 or len(proposal['candidates']) >= opts['max_candidates_per_entry']
            if not proposal['search_complete']:
                proposal['reason'] += ' Candidate scan was bounded; alternatives remain unverified.'
            proposals.append(proposal)

        after_fingerprint = fingerprint(version)
        after_count = version.entries.count()
        after_assignments = version.entries.values_list('faculty_assignments__id', flat=True).count()
        errors_by_code = Counter(item.get('code') or item.get('type') or 'UNKNOWN'
                                 for item in validation['conflicts'])
        preflight_by_code = Counter(item.get('code') or 'UNKNOWN' for item in preflight.get('errors', []))
        room_utilization_before = [{
            'room_id': str(room.pk), 'room': room.code, 'active': room.active,
            'room_type': room.room_type, 'capacity': room.capacity,
            'occupied_unique_slot_minutes': sum(slot_duration_minutes(slot)
                                                for slot in current_room_slots.get(str(room.pk), {}).values()),
        } for room in room_rows]
        dimensions = {
            'faculty': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
            'section': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
            'day': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
            'room': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
            'course_offering': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
            'practical_block': defaultdict(lambda: {'entry_ids': set(), 'conflict_types': set()}),
        }
        for row in inventory:
            codes = {str(item.get('type') or item.get('code') or 'UNKNOWN') for item in row['validation_conflicts']}
            if row['faculty_workload_findings']:
                codes.add('FACULTY_WORKLOAD')
            keys = {
                'section': [row['section_id']], 'day': [str(row['weekday'])],
                'room': [row['room_id'] or 'UNASSIGNED'],
                'course_offering': [row['course_offering_id']],
                'faculty': [item['faculty_id'] for item in row['faculty']],
                'practical_block': ([f"{row['course_offering_id']}:{row['weekday']}:{row['start_slot_id']}:{row['block_length']}"]
                                    if row['activity_type'] == 'PRACTICAL' else []),
            }
            for dimension, values in keys.items():
                for key in values:
                    dimensions[dimension][key]['entry_ids'].add(row['schedule_entry_id'])
                    dimensions[dimension][key]['conflict_types'].update(codes)
        dimension_groups = {
            key: [{'key': group_key, 'unique_entry_count': len(value['entry_ids']),
                   'entry_ids': sorted(value['entry_ids']),
                   'conflict_types': sorted(value['conflict_types'])}
                  for group_key, value in groups.items()]
            for key, groups in dimensions.items()
        }
        rebuild_errors_by_code = Counter(item.get('code') or 'UNKNOWN' for item in rebuild_preflight.get('errors', []))
        section_capacity_blockers = [item for item in rebuild_preflight.get('errors', [])
                                     if item.get('code') == 'SECTION_WEEKLY_CAPACITY_EXCEEDED']
        faculty_capacity_blockers = [item for item in rebuild_preflight.get('errors', [])
                                     if item.get('code') == 'FACULTY_DAILY_CAPACITY_INSUFFICIENT']
        disputed_offerings = (academic_audit or {}).get('proposed_items', [])
        pending_disputed_offerings = [{
            'offering_id': item.get('offering_id'), 'section': item.get('section'),
            'course_code': item.get('course_code'), 'activity_type': item.get('activity_type'),
            'weekly_periods': item.get('weekly_periods_before'),
            'approval_state': (academic_audit or {}).get('approval_state', 'NOT_VERIFIED'),
            'action': item.get('proposed_action'),
            'schedule_entry_ids_in_v5': [str(entry.pk) for entry in entries.values()
                                         if str(entry.course_offering_id) == str(item.get('offering_id'))],
        } for item in disputed_offerings]
        global_preview = {'status': 'BLOCKED_BY_ACADEMIC_DATA', 'cp_sat_run': False,
                          'solver_status': 'BLOCKED_BY_ACADEMIC_DATA',
                          'reason': 'REBUILD_UNLOCKED preflight failed. CP-SAT was not run; this is not a solver infeasibility result.'}
        if rebuild_preflight.get('valid'):
            from scheduling.services.v5_global_preview import solve_v5_global_preview
            global_preview = solve_v5_global_preview(
                version, rebuild_scope, max_seconds=opts['max_solve_seconds'])

        feasible_solution = (global_preview.get('status') in {'OPTIMAL', 'FEASIBLE'}
                             and (global_preview.get('post_validation') or {}).get('valid') is True)
        global_preview['solution_accepted_for_review'] = feasible_solution
        global_preview['entries_modified'] = False
        global_preview['master_data_modified'] = False

        report = {
            'report_type': 'v5_draft_read_only_conflict_resolution_plan',
            'generated_at': timezone.now().isoformat(), 'read_only': True,
            'database_mutations': False,
            'target': {'version_id': TARGET_V5_ID, 'version_no': 5, 'status': version.status,
                       'entry_count_before': before_count, 'faculty_assignments_before': before_assignments,
                       'entry_count_after': after_count, 'faculty_assignments_after': after_assignments,
                       'fingerprint_before': before_fingerprint, 'fingerprint_after': after_fingerprint,
                       'unchanged': before_fingerprint == after_fingerprint and before_count == after_count
                                    and before_assignments == after_assignments},
            'policy': {'daily_limit_minutes': 300, 'approved_daily_limit_max_minutes': 360, 'continuous_limit_minutes': 180,
                       'practical_blocks_preserved': True, 'weekly_limit_changed': False},
            'audit_source': {'path': str(audit_path), 'entry_count_matches': v5_audit['entry_count'] == before_count,
                             'audit_version_id_matches': v5_audit['version_id'] == TARGET_V5_ID},
            'current_validation': {'valid': validation['valid'], 'error_count': validation['error_count'],
                                   'errors_by_code': dict(errors_by_code),
                                   'preflight_valid': preflight.get('valid'),
                                   'preflight_error_count': len(preflight.get('errors', [])),
                                   'preflight_errors_by_code': dict(preflight_by_code),
                                   'preflight_errors': preflight.get('errors', []),
                                   'rebuild_unlocked_preflight_valid': rebuild_preflight.get('valid'),
                                   'rebuild_unlocked_preflight_errors_by_code': dict(rebuild_errors_by_code),
                                   'rebuild_unlocked_preflight_errors': rebuild_preflight.get('errors', [])},
            'deduplication': {'unique_affected_schedule_entries': len(inventory),
                              'entry_ids_deduplicated': True,
                              'validation_error_count_is_not_a_move_count': True},
            'root_cause_groups': [{'type': str(key[0]), 'faculty_id': key[1], 'weekday': key[2],
                                   'finding_count': len(rows)} for key, rows in root_groups.items()],
            'grouped_inventory_dimensions': dimension_groups,
            'conflict_inventory': inventory,
            'candidate_proposals': proposals,
            'room_utilization': {'before': room_utilization_before,
                                 'after': None,
                                 'after_note': 'No combined candidate set is verified; no global after-state is asserted.'},
            'academic_blockers': {
                'section_weekly_capacity_shortages': section_capacity_blockers,
                'faculty_capacity_shortages_under_current_assignments': faculty_capacity_blockers,
                'disputed_course_offerings': pending_disputed_offerings,
                'room_master_reconciliation_required': [
                    {'room_id': item['room_id'], 'room': item['room'],
                     'entry_ids': [row['schedule_entry_id'] for row in inventory
                                   if row['room_id'] == item['room_id'] and row['validation_conflicts']]}
                    for item in inventory if item['room_id'] and item['room_metadata'] and
                    any((c.get('type') or '').startswith('ROOM_') for c in item['validation_conflicts'])
                ],
            },
            'global_feasibility': global_preview,
            'global_solution_entries': global_preview.get('candidate_entries', []),
            'global_solution_validation': global_preview.get('post_validation'),
            'global_solution_note': ('A full global candidate allocation is provided for academic review only; it has not been applied.'
                                     if feasible_solution else
                                     'No globally validated solution is available. Do not apply any local candidate proposal.'),
            'academic_decisions': [
                'Review the seven disputed CourseOffering rows individually; do not deactivate or exclude without approval.',
                'Resolve section capacity shortages against approved course requirements while preserving OFF days.',
                'Resolve faculty capacity gaps through approved assignment changes or an authorized policy decision; no reassignment was proposed.',
                'Confirm whether room-type/capacity/inactive conflicts arise from allocation choices or room master data; do not edit master records automatically.',
            ],
            'safety': {'entries_modified': False, 'master_data_modified': False,
                       'other_versions_modified': False, 'production_accessed': False},
        }
        out = Path(opts['output']).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
        self.stdout.write(json.dumps({'output': str(out), 'entry_count': after_count,
                                      'validation_errors': validation['error_count'],
                                      'candidate_proposals': len(proposals),
                                      'locally_valid_candidates': sum(len(x['candidates']) for x in proposals),
                                      'global_status': report['global_feasibility']['status'],
                                      'unchanged': report['target']['unchanged']}, indent=2))
