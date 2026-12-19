"""Read-only workload analysis and approved, reversible faculty rebalancing."""
from collections import Counter, defaultdict

from django.db import transaction
from django.utils import timezone

from academics.models import CourseOffering, SectionWeeklyOffPolicy
from common.models import TimeSlot
from faculty.models import CourseOfferingFaculty, Faculty, FacultyAvailability
from faculty.workload import slot_duration_minutes, workload_limits_by_version, effective_workload_limits
from scheduling.models import ScheduleEntry, WorkloadRebalancePlan
from scheduling.services.audit import record
from scheduling.solver.service import preflight_generation
from scheduling.weekdays import WORKING_DAYS, WEEKDAY_NAMES


def _name(faculty):
    return faculty.name or faculty.initials or faculty.employee_code or str(faculty.pk)


def _availability(faculty_ids, institution, version):
    slots = list(TimeSlot.objects.filter(template__institution=institution, is_break=False)
                 .select_related('template').order_by('template_id', 'order'))
    blocked = {(str(row.faculty_id), row.weekday, str(row.time_slot_id))
               for row in FacultyAvailability.objects.filter(
                   faculty_id__in=faculty_ids, is_available=False)
               .select_related('time_slot')}
    available_days = {}
    for faculty_id in faculty_ids:
        available_days[str(faculty_id)] = [
            day for day in WORKING_DAYS
            if any((str(faculty_id), day, str(slot.pk)) not in blocked for slot in slots)
        ]
    return slots, blocked, available_days


def _section_weekly_off(section, version):
    policy = SectionWeeklyOffPolicy.objects.filter(
        section=section, academic_session=version.timetable.academic_session,
        semester=version.timetable.semester, is_active=True,
    ).first()
    if policy and policy.policy_type == SectionWeeklyOffPolicy.PolicyType.WEEKLY_OFF:
        return policy.weekday
    return None


def _available_block_occurrences(faculty_id, section, offering, version, slots, blocked,
                                 fixed_slots, consecutive_limit):
    off_day = _section_weekly_off(section, version)
    block = 1 if offering.default_class_type in {'LECTURE', 'TUTORIAL'} else max(1, offering.required_block_size)
    windows = 0
    by_template = defaultdict(list)
    for slot in slots:
        by_template[slot.template_id].append(slot)
    fixed = fixed_slots.get(str(faculty_id), set())
    for day in WORKING_DAYS:
        if day == off_day:
            continue
        for ordered in by_template.values():
            for index in range(len(ordered) - block + 1):
                window = ordered[index:index + block]
                if (any(slot.is_break for slot in window)
                        or any(window[i].order + 1 != window[i + 1].order
                               or window[i].end_time != window[i + 1].start_time
                               for i in range(len(window) - 1))):
                    continue
                if sum(slot_duration_minutes(slot) for slot in window) > consecutive_limit:
                    continue
                if all((str(faculty_id), day, str(slot.pk)) not in blocked
                       and (day, str(slot.pk)) not in fixed for slot in window):
                    windows += 1
    return windows


