"""Side-effect-free CP-SAT preview for rebuilding unlocked timetable entries."""

from collections import Counter, defaultdict
from time import perf_counter

from ortools.sat.python import cp_model

from common.models import TimeSlot
from faculty.workload import slot_duration_minutes, workload_limits_by_version
from scheduling.services.validation import validate_generated_entries
from scheduling.solver.engine import build_candidates, build_requirements, fixed_occupancy
from scheduling.solver.objective import build_objective_context, candidate_score
from scheduling.solver.service import (
    _build_occurrence_model,
    _group_occurrences,
    _required_offline_sections,
)


def solve_v5_global_preview(version, scope, max_seconds=90, random_seed=42):
    """Solve in memory only; caller must gate this behind successful preflight."""
    started = perf_counter()
    config = {
        'mode': 'REBUILD_UNLOCKED', 'section_ids': sorted(map(str, scope)),
        'max_solve_seconds': max(1, int(max_seconds)), 'random_seed': int(random_seed),
        'soft_constraints': {'preserve_existing': True},
    }
    requirements, requirement_errors = build_requirements(version, config)
    if requirement_errors:
        return {'status': 'BLOCKED_BY_ACADEMIC_DATA', 'cp_sat_run': False,
                'reason': 'Requirement construction returned blocking errors.',
                'blocking_errors': requirement_errors, 'elapsed_seconds': perf_counter() - started}

    profile = {}
    candidates, diagnostics = build_candidates(version, requirements, config, profile)
    errors = [row for row in diagnostics if row.get('severity') != 'WARNING'
              and row.get('code') != 'ROOM_ELIGIBILITY_EXCEPTION_APPLIED']
    if errors:
        return {'status': 'BLOCKED_BY_ACADEMIC_DATA', 'cp_sat_run': False,
                'reason': 'Candidate construction found a requirement with no valid placements.',
                'blocking_errors': errors, 'candidate_count': sum(map(len, candidates.values())),
                'elapsed_seconds': perf_counter() - started}

    groups = _group_occurrences(requirements, candidates)
    room_group_sizes = profile['_room_group_sizes']
    required_offline = _required_offline_sections(version, requirements, config['mode'], config['section_ids'])
    fixed_faculty = fixed_occupancy(version, config['mode'], config['section_ids'])[1]
    slot_rows = list(TimeSlot.objects.filter(template__institution=version.timetable.institution)
                     .select_related('template').order_by('template_id', 'order'))
    slot_durations = {str(slot.pk): slot_duration_minutes(slot) for slot in slot_rows}
    faculty_ids = {assignment.faculty_id for requirement in requirements for assignment in requirement.faculty}
    limits = workload_limits_by_version(faculty_ids, version)
    model, variables, _assumptions, _group_variables = _build_occurrence_model(
        groups, room_group_sizes, required_offline_section_ids=required_offline,
        fixed_faculty=fixed_faculty, workload_limits=limits,
        slot_durations=slot_durations, slot_rows=slot_rows,
    )

    # Lexicographic disruption objective: keeping the existing time placement
    # dominates room retention, which dominates all soft balancing preferences.
    entries = list(version.entries.filter(locked=False, section_id__in=config['section_ids'])
                   .select_related('start_slot').prefetch_related('faculty_assignments'))
    room_group_by_room = profile['_room_group_by_room']
    exact_placements = set()
    offering_time_placements = set()
    offering_room_groups = defaultdict(set)
    for entry in entries:
        course = str(entry.course_offering_id)
        exact_placements.add((course, entry.weekday, str(entry.start_slot_id), entry.block_length,
                              room_group_by_room.get(str(entry.room_id), '') if entry.room_id else ''))
        offering_time_placements.add((course, entry.weekday, str(entry.start_slot_id), entry.block_length))
        if entry.room_id:
            group_id = room_group_by_room.get(str(entry.room_id))
            if group_id:
                offering_room_groups[course].add(group_id)
    preferred_groups = {row['course_offering_id']: row['preferred_room_group_id']
                        for row in profile.get('requirements', [])
                        if row.get('preferred_room_candidate_count') and row.get('preferred_room_group_id')}
    context = build_objective_context(version, room_group_by_room,
                                      profile['_room_slot_orders'],
                                      preferred_room_groups=preferred_groups)
    occurrence_count = max(1, sum(group['occurrence_count'] for group in groups))
    # Bound each objective tier across the *entire* solution so no number of
    # lower-tier improvements can compensate for one higher-tier regression.
    per_choice_score_span = 20_000
    room_bonus = per_choice_score_span * occurrence_count + 1
    per_choice_room_span = 2 * room_bonus + per_choice_score_span
    move_bonus = per_choice_room_span * occurrence_count + 1
    objective_vars, objective_terms = [], []
    requirement_group = {item.requirement_id: group['requirement_id']
                         for group in groups for item in group['requirements']}
    for variable, candidate, _group_id in variables:
        course = str(candidate.course_offering_id)
        room_group = candidate.room_id if candidate.delivery_mode != 'ONLINE' else ''
        same_time = (course, candidate.weekday, str(candidate.start_slot_id), candidate.block_length)
        exact = (*same_time, room_group)
        score = max(-10_000, min(10_000, int(candidate_score(candidate, version, config, context))))
        coefficient = score
        if same_time in offering_time_placements:
            coefficient += move_bonus
        if room_group and room_group in offering_room_groups[course]:
            coefficient += room_bonus
        # Existing exact room/time placements are also preferred among ties.
        if exact in exact_placements:
            coefficient += room_bonus
        objective_vars.append(variable)
        objective_terms.append(coefficient)
    soft_workload_variables = getattr(model, '_workload_soft_variables', [])
    soft_penalty = max(1, 20_001 * occurrence_count + 1)
    if soft_workload_variables:
        objective_vars.extend(soft_workload_variables)
        objective_terms.extend([-soft_penalty] * len(soft_workload_variables))
    model.Maximize(sum(variable * coefficient for variable, coefficient in zip(objective_vars, objective_terms)))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1, int(max_seconds))
    solver.parameters.random_seed = int(random_seed)
    solver.parameters.num_search_workers = 8
    solve_started = perf_counter()
    status_code = solver.Solve(model)
    solve_elapsed = perf_counter() - solve_started
    status_name = {
        cp_model.OPTIMAL: 'OPTIMAL', cp_model.FEASIBLE: 'FEASIBLE',
        cp_model.INFEASIBLE: 'INFEASIBLE', cp_model.MODEL_INVALID: 'MODEL_INVALID',
    }.get(status_code, 'UNKNOWN / TIMEOUT')
    result = {
        'status': status_name, 'cp_sat_run': True, 'solver_status': status_name,
        'solve_seconds': solve_elapsed, 'max_solve_seconds': int(max_seconds),
        'requirement_count': len(requirements), 'occurrence_group_count': len(groups),
        'candidate_count': len(variables), 'variable_count': len(model.Proto().variables),
        'constraint_count': len(model.Proto().constraints),
        'objective_value': solver.ObjectiveValue() if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        'best_bound': solver.BestObjectiveBound() if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        'reason': 'Global hard-constraint model solved in memory; no timetable rows were written.'
                  if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE)
                  else 'CP-SAT did not produce a validated feasible candidate.',
    }
    if status_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result['elapsed_seconds'] = perf_counter() - started
        return result

    members_by_group = {group['requirement_id']: sorted(group['requirements'], key=lambda item: item.requirement_id)
                        for group in groups}
    room_members = profile['_room_group_members']
    chosen_by_group = defaultdict(list)
    for variable, candidate, group_id in variables:
        if not solver.BooleanValue(variable):
            continue
        chosen_by_group[group_id].append(candidate)
    proposed = []
    for group_id, group_candidates in chosen_by_group.items():
        requirements_for_group = members_by_group[group_id]
        if len(group_candidates) != len(requirements_for_group):
            result.update(status='POST_VALIDATION_FAILED', solver_status=status_name,
                          reason='Selected occurrences did not map one-to-one to requirements.')
            result['elapsed_seconds'] = perf_counter() - started
            return result
        for requirement, candidate in zip(requirements_for_group, group_candidates):
            room_id = None
            if candidate.delivery_mode != 'ONLINE':
                room_id = (room_members.get(candidate.room_id) or [candidate.room_id])[0]
            proposed.append({
                'requirement_id': requirement.requirement_id,
                'course_offering_id': requirement.course_offering_id,
                'section_id': requirement.section_id,
                'weekday': candidate.weekday,
                'start_slot_id': candidate.start_slot_id,
                'occupied_slot_ids': list(candidate.occupied_slot_ids),
                'block_length': candidate.block_length,
                'room_id': str(room_id) if room_id else None,
                'faculty': [{'faculty_id': item.faculty_id, 'role': item.role} for item in candidate.faculty],
                'entry_type': candidate.entry_type,
                'delivery_mode': candidate.delivery_mode,
            })
    post_validation = validate_generated_entries(
        version, proposed, requirements, mode=config['mode'], scope=config['section_ids'])
    result['candidate_entries'] = proposed
    result['post_validation'] = post_validation
    if not post_validation['valid']:
        result.update(status='POST_VALIDATION_FAILED',
                      reason='CP-SAT returned an allocation that failed independent full post-generation validation.')
    result['elapsed_seconds'] = perf_counter() - started
    return result
