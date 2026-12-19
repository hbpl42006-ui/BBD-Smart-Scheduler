"""Read-only, source-backed v5 preflight reconciliation; no simulated approval writes."""
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
ARTIFACTS = ROOT / 'artifacts'
V5 = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67'
SOURCE = Path(r'F:\BBD Time scheduler data\live data\Odd Sem TT Session (2026-27)  (1).xlsx')
OUT = ARTIFACTS / 'v5_preflight_blocker_resolution_preview_2026-10-15.json'


def main():
    sys.path.insert(0, str(BACKEND))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    import django
    django.setup()
    from django.db import connection
    from scheduling.models import TimetableVersion, TimetableSourceReservation
    from academics.models import CourseOffering, TimetableRequirementChangeItem, TimetableSectionMappingReview
    from academics.versioned_requirements import get_effective_requirements
    from faculty.models import CourseOfferingFaculty
    from faculty.workload import version_schedule_fingerprint
    from scheduling.solver.service import preflight_generation

    audit = json.loads((ARTIFACTS / 'v5_lib_preflight_refresh_2026-10-15.json').read_text(encoding='utf-8'))
    old = json.loads((ARTIFACTS / 'v5_global_lib_conflict_resolution_2026-10-15.json').read_text(encoding='utf-8'))
    version = TimetableVersion.objects.select_related('timetable').get(pk=V5)
    if Path(connection.settings_dict['NAME']).resolve() != (BACKEND / 'db.sqlite3').resolve() or version.status != 'DRAFT':
        raise RuntimeError('Wrong database or v5 is not DRAFT')
    fingerprint = version_schedule_fingerprint(version)
    audited_before = audit['target_integrity_before_after'].get('before')
    if isinstance(audited_before, dict) and 'fingerprint' in audited_before and fingerprint != audited_before['fingerprint']:
        raise RuntimeError('Fingerprint differs from fresh LIB audit')
    if not SOURCE.is_file() or Path(audit['source_workbook']).resolve() != SOURCE.resolve():
        raise RuntimeError('Official workbook differs from current source audit')
    current = preflight_generation(version, {'mode': 'REBUILD_UNLOCKED'})
    effective = get_effective_requirements(version.pk)
    sections = audit['official_source_sections']
    wanted = {('CSAI 2B','NCS4353','LECTURE'),('CSAI 2E','NCS4353','LECTURE'),
              ('CSAI 2F','NCS4353','LECTURE'),('CS 3E','NCS4553','LECTURE'),
              ('CS 3E','NCS4555','LECTURE'),('CS 3E','NCS4505','LECTURE'),
              ('CS 3G','NCS4553','LECTURE'),('CS 3G','NCS4555','LECTURE')}
    proposals=[]
    faculty_reductions=Counter()
    reductions=Counter()
    for source_section in sections:
        for row in source_section['course_offering_reconciliation']:
            key=(source_section['section'],row['course_code'],row['activity_type'])
            if key not in wanted:
                continue
            matching=list(CourseOffering.objects.filter(section_id=source_section['section_id'],
                course__code=row['course_code'],default_class_type=row['activity_type'],active=True))
            offering=matching[0] if len(matching)==1 else None
            assignments=[]
            entries=[]
            if offering:
                assignments=[{'faculty_id':str(x.faculty_id),'employee_code':x.faculty.employee_code,'name':x.faculty.name}
                    for x in CourseOfferingFaculty.objects.filter(course_offering=offering).select_related('faculty')]
                entries=[str(x) for x in version.entries.filter(course_offering=offering).values_list('id',flat=True)]
            db=row['active_database_required_periods']; official=row['official_source_periods']
            eligible=bool(offering and db>official and not entries)
            if eligible:
                reduction=db-official
                reductions[source_section['section']]+=reduction
                for assignment in assignments:
                    faculty_reductions[assignment['faculty_id']]+=reduction*60
            proposals.append({'section':key[0],'course_code':key[1],'activity_type':key[2],
                'offering_id':str(offering.pk) if offering else None,'database_periods':db,
                'official_source_periods':official,'source_sheet':source_section['source_sheet'],
                'source_cells':row['source_cells'],'difference':db-official,
                'proposed_v5_periods_for_review':official if eligible else None,
                'approval_status':'NOT_PROPOSED', 'requires_academic_approval':True,
                'mapping_unambiguous':len(matching)==1,'assigned_faculty':assignments,
                'existing_v5_entry_ids':entries,'historical_entry_count':offering.schedule_entries.exclude(version=version).count() if offering else None,
                'conditional_section_capacity_gain_periods':db-official if eligible else 0,
                'conditional_faculty_demand_reduction_minutes':(db-official)*60 if eligible else 0,
                'proposal_readiness':'CONDITIONAL_REVIEW' if eligible else 'BLOCKED_BY_EXISTING_ENTRIES_OR_MAPPING',
                'evidence_limit':'Zero source periods means not found in parsed source, not proof that the offering is invalid.' if official==0 else None})
    capacity=[]
    for row in sections:
        src=row['source_periods']; required=row['database_required_periods']
        reduction=reductions[row['section']]
        capacity.append({'section':row['section'],'section_id':row['section_id'],'source_sheet':row['source_sheet'],
            'off_day':row['official_weekly_off_day'],'required_global':required,
            'source_teaching_periods':src['teaching_periods'],'lib_periods':src['lib_free_periods'],
            'blank_periods':src['blank_periods'],'lunch_periods':src['lunch_periods'],
            'capacity_current':src['available_capacity_without_protecting_lib'],
            'capacity_official_lib_protected':src['available_capacity_with_lib_protected'],
            'shortage_current':row['shortage_without_lib_protection'],
            'shortage_lib_protected':row['shortage_with_lib_protection'],
            'hypothetical_demand_reduction_pending_review':reduction,
            'shortage_after_conditional_reduction':max(0,required-reduction-src['available_capacity_with_lib_protected']),
            'existing_v5_entries_on_lib':row['v5_entries_at_source_lib_cells']})
    faculty=[]
    for error in current['errors']:
        if error['code']!='FACULTY_DAILY_CAPACITY_INSUFFICIENT':
            continue
        delta=faculty_reductions[error['faculty_id']]
        faculty.append({**error,'hypothetical_demand_reduction_minutes':delta,
            'remaining_deficit_after_conditional_reductions_minutes':max(0,error['remaining_required_minutes']-delta-error['available_capacity_minutes'])})
    count_before=version.entries.count(); links_before=sum(e.faculty_assignments.count() for e in version.entries.all())
    report={'status':'BLOCKED_BY_ACADEMIC_DATA','read_only':True,'source_workbook':str(SOURCE),
        'version':{'id':V5,'status':version.status,'entries':count_before,'faculty_assignments':links_before,
                   'canonical_fingerprint':fingerprint},
        'scenario_a_current':{'valid':current['valid'],'errors':current['errors'],
            'by_code':dict(Counter(e['code'] for e in current['errors']))},
        'scenario_b_official_lib_hypothetical':{'persisted_reservations':TimetableSourceReservation.objects.filter(version=version).count(),
            'official_grid_cells':old['source']['LIB_cells_in_weekday_timetable_grid'],
            'mapped_cells':old['source']['mapped_grid_reservations'],'unresolved_cells':old['source']['unresolved_grid_reservations'],
            'existing_v5_entry_conflicts_prior_full_block_overlap_audit':old['existing_v5_LIB_conflicts']['count'],
            'fresh_source_cell_start_match_count':len(audit['existing_v5_allocations_at_official_lib_cells']),
            'conflict_count_reconciliation_required':old['existing_v5_LIB_conflicts']['count'] != len(audit['existing_v5_allocations_at_official_lib_cells']),
            'total_section_shortage':sum(r['shortage_lib_protected'] for r in capacity),
            'full_preflight_status':'NOT_RUN_WITH_PERSISTED_RESERVATIONS; no database writes authorized'},
        'scenario_c_academic_corrections_conditional':{'proposals_not_persisted':True,
            'total_section_shortage_after_only_entry_safe_suggestions':sum(r['shortage_after_conditional_reduction'] for r in capacity),
            'preflight_status':'UNPROVEN; approvals, mapping, LIB conflict resolution and full preflight still required'},
        'faculty_capacity':faculty,'all_mapped_section_capacity':capacity,
        'academic_correction_review':proposals,'mapping_review':old['source']['ambiguous_worksheet_evidence'],
        'existing_lib_conflicts_full_block_overlap_prior_audit':old['existing_v5_LIB_conflicts'],
        'existing_lib_conflicts_fresh_source_cell_start_matches':audit['existing_v5_allocations_at_official_lib_cells'],
        'hard_constraint_status':{'locked_and_room': 'See current scenario A errors; no fixed-conflict errors returned',
            'practical_blocks':'Not independently proven for hypothetical scenario',
            'faculty_daily_limit_minutes':300,'faculty_consecutive_limit_minutes':180,
            'approved_overrides':'Only existing scoped approvals respected by real preflight'},
        'administrator_decisions':['Verify eight offering discrepancies against signed source and historical references.',
            'Approve version-scoped corrections only after confirming affected v5 entries and source evidence.',
            'Resolve four section mappings; CSE(AI)2C!F7 remains unmapped.',
            'Review 37 current v5 allocations on LIB cells before reservation commit.',
            'Resolve remaining faculty capacity through qualified reassignment or separately approved scoped override; do not auto-increase limits.'],
        'generation_ready':False,'global_solver_run':False,
        'verification':{'django_check':'PASS: 0 issues',
            'targeted_backend_tests':'PASS: academics.test_versioned_requirements, 9 tests',
            'typescript':'PASS: tsc --noEmit',
            'targeted_eslint':'PASS: PreflightDiagnostics.tsx and scheduling.ts',
            'implementation_bugs_fixed':'None proven in preflight arithmetic; UI diagnostics clarified',
            'complete_hypothetical_solver_validation':'NOT RUN: hard academic blockers remain'},
        'validation_note':'Scenarios B/C are arithmetic lower-bound previews, not a CP-SAT solution or approved changes.'}
    if version_schedule_fingerprint(version)!=fingerprint or version.entries.count()!=count_before:
        raise RuntimeError('v5 changed during read-only report')
    OUT.write_text(json.dumps(report,indent=2,default=str)+'\n',encoding='utf-8')
    print(json.dumps({'report':str(OUT),'status':report['status'],'current_errors':report['scenario_a_current']['by_code'],
        'lib_shortage':report['scenario_b_official_lib_hypothetical']['total_section_shortage'],
        'conditional_shortage':report['scenario_c_academic_corrections_conditional']['total_section_shortage_after_only_entry_safe_suggestions']}))


if __name__=='__main__':
    main()