def _scenario_moves(version, offerings, mapping_rows, faculty_by_id, workload, caps,
                    slots, blocked, fixed_slots, consecutive_limits, strategy, period_minutes):
    """Greedy whole-offering reassignments; each move has same-course evidence."""
    loads = dict(workload)
    by_offer = defaultdict(list)
    for row in mapping_rows:
        fid = str(row.faculty_id)
        by_offer[str(row.course_offering_id)].append(row)
    qualified_peers = defaultdict(set)
    for row in CourseOfferingFaculty.objects.filter(
        course_offering__semester=version.timetable.semester,
        course_offering__active=True, faculty__active=True,
    ).select_related('course_offering'):
        qualified_peers[str(row.course_offering.course_id)].add(str(row.faculty_id))
    moves = []
    changes = []
    pending = {key for key, value in loads.items() if value > caps.get(key, 0)}
    max_iterations = max(1, len(mapping_rows))
    for _ in range(max_iterations):
        if not pending:
            break
        candidates = []
        for source_id in sorted(pending, key=lambda key: (-(loads[key] - caps.get(key, 0)), key)):
            overage = loads[source_id] - caps.get(source_id, 0)
            for offering in offerings:
                offer_id = str(offering.pk)
                source_rows = [row for row in by_offer.get(offer_id, ()) if str(row.faculty_id) == source_id]
                if not source_rows or ScheduleEntry.objects.filter(
                    version=version, course_offering=offering, locked=True,
                ).exists():
                    continue
                periods = offering.weekly_periods
                move_minutes = periods * period_minutes
                if move_minutes <= 0:
                    continue
                # Prefer smaller changes for the minimal-period scenario; the
                # other strategies vary staff load balance and move count.
                section = offering.section
                for destination_id in qualified_peers[str(offering.course_id)] - {source_id}:
                    if any(str(row.faculty_id) == destination_id for row in by_offer.get(offer_id, ())):
                        continue
                    destination = faculty_by_id.get(destination_id)
                    if not destination or not destination.active:
                        continue
                    recipient_load = loads.get(destination_id, 0)
                    if recipient_load + move_minutes > caps.get(destination_id, 0):
                        continue
                    needed = (periods + max(1, offering.required_block_size) - 1) // max(1, offering.required_block_size)
                    possible = _available_block_occurrences(
                        destination_id, section, offering, version, slots, blocked,
                        fixed_slots, consecutive_limits.get(destination_id, 180),
                    )
                    if possible < needed:
                        continue
                    sort_key = (move_minutes if strategy == 'MIN_PERIODS' else
                                1 if strategy == 'MIN_MOVES' else loads.get(destination_id, 0),
                                abs(overage - move_minutes), loads.get(destination_id, 0),
                                _name(destination).casefold(), offer_id, source_id)
                    candidates.append((sort_key, source_id, destination_id, offering, source_rows[0], periods, move_minutes, possible))
        if not candidates:
            break
        _, source_id, destination_id, offering, source_row, periods, move_minutes, possible = min(candidates, key=lambda item: item[0])
        loads[source_id] -= move_minutes
        loads[destination_id] = loads.get(destination_id, 0) + move_minutes
        move = {
            'course_offering_id': str(offering.pk), 'section': offering.section.name,
            'course_code': offering.course.code, 'periods': periods,
            'teaching_minutes': move_minutes, 'teaching_hours': round(move_minutes / 60, 2),
            'from_faculty_id': source_id, 'from_faculty': _name(faculty_by_id[source_id]),
            'to_faculty_id': destination_id, 'to_faculty': _name(faculty_by_id[destination_id]),
            'role': source_row.role, 'qualification_evidence': 'Already mapped to an active offering of the same course in this semester.',
            'block_size': offering.required_block_size if offering.default_class_type == 'PRACTICAL' else 1,
            'available_block_occurrences': possible,
        }
        moves.append(move)
        changes.append({'course_offering_id': str(offering.pk), 'from_faculty_id': source_id,
                        'to_faculty_id': destination_id, 'role': source_row.role,
                        'teaching_minutes': move_minutes})
        pending = {key for key, value in loads.items() if value > caps.get(key, 0)}
    return moves, changes, loads


