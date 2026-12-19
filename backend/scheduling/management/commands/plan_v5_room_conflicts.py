import json
from collections import Counter, defaultdict
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from ortools.sat.python import cp_model

from common.models import TimeSlot
from rooms.models import Room, RoomAvailability, RoomEligibilityException
from rooms.services.eligibility import room_eligibility_error
from scheduling.models import ScheduleEntry, TimetableVersion
from scheduling.services.validation import validate_version
from scheduling.solver.service import fingerprint


TARGET_V5_ID = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67'
ROOM_ERROR_TYPES = {
    'ROOM_TYPE_MISMATCH', 'ROOM_CAPACITY_EXCEEDED', 'ROOM_INACTIVE',
    'ROOM_YEAR_RESTRICTION', 'ROOM_PROGRAM_YEAR_RESTRICTION',
    'ROOM_ELIGIBILITY_EXCEPTION_DENIED', 'FIXED_ROOM_RESERVED',
    'FIXED_ROOM_UNAVAILABLE', 'MTECH_RESERVED_ROOM_REQUIRED',
    'MTECH_RESERVED_ROOM_UNAVAILABLE', 'REQUIRED_ROOM_MISMATCH',
    'REQUIRED_ROOM_TYPE_MISMATCH', 'ROOM_UNAVAILABLE', 'ROOM_CLASH',
}