def analyze_workload_rebalance(version, config):
    preflight = preflight_generation(version, config)
    semester_offerings = list(CourseOffering.objects.filter(
        semester=version.timetable.semester, active=True,
        section__semester=version.timetable.semester,
    ).select_related('course', 'section', 'preferred_room'))
    offer_ids = [offer.pk for offer in semester_offerings]
    mappings = list(CourseOfferingFaculty.objects.filter(
        course_offering_id__in=offer_ids, faculty__active=True,
    ).select_related('course_offering__course', 'course_offering__section', 'faculty'))
    faculty_by_id = {str(item.pk): item for item in Faculty.objects.filter(
        department__institution=version.timetable.institution, active=True,
    ).select_related('department')}
    ids = list(faculty_by_id)
    slots, blocked, available_days = _availability(ids, version.timetable.institution, version)
    duration_counts=Counter(slot_duration_minutes(slot) for slot in slots)
    period_minutes=duration_counts.most_common(1)[0][0] if duration_counts else 60
    effective_limits = workload_limits_by_version(ids, version)
    consecutive_limits = {fid: effective_limits[fid][1] for fid in ids}
    fixed_slots = defaultdict(set)
    entries = ScheduleEntry.objects.filter(version=version).select_related(
        'start_slot__template').prefetch_related('faculty_assignments')
    target_section_ids = set(map(str, config.get('section_ids') or []))
    for entry in entries:
        preserved_entry = (config.get('mode', 'FILL_GAPS') == 'FILL_GAPS'
                           or entry.locked
                           or (config.get('mode') == 'REBUILD_UNLOCKED' and target_section_ids
                               and str(entry.section_id) not in target_section_ids))
        if not preserved_entry:
            continue
        ordered = list(entry.start_slot.template.slots.order_by('order'))
        pos = next((i for i, slot in enumerate(ordered) if slot.pk == entry.start_slot_id), -1)
        for slot in ordered[pos:pos + entry.block_length] if pos >= 0 else []:
            for assignment in entry.faculty_assignments.all():
                fixed_slots[str(assignment.faculty_id)].add((entry.weekday, str(slot.pk)))
    workloads = Counter();workload_periods=Counter()
    for row in mappings:
        fid=str(row.faculty_id);periods=row.course_offering.weekly_periods
        workloads[fid] += periods * period_minutes;workload_periods[fid]+=periods
    # Stored weekly limits are shown as historical statistics only. Feasibility
    # capacity comes from actual available, unoccupied teaching slots.
    capacities = {}
    daily_limits = {fid: max(effective_workload_limits(effective_limits, fid, day)[0] for day in WORKING_DAYS) for fid in ids}
    consecutive_limits_by_faculty = {fid: effective_limits[fid][1] for fid in ids}
    fixed_minutes_by_day = defaultdict(int)
    slot_by_id = {str(slot.pk): slot for slot in slots}
    for fid, fixed in fixed_slots.items():
        for day, slot_id in fixed:
            slot = slot_by_id.get(str(slot_id))
            if slot and not slot.is_break:
                fixed_minutes_by_day[(str(fid), day)] += slot_duration_minutes(slot)
    for fid, faculty in faculty_by_id.items():
        capacity = 0
        for day in WORKING_DAYS:
            per_template = []
            for template_id in {slot.template_id for slot in slots}:
                usable = [slot for slot in slots if slot.template_id == template_id and
                          (str(fid), day, str(slot.pk)) not in blocked and
                          (day, str(slot.pk)) not in fixed_slots.get(str(fid), set())]
                free_minutes = sum(slot_duration_minutes(slot) for slot in usable)
                day_limit = effective_workload_limits(effective_limits, fid, day)[0]
                per_template.append(min(free_minutes, max(0, day_limit - fixed_minutes_by_day[(str(fid), day)])))
            capacity += max(per_template, default=0)
        capacities[fid] = capacity
    # Full-semester load is always reported; only solve-target offerings can
    # be moved. Subtract preserved/out-of-scope load to find actionable cap.
    target_section_ids = set(map(str, config.get('section_ids') or []))
    faculty_report = []
    for fid, faculty in faculty_by_id.items():
        load = workloads[fid];period_load=workload_periods[fid]
        cap = capacities[fid]
        faculty_report.append({
            'faculty_id': fid, 'faculty': _name(faculty), 'weekly_periods': period_load,
            'estimated_period_minutes': period_minutes,'weekly_teaching_minutes':load,
            'weekly_teaching_hours':round(load/60,2),
            'max_weekly_periods': faculty.max_weekly_periods,
            'max_daily_minutes':daily_limits[fid],'max_daily_hours':round(daily_limits[fid]/60,2),
            'max_consecutive_minutes':consecutive_limits_by_faculty[fid],
            'max_consecutive_hours':round(consecutive_limits_by_faculty[fid]/60,2),
            'daily_limit_enforced':True,'consecutive_limit_enforced':True,
            'configured_max_weekly_periods': faculty.max_weekly_periods,
            'weekly_policy_overage_periods': max(0, period_load - faculty.max_weekly_periods),
            'weekly_policy_overage': max(0, period_load - faculty.max_weekly_periods),
            'available_days': [WEEKDAY_NAMES[day] for day in available_days.get(fid, ())],
            'effective_weekly_capacity_minutes':cap,'effective_weekly_capacity_hours':round(cap/60,2),
            'effective_weekly_capacity':cap//max(1,period_minutes),
            'overloaded_minutes':max(0,load-cap),'overloaded_hours':round(max(0,load-cap)/60,2),
            'overloaded_periods':(max(0,load-cap)+period_minutes-1)//max(1,period_minutes),
            'underutilized_minutes':max(0,cap-load),'underutilized_hours':round(max(0,cap-load)/60,2),
            'underutilized_capacity':max(0,cap-load)//max(1,period_minutes),
            'status': 'OVERLOADED' if load > cap else 'UNDERUTILIZED' if load < cap else 'AT_CAPACITY',
        })
    faculty_report.sort(key=lambda row: (-row['overloaded_minutes'], row['weekly_periods'], row['faculty'].casefold()))
    target_offerings = [offer for offer in semester_offerings
                        if not target_section_ids or str(offer.section_id) in target_section_ids]
    movable_offering_ids = {str(item.pk) for item in target_offerings}
    movable_demand = Counter()
    for row in mappings:
        if (str(row.course_offering_id) in movable_offering_ids
                and not ScheduleEntry.objects.filter(version=version,
                    course_offering_id=row.course_offering_id, locked=True).exists()):
            movable_demand[str(row.faculty_id)] += row.course_offering.weekly_periods * period_minutes
    scenarios = []
    for strategy, title in (
        ('MIN_PERIODS', 'Minimize periods moved'),
        ('MIN_MOVES', 'Minimize number of offering changes'),
        ('BALANCE', 'Prefer lower-loaded qualified recipients'),
    ):
        actionable_after = dict(workloads)
        scenario_caps = {fid: max(0, capacities[fid] - (workloads[fid] - movable_demand[fid]))
                         for fid in faculty_by_id}
        for fid in faculty_by_id:
            actionable_after[fid] = max(0, workloads[fid] - movable_demand[fid])
        moves, changes, actionable_after = _scenario_moves(
            version, target_offerings, mappings, faculty_by_id, actionable_after,
            scenario_caps, slots, blocked, fixed_slots, consecutive_limits, strategy, period_minutes,
        )
        after_loads = {fid: workloads[fid] - movable_demand[fid]
                       + max(0, actionable_after.get(fid, 0)) for fid in faculty_by_id}
        move_by_offering = {item['course_offering_id']: item for item in changes}
        scenario_rules = []
        existing_rules = {str(rule.get('course_offering_id')): rule
                          for rule in config.get('offering_rules', [])}
        for offer in target_offerings:
            assignments = [
                {'faculty_id': str(row.faculty_id), 'role': row.role}
                for row in mappings if str(row.course_offering_id) == str(offer.pk)
            ]
            move = move_by_offering.get(str(offer.pk))
            if move:
                assignments = [item for item in assignments if item['faculty_id'] != move['from_faculty_id']]
                assignments.append({'faculty_id': move['to_faculty_id'], 'role': move['role']})
            old_rule = existing_rules.get(str(offer.pk), {})
            scenario_rules.append({**old_rule, 'course_offering_id': str(offer.pk), 'faculty': assignments})
        scenario_config = {**config, 'offering_rules': scenario_rules}
        scenario_preflight = preflight_generation(version, scenario_config)
        candidate_audit = {'requirements': 0, 'candidate_placements': 0,
                           'zero_candidate_requirements': [], 'errors': []}
        if moves:
            from scheduling.solver.engine import build_candidates, build_requirements
            affected_sections = sorted({str(offer.section_id) for offer in target_offerings
                                       if str(offer.pk) in move_by_offering})
            scoped_config = {**scenario_config, 'section_ids': affected_sections}
            requirements, requirement_errors = build_requirements(version, scoped_config)
            candidate_audit['requirements'] = len(requirements)
            candidate_audit['errors'].extend(requirement_errors[:30])
            if not requirement_errors and requirements:
                candidate_map, candidate_errors = build_candidates(version, requirements, scoped_config)
                candidate_audit['candidate_placements'] = sum(len(rows) for rows in candidate_map.values())
                candidate_audit['zero_candidate_requirements'] = [key for key, rows in candidate_map.items() if not rows]
                candidate_audit['errors'].extend(candidate_errors[:30])
        workloads_after = []
        for row in faculty_report:
            fid = row['faculty_id']
            after_minutes=after_loads.get(fid, workloads[fid])
            workloads_after.append({**row,'after_teaching_minutes':after_minutes,
                                    'after_teaching_hours':round(after_minutes/60,2),
                                    'after_capacity_minutes':capacities.get(fid,0),
                                    'after_capacity_hours':round(capacities.get(fid,0)/60,2)})
        remain = [row for row in workloads_after if row['after_teaching_minutes'] > row['after_capacity_minutes']]
        changed_faculty_ids = {item['from_faculty_id'] for item in moves} | {item['to_faculty_id'] for item in moves}
        comparison = [
            {'faculty_id': row['faculty_id'], 'faculty': row['faculty'],
             'before_periods': row['weekly_periods'],
             'after_periods': round(after_minutes/max(1,period_minutes),2),
             'before_hours':row['weekly_teaching_hours'],'after_hours':row['after_teaching_hours'],
             'capacity_hours':row['after_capacity_hours'],'capacity':row['after_capacity_hours'], 'status_after':
                 'OVERLOADED' if row['after_teaching_minutes'] > row['after_capacity_minutes'] else
                 'UNDERUTILIZED' if row['after_teaching_minutes'] < row['after_capacity_minutes'] else 'AT_CAPACITY'}
            for row in workloads_after
            if row['faculty_id'] in changed_faculty_ids or row['overloaded_minutes'] > 0
        ]
        scenarios.append({
            'id': strategy, 'title': title, 'changes': moves,
            'periods_moved': sum(item['periods'] for item in moves),
            'teaching_hours_moved':round(sum(item['teaching_minutes'] for item in moves)/60,2),
            'offerings_changed': len(moves),
            'faculty_comparison': comparison,
            'overloaded_faculty_after': len(remain),
            'remaining_overloads': [{'faculty': row['faculty'], 'hours':row['after_teaching_hours'],
                                     'capacity_hours': row['after_capacity_hours'],
                                     'over_by_hours': round((row['after_teaching_minutes'] - row['after_capacity_minutes'])/60,2)}
                                    for row in remain],
            'tradeoffs': {
                'qualification': 'Recipients have existing same-course assignments; confirm academic authorization before approval.',
                'team_teaching': 'Each move changes one faculty assignment for every period of that offering; retained co-faculty remain assigned.',
                'schedule': 'No timetable entry or lock is changed. Re-run preflight and CP-SAT after applying.',
                'practical_blocks': 'Candidate faculty must have sufficient availability windows for configured practical blocks; room/section conflicts still require solver validation.',
            },
            'preflight': {'valid': scenario_preflight['valid'],
                          'errors': scenario_preflight.get('errors', []),
                          'error_count': len(scenario_preflight.get('errors', [])),
                          'candidate_audit': candidate_audit, 'cp_sat_run': False},
        })
    return {
        'version_id': str(version.pk), 'mode': config.get('mode', 'FILL_GAPS'),
        'faculty': faculty_report,
        'summary': {
            'faculty_count': len(faculty_report),
            'overloaded_count': sum(row['status'] == 'OVERLOADED' for row in faculty_report),
            'underutilized_count': sum(row['status'] == 'UNDERUTILIZED' for row in faculty_report),
            'total_overloaded_hours': round(sum(row['overloaded_minutes'] for row in faculty_report)/60,2),
            'total_available_headroom_hours': round(sum(row['underutilized_minutes'] for row in faculty_report)/60,2),
            'total_overloaded_periods':sum(row['overloaded_periods'] for row in faculty_report),
            'total_available_headroom':sum(row['underutilized_capacity'] for row in faculty_report),
            'section_capacity_errors': [item for item in preflight.get('errors', [])
                                        if item.get('code') == 'SECTION_WEEKLY_CAPACITY_EXCEEDED'],
            'qualification_model': 'CourseOfferingFaculty mappings; no separate qualification/certification model exists.',
            'weekly_policy_note': f'Rebalancing recommendations estimate periods at {period_minutes} minutes; existing Faculty.max_weekly_periods remains unchanged. Daily capacity is capped at five clock hours after preserved load, and practical windows must fit the three-hour uninterrupted limit. Actual placement still requires full CP-SAT validation.',
            'baseline_preflight_valid': preflight.get('valid'),
            'baseline_error_count': len(preflight.get('errors', [])),
        },
        'scenarios': scenarios,
        'configuration': config,
        'baseline_mapping_snapshot': [
            {'id': str(row.pk), 'course_offering_id': str(row.course_offering_id),
             'faculty_id': str(row.faculty_id), 'role': row.role, 'priority': row.priority}
            for row in mappings
        ],
    }


def create_rebalance_plan(version, config, actor):
    analysis = analyze_workload_rebalance(version, config)
    return WorkloadRebalancePlan.objects.create(
        timetable=version.timetable, source_version=version, input_config=config,
        analysis={key: value for key, value in analysis.items() if key not in ('scenarios', 'configuration', 'baseline_mapping_snapshot')},
        scenarios=analysis['scenarios'], before_snapshot=analysis['baseline_mapping_snapshot'],
        created_by=actor,
    )


def _scenario(plan, scenario_id):
    return next((item for item in plan.scenarios if item['id'] == scenario_id), None)


@transaction.atomic
def approve_rebalance_plan(plan_id, scenario_id, actor):
    plan = WorkloadRebalancePlan.objects.select_for_update().select_related('source_version').get(pk=plan_id)
    if plan.status != WorkloadRebalancePlan.Status.DRAFT:
        raise ValueError('Only a draft workload plan can be approved.')
    if not _scenario(plan, scenario_id):
        raise ValueError('Choose one of the scenarios in this plan.')
    plan.status = WorkloadRebalancePlan.Status.APPROVED
    plan.selected_scenario_id = scenario_id
    plan.approved_by = actor
    plan.approved_at = timezone.now()
    plan.save(update_fields=['status', 'selected_scenario_id', 'approved_by', 'approved_at'])
    record('WORKLOAD_REBALANCE_APPROVED', actor, timetable=plan.timetable, version=plan.source_version,
           entity_type='WorkloadRebalancePlan', entity_id=plan.pk,
           metadata={'scenario_id': scenario_id, 'changes': len(_scenario(plan, scenario_id)['changes'])})
    return plan