class Command(BaseCommand):
    help = 'Build a read-only global room reassignment preview for the exact local v5 DRAFT.'

    def add_arguments(self, parser):
        parser.add_argument('--output', default='../artifacts/v5_room_conflict_plan_2026-10-13.json')
        parser.add_argument('--max-solve-seconds', type=int, default=90)

    def handle(self, *args, **options):
        if options['max_solve_seconds'] < 1:
            raise CommandError('--max-solve-seconds must be positive.')
        try:
            version = TimetableVersion.objects.select_related('timetable').get(pk=TARGET_V5_ID)
        except TimetableVersion.DoesNotExist as exc:
            raise CommandError(f'Local v5 {TARGET_V5_ID} was not found.') from exc
        if version.version_no != 5 or version.status != TimetableVersion.Status.DRAFT:
            raise CommandError('Target UUID is not local v5 DRAFT; refusing to plan against another version.')

        before_fp = fingerprint(version)
        entries = list(version.entries.select_related(
            'section__program', 'course_offering__course', 'course_offering__preferred_room',
            'room__reserved_program', 'start_slot__template',
        ).prefetch_related('faculty_assignments__faculty').order_by('id'))
        current = validate_version(version)
        room_errors = [row for row in current['conflicts']
                       if (row.get('code') or row.get('type')) in ROOM_ERROR_TYPES]
        entry_index = {str(entry.pk): entry for entry in entries}

        # Include both sides of any room overlap: validator results can point
        # from the first allocation to its conflicting peer.
        affected_ids = {str(row['entry_id']) for row in room_errors if row.get('entry_id')}
        for row in room_errors:
            if row.get('type') == 'ROOM_CLASH' and row.get('conflicting_entry_id'):
                affected_ids.add(str(row['conflicting_entry_id']))

        calendars = {}
        windows = {}
        for entry in entries:
            calendar = calendars.setdefault(entry.start_slot.template_id,
                list(TimeSlot.objects.filter(template_id=entry.start_slot.template_id).order_by('order')))
            position = next((i for i, slot in enumerate(calendar) if slot.pk == entry.start_slot_id), -1)
            windows[str(entry.pk)] = calendar[position:position + entry.block_length] if position >= 0 else []

        # Build occupied room slots for entries not participating in the solve.
        affected_slot_keys = set()
        for entry_id in affected_ids:
            entry = entry_index.get(entry_id)
            if entry:
                affected_slot_keys.update((entry.weekday, str(slot.pk)) for slot in windows[entry_id])
        unavailable = defaultdict(set)
        for row in RoomAvailability.objects.filter(status__in=('BLOCKED', 'MAINTENANCE')).values(
                'room_id', 'weekday', 'time_slot_id'):
            if row['weekday'] is not None:
                unavailable[(str(row['room_id']), row['weekday'])].add(str(row['time_slot_id']))
        exceptions = list(RoomEligibilityException.objects.filter(active=True).select_related('course', 'program'))
        rooms = list(Room.objects.filter(active=True).select_related('reserved_program').order_by('code'))

        fixed_occupancy = defaultdict(set)
        for entry in entries:
            if str(entry.pk) in affected_ids or not entry.room_id:
                continue
            for slot in windows[str(entry.pk)]:
                fixed_occupancy[(entry.weekday, str(slot.pk))].add(str(entry.room_id))

        candidate_rooms = {}
        rejection_reasons = {}
        rejection_details = {}
        for entry_id in sorted(affected_ids):
            entry = entry_index.get(entry_id)
            if not entry:
                continue
            slot_ids = [str(slot.pk) for slot in windows[entry_id]]
            candidates, rejected, rejected_details = [], Counter(), []
            for room in rooms:
                if entry.locked and str(room.pk) != str(entry.room_id):
                    rejected['LOCKED_ENTRY_CANNOT_CHANGE_ROOM'] += 1
                    rejected_details.append({'room': room.code, 'reason': 'LOCKED_ENTRY_CANNOT_CHANGE_ROOM'})
                    continue
                error = room_eligibility_error(
                    room, entry.course_offering, entry.section,
                    activity_type=entry.entry_type, weekday=entry.weekday,
                    slot_ids=slot_ids, exceptions=exceptions,
                    blocked_slots={(str(room.pk), entry.weekday, slot_id)
                                   for slot_id in unavailable[(str(room.pk), entry.weekday)]},
                )
                if error:
                    rejected[error['code']] += 1
                    rejected_details.append({'room': room.code, 'reason': error['code'],
                                             'message': error.get('message')})
                    continue
                occupying_entries = [other for other in entries
                    if str(other.pk) not in affected_ids and other.room_id == room.pk
                    and other.weekday == entry.weekday
                    and any(str(slot.pk) in slot_ids for slot in windows[str(other.pk)])]
                if occupying_entries:
                    rejected['ROOM_OCCUPIED_BY_UNCHANGED_ENTRY'] += 1
                    rejected_details.append({'room': room.code,
                        'reason': 'ROOM_OCCUPIED_BY_UNCHANGED_ENTRY',
                        'occupying_entries': [{
                            'entry_id': str(other.pk), 'section': other.section.name,
                            'course_code': other.course_offering.course.code,
                            'time_slot': other.start_slot.label, 'locked': other.locked,
                        } for other in occupying_entries]})
                    continue
                candidates.append(room)
            candidate_rooms[entry_id] = candidates
            rejection_reasons[entry_id] = dict(rejected)
            # The master snapshot and per-entry counts already account for
            # routine type rejections. Keep exact blocking details only where
            # the entry has no candidate domain, to keep the audit reviewable.
            rejection_details[entry_id] = ([item for item in rejected_details
                if item['reason'] != 'ROOM_TYPE_MISMATCH'] if not candidates else [])

        empty_domains = [entry_id for entry_id, choices in candidate_rooms.items() if not choices]
        assignments = {}
        globally_unassigned_ids = []
        solver_status = 'NOT_RUN'
        solver_wall_time = 0.0
        solvable_ids = [entry_id for entry_id, choices_for_entry in candidate_rooms.items() if choices_for_entry]
        if solvable_ids:
            model = cp_model.CpModel()
            choices = {}
            unassigned = {}
            unresolved_penalty = len(solvable_ids) + 1
            for entry_id in solvable_ids:
                room_choices = candidate_rooms[entry_id]
                entry_vars = []
                for room in room_choices:
                    variable = model.NewBoolVar(f'entry_{entry_id}_room_{room.pk}')
                    choices[(entry_id, str(room.pk))] = variable
                    entry_vars.append(variable)
                unassigned[entry_id] = model.NewBoolVar(f'entry_{entry_id}_unassigned')
                model.AddExactlyOne([*entry_vars, unassigned[entry_id]])
            # Pairwise conflict constraints for affected allocations sharing
            # any occupied weekday/slot. Unaffected allocations are constants
            # already excluded from candidate domains above.
            ids = sorted(solvable_ids)
            for i, first_id in enumerate(ids):
                first = entry_index[first_id]
                first_slots = {str(slot.pk) for slot in windows[first_id]}
                for second_id in ids[i + 1:]:
                    second = entry_index[second_id]
                    if first.weekday != second.weekday or not first_slots.intersection(
                            str(slot.pk) for slot in windows[second_id]):
                        continue
                    for room in set(r.pk for r in candidate_rooms[first_id]).intersection(
                            r.pk for r in candidate_rooms[second_id]):
                        model.Add(choices[(first_id, str(room))] + choices[(second_id, str(room))] <= 1)
            objective_terms = [unassigned[entry_id] * unresolved_penalty for entry_id in solvable_ids]
            for entry_id, room_choices in candidate_rooms.items():
                original = str(entry_index[entry_id].room_id or '')
                for room in room_choices:
                    variable = choices[(entry_id, str(room.pk))]
                    if str(room.pk) != original:
                        objective_terms.append(variable)
            model.Minimize(sum(objective_terms) if objective_terms else 0)
            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = options['max_solve_seconds']
            solver.parameters.num_search_workers = 8
            status = solver.Solve(model)
            solver_status = solver.StatusName(status)
            solver_wall_time = solver.WallTime()
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                for entry_id, room_choices in candidate_rooms.items():
                    selected_room = next((room for room in room_choices
                        if solver.Value(choices[(entry_id, str(room.pk))])), None)
                    if selected_room:
                        assignments[entry_id] = str(selected_room.pk)
                    else:
                        globally_unassigned_ids.append(entry_id)
        elif not affected_ids:
            solver_status = 'NO_ROOM_CONFLICTS'

        room_by_id = {str(room.pk): room for room in rooms}
        assignment_entry_by_room_slot = defaultdict(list)
        for assigned_id, assigned_room_id in assignments.items():
            assigned_entry = entry_index[assigned_id]
            for occupied_slot in windows[assigned_id]:
                assignment_entry_by_room_slot[(assigned_entry.weekday, str(occupied_slot.pk), assigned_room_id)].append(assigned_id)
        proposed_rows = []
        for entry_id in sorted(affected_ids):
            entry = entry_index.get(entry_id)
            if not entry:
                continue
            new_room_id = assignments.get(entry_id)
            new_room = room_by_id.get(new_room_id or '')
            errors_for_entry = [row for row in room_errors if row.get('entry_id') == entry_id or
                                row.get('conflicting_entry_id') == entry_id]
            global_blockers = []
            if entry_id in globally_unassigned_ids:
                for candidate in candidate_rooms.get(entry_id, []):
                    blockers = sorted({other_id for slot in windows[entry_id]
                        for other_id in assignment_entry_by_room_slot.get(
                            (entry.weekday, str(slot.pk), str(candidate.pk)), [])})
                    if blockers:
                        global_blockers.append({'candidate_room': candidate.code,
                            'blocking_proposed_entries': [{
                                'entry_id': other_id,
                                'section': entry_index[other_id].section.name,
                                'course_code': entry_index[other_id].course_offering.course.code,
                                'day': entry_index[other_id].get_weekday_display(),
                                'time_slot': entry_index[other_id].start_slot.label,
                            } for other_id in blockers]})
            proposed_rows.append({
                'schedule_entry_id': entry_id,
                'section_id': str(entry.section_id), 'section': entry.section.name,
                'course_offering_id': str(entry.course_offering_id),
                'course_code': entry.course_offering.course.code,
                'activity_type': entry.entry_type, 'weekday': entry.weekday,
                'day': entry.get_weekday_display(), 'time_slot': entry.start_slot.label,
                'block_length': entry.block_length, 'locked': entry.locked,
                'fixed_room_code': _fixed_room_code(entry),
                'offering_requirement': entry.course_offering.room_type_requirement,
                'required_room_type': _required_room(entry),
                'section_strength': entry.section.student_strength,
                'original_room': _room_snapshot(entry.room),
                'proposed_room': _room_snapshot(new_room),
                'room_conflicts': errors_for_entry,
                'candidate_room_codes': [room.code for room in candidate_rooms.get(entry_id, [])],
                'candidate_rejections': rejection_reasons.get(entry_id, {}),
                'candidate_rejection_details': rejection_details.get(entry_id, []),
                'global_blockers': global_blockers,
                'status': ('UNCHANGED' if new_room_id == str(entry.room_id) else
                           'PROPOSED' if new_room_id else
                           'UNRESOLVED_GLOBAL_ROOM_CONFLICT' if candidate_rooms.get(entry_id) else
                           'NO_ELIGIBLE_ROOM'),
            })

        changed_overrides = {entry_id: room_id for entry_id, room_id in assignments.items()
                             if str(entry_index[entry_id].room_id or '') != room_id}
        after = validate_version(version, room_overrides=changed_overrides) if assignments else current
        before_counts = Counter((row.get('code') or row.get('type') or 'UNKNOWN') for row in current['conflicts'])
        after_counts = Counter((row.get('code') or row.get('type') or 'UNKNOWN') for row in after['conflicts'])
        targeted_codes = ROOM_ERROR_TYPES
        before_room_count = sum(before_counts[code] for code in targeted_codes)
        after_room_count = sum(after_counts[code] for code in targeted_codes)

        groupings = {}
        for key_name, key_fn in (
            ('room', lambda row: (row['original_room'] or {}).get('code') or 'UNASSIGNED'),
            ('course', lambda row: row['course_code']),
            ('section', lambda row: row['section']),
        ):
            groups = defaultdict(list)
            for row in proposed_rows:
                groups[key_fn(row)].append(row['schedule_entry_id'])
            groupings[key_name] = [{'key': key, 'entry_count': len(ids), 'entry_ids': sorted(ids)}
                                   for key, ids in sorted(groups.items())]

        full_globally_valid = bool(assignments or not affected_ids) and after['valid']
        report = {
            'report_type': 'v5_draft_global_room_reassignment_preview',
            'generated_at': timezone.now().isoformat(), 'read_only': True,
            'database_mutations': False,
            'target': {'version_id': str(version.pk), 'version_no': 5, 'status': version.status,
                       'entries': len(entries), 'fingerprint_before': before_fp,
                       'fingerprint_after': fingerprint(version), 'entries_modified': False},
            'room_audit': {
                'room_conflict_counts_before': dict(before_counts),
                'room_conflict_total_before': before_room_count,
                'full_validation_before': {'valid': current['valid'],
                    'error_count': current['error_count'], 'errors_by_type': dict(before_counts)},
                'affected_entry_count': len(affected_ids),
                'room_master_snapshot': [{
                    'room_id': str(room.pk), 'code': room.code, 'room_type': room.room_type,
                    'capacity': room.capacity, 'active': room.active,
                    'allowed_year': room.allowed_year,
                    'exclusive_reservation': room.exclusive_reservation,
                    'reserved_program_id': str(room.reserved_program_id) if room.reserved_program_id else None,
                    'reserved_year': room.reserved_year,
                } for room in Room.objects.select_related('reserved_program').order_by('code')],
                'grouped_by': groupings,
                'entries': proposed_rows,
            },
            'global_room_optimization': {
                'solver': 'OR-Tools CP-SAT', 'status': solver_status,
                'wall_time_seconds': solver_wall_time,
                'objective': 'First minimize unresolved affected entries, then minimize room changes; preserve course/faculty/section/day/slot/block assignments.',
                'max_solve_seconds': options['max_solve_seconds'],
                'solution_found': bool(assignments or not affected_ids),
                'complete_solution': bool((not empty_domains) and (not globally_unassigned_ids) and (assignments or not affected_ids)),
                'changed_entry_count': len(changed_overrides),
                'unresolved_entry_ids': sorted(set(empty_domains + globally_unassigned_ids)),
                'full_timetable_valid': full_globally_valid,
                'room_conflict_counts_after': dict(after_counts),
                'room_conflict_total_after': after_room_count,
                'unresolved_room_conflicts_after': [row for row in after['conflicts']
                    if (row.get('code') or row.get('type')) in targeted_codes],
                'full_validation': {'valid': after['valid'], 'error_count': after['error_count'],
                    'errors_by_type': dict(after_counts),
                    'non_room_conflict_count': sum(count for code, count in after_counts.items()
                                                    if code not in targeted_codes)},
                'interpretation': ('All proposed room assignments pass whole-version validation.' if full_globally_valid else
                    'A partial room allocation was optimized, but one or more entries lack an eligible room or conflict with another forced room allocation; any room assignment shown is only a preview. Existing non-room blockers also remain.' if empty_domains or globally_unassigned_ids else
                    'Room assignments were not globally validated as a clean timetable; the proposal is a room-allocation preview, and existing non-room blockers remain.'),
            },
            'groups_by_root_cause': [
                {'code': code, 'count': before_counts[code],
                 'entry_ids': sorted({str(row.get('entry_id')) for row in room_errors
                                      if (row.get('code') or row.get('type')) == code and row.get('entry_id')})}
                for code in sorted(targeted_codes) if before_counts[code]
            ],
            'safety': {'schedule_entries_modified': False, 'room_master_modified': False,
                       'course_offerings_modified': False, 'other_versions_modified': False,
                       'production_accessed': False},
        }
        output = Path(options['output']).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
        self.stdout.write(json.dumps({'output': str(output), 'room_conflicts_before': before_room_count,
            'affected_entries': len(affected_ids), 'solver_status': solver_status,
            'changed_entries': len(changed_overrides), 'room_conflicts_after': after_room_count,
            'full_timetable_valid': full_globally_valid, 'entries_modified': False}, indent=2))


def _room_snapshot(room):
    if not room:
        return None
    return {'id': str(room.pk), 'code': room.code, 'room_type': room.room_type,
            'capacity': room.capacity, 'active': room.active}


def _fixed_room_code(entry):
    from rooms.services.eligibility import required_course_room_code, required_mtech_room_code
    return required_course_room_code(entry.course_offering) or required_mtech_room_code(entry.section)


def _required_room(entry):
    from rooms.services.eligibility import normalize_room_type_requirement
    return normalize_room_type_requirement(entry.course_offering.room_type_requirement) or None