@transaction.atomic
def apply_rebalance_plan(plan_id, actor):
    plan = WorkloadRebalancePlan.objects.select_for_update().select_related('source_version__timetable').get(pk=plan_id)
    if plan.status != WorkloadRebalancePlan.Status.APPROVED:
        raise ValueError('Plan must be explicitly approved before application.')
    scenario = _scenario(plan, plan.selected_scenario_id)
    if not scenario:
        raise ValueError('The approved scenario is missing.')
    changes = scenario['changes']
    offering_ids = [item['course_offering_id'] for item in changes]
    current = list(CourseOfferingFaculty.objects.filter(course_offering_id__in=offering_ids)
                   .values('id', 'course_offering_id', 'faculty_id', 'role', 'priority'))
    current_normalized = sorted((str(row['id']), str(row['course_offering_id']),
                                 str(row['faculty_id']), row['role'], row['priority'])
                                for row in current)
    reviewed_normalized = sorted((row['id'], row['course_offering_id'], row['faculty_id'],
                                  row['role'], row['priority'])
                                 for row in plan.before_snapshot
                                 if row['course_offering_id'] in set(offering_ids))
    if current_normalized != reviewed_normalized:
        raise ValueError('Faculty mappings changed after review. Create a fresh analysis before applying.')
    for change in changes:
        if ScheduleEntry.objects.filter(version=plan.source_version,
                                         course_offering_id=change['course_offering_id'], locked=True).exists():
            raise ValueError('A locked entry now uses an offering selected for reassignment; refresh the plan.')
    for change in changes:
        source = CourseOfferingFaculty.objects.select_for_update().filter(
            course_offering_id=change['course_offering_id'], faculty_id=change['from_faculty_id'],
        ).first()
        if not source:
            raise ValueError('A source faculty mapping changed after review.')
        before = {'id': str(source.pk), 'course_offering_id': str(source.course_offering_id),
                  'faculty_id': str(source.faculty_id), 'role': source.role, 'priority': source.priority}
        if CourseOfferingFaculty.objects.filter(
            course_offering_id=source.course_offering_id, faculty_id=change['to_faculty_id'],
        ).exists():
            raise ValueError('Recipient is already assigned to this offering; refresh the plan before applying.')
        dest = CourseOfferingFaculty.objects.create(
            course_offering_id=source.course_offering_id, faculty_id=change['to_faculty_id'],
            role=source.role, priority=source.priority,
        )
        source.delete()
    rules = []
    changed = {item['course_offering_id']: item for item in changes}
    for rule in plan.input_config.get('offering_rules', []):
        rule = dict(rule)
        change = changed.get(str(rule.get('course_offering_id')))
        if change:
            assignments = [dict(item) for item in rule.get('faculty', [])
                           if str(item.get('faculty_id')) != change['from_faculty_id']]
            assignments.append({'faculty_id': change['to_faculty_id'], 'role': change['role']})
            rule['faculty'] = assignments
        rules.append(rule)
    config = {**plan.input_config, 'offering_rules': rules}
    result = preflight_generation(plan.source_version, config)
    # Snapshot every mapping on touched offerings, including unchanged members of
    # team-taught offerings. Rollback uses this complete state as its guard.
    current_after = list(CourseOfferingFaculty.objects.filter(course_offering_id__in=offering_ids)
                         .order_by('course_offering_id', 'priority', 'pk')
                         .values('id', 'course_offering_id', 'faculty_id', 'role', 'priority'))
    current_after = [{'id': str(row['id']), 'course_offering_id': str(row['course_offering_id']),
                      'faculty_id': str(row['faculty_id']), 'role': row['role'],
                      'priority': row['priority']} for row in current_after]
    plan.status = WorkloadRebalancePlan.Status.APPLIED
    plan.applied_by = actor
    plan.applied_at = timezone.now()
    plan.after_snapshot = current_after
    plan.preflight_result = result
    plan.save(update_fields=['status', 'applied_by', 'applied_at', 'after_snapshot', 'preflight_result'])
    record('WORKLOAD_REBALANCE_APPLIED', actor, timetable=plan.timetable, version=plan.source_version,
           entity_type='WorkloadRebalancePlan', entity_id=plan.pk,
           old_data={'mappings': plan.before_snapshot}, new_data={'mappings': current_after},
           metadata={'scenario_id': plan.selected_scenario_id, 'preflight_valid': result['valid'],
                     'preflight_errors': len(result.get('errors', [])), 'cp_sat_run': False})
    return plan


@transaction.atomic
def rollback_rebalance_plan(plan_id, actor):
    plan = WorkloadRebalancePlan.objects.select_for_update().select_related('source_version').get(pk=plan_id)
    if plan.status != WorkloadRebalancePlan.Status.APPLIED:
        raise ValueError('Only an applied workload plan can be rolled back.')
    changes = _scenario(plan, plan.selected_scenario_id)['changes']
    touched_offer_ids = {item['course_offering_id'] for item in changes}
    expected_after = sorted((row['id'], row['course_offering_id'], row['faculty_id'],
                             row['role'], row['priority']) for row in plan.after_snapshot
                            if row['course_offering_id'] in touched_offer_ids)
    current_after = sorted((str(row['id']), str(row['course_offering_id']), str(row['faculty_id']),
                            row['role'], row['priority'])
                           for row in CourseOfferingFaculty.objects.filter(
                               course_offering_id__in={item['course_offering_id'] for item in changes}
                           ).values('id', 'course_offering_id', 'faculty_id', 'role', 'priority'))
    if current_after != expected_after:
        raise ValueError('Faculty mappings changed after application; rollback was not applied to avoid overwriting newer edits.')
    CourseOfferingFaculty.objects.filter(course_offering_id__in=touched_offer_ids).delete()
    original_rows = [row for row in plan.before_snapshot
                     if row['course_offering_id'] in touched_offer_ids]
    CourseOfferingFaculty.objects.bulk_create([
        CourseOfferingFaculty(pk=row['id'], course_offering_id=row['course_offering_id'],
                              faculty_id=row['faculty_id'], role=row['role'], priority=row['priority'])
        for row in original_rows
    ])
    plan.status = WorkloadRebalancePlan.Status.ROLLED_BACK
    plan.rolled_back_by = actor
    plan.rolled_back_at = timezone.now()
    plan.save(update_fields=['status', 'rolled_back_by', 'rolled_back_at'])
    record('WORKLOAD_REBALANCE_ROLLED_BACK', actor, timetable=plan.timetable, version=plan.source_version,
           entity_type='WorkloadRebalancePlan', entity_id=plan.pk,
           metadata={'scenario_id': plan.selected_scenario_id, 'restored_mapping_count': len(original_rows)})
    return plan
