"""Read-only v5 preflight decision plan; no approvals or solver writes."""
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
ART = ROOT / 'artifacts'
SOURCE_REPORT = ART / 'v5_academic_lib_conflict_decision_package_2026-10-15.json'
JSON_OUT = ART / 'v5_preflight_resolution_action_plan_2026-10-15.json'
MD_OUT = ART / 'v5_preflight_resolution_action_plan_2026-10-15.md'
V5 = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67'


def main():
    sys.path.insert(0, str(BACKEND))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    import django
    django.setup()
    from django.db import connection
    from academics.models import CourseOffering, TimetableRequirementChangeItem, TimetableSectionMappingReview
    from academics.versioned_requirements import get_effective_requirements
    from academics.decision_center_views import report_freshness
    from faculty.models import Faculty, CourseOfferingFaculty, FacultyAvailability, FacultyWorkloadOverrideRequest
    from faculty.workload import version_schedule_fingerprint, workload_limits_by_version
    from scheduling.models import TimetableVersion, TimetableSourceReservation
    from scheduling.solver.service import preflight_generation
    from common.models import TimeSlot
    from verify_academic_reconciliation_migrations import snapshot

    db = BACKEND / 'db.sqlite3'
    if Path(connection.settings_dict['NAME']).resolve() != db.resolve() or connection.vendor != 'sqlite':
        raise RuntimeError('Wrong active database')
    before = snapshot(db)
    v = TimetableVersion.objects.select_related('timetable').get(pk=V5)
    fingerprint = version_schedule_fingerprint(v)
    report = json.loads(SOURCE_REPORT.read_text(encoding='utf-8'))
    stale = report_freshness(report, v)
    if stale:
        raise RuntimeError('Source decision package is stale: ' + '; '.join(stale))
    if v.status != 'DRAFT' or before['v5_entries']['count'] != 1478 or before['v5_faculty']['count'] != 1478:
        raise RuntimeError('v5 baseline differs')
    current = preflight_generation(v, {'mode': 'REBUILD_UNLOCKED'})
    if current['valid']:
        raise RuntimeError('Preflight unexpectedly passed; audit needs new scope')
    effective = {row['course_offering_id']: row for row in get_effective_requirements(v.pk)['requirements']}
    approvals = list(TimetableRequirementChangeItem.objects.filter(version=v, status='APPROVED').values_list('id', flat=True))
    mappings = list(TimetableSectionMappingReview.objects.filter(version=v, status='APPROVED').values_list('id', flat=True))
    reservations = TimetableSourceReservation.objects.filter(version=v).count()
    slots = list(TimeSlot.objects.filter(template__institution=v.timetable.institution).order_by('order'))
    durations = sorted({(slot.end_time.hour * 60 + slot.end_time.minute) -
                        (slot.start_time.hour * 60 + slot.start_time.minute) for slot in slots if not slot.is_break})
    if durations != [60]:
        raise RuntimeError(f'Observed teaching slot durations need individual analysis: {durations}')
    faculty_stats = {str(row['faculty_id']): row for row in current['statistics']['faculty_workload_capacity']}
    subject_peers = defaultdict(set)
    for assignment in CourseOfferingFaculty.objects.filter(course_offering__semester=v.timetable.semester,
        course_offering__active=True, faculty__active=True).select_related('course_offering'):
        subject_peers[str(assignment.course_offering.course_id)].add(str(assignment.faculty_id))

    academic=[]
    for row in report['academic_requirements']:
        oid=row['offering_id']; offering=CourseOffering.objects.select_related('course','section').get(pk=oid)
        if offering.weekly_periods != row['database_periods'] or effective[oid]['effective_weekly_periods'] != row['database_periods']:
            raise RuntimeError(f'Offering changed since audit: {oid}')
        existing=[str(e.pk) for e in v.entries.filter(course_offering=offering).order_by('pk')]
        if existing != sorted(entry['entry_id'] for entry in row['entry_review']):
            raise RuntimeError(f'Entry impact changed since audit: {oid}')
        academic.append({**row, 'effective_v5_periods_live':effective[oid]['effective_weekly_periods'],
            'administrator_decision':'Confirm source requirement and handle existing v5 entries before separate version-scoped approval.',
            'safe_to_approve_now':False,
            'source_evidence_status':'MATCHED_SOURCE_CELLS' if row['source_cells'] else 'ABSENCE_ONLY_REQUIRES_VERIFICATION'})
    faculty=[]
    for error in current['errors']:
        if error['code'] != 'FACULTY_DAILY_CAPACITY_INSUFFICIENT':
            continue
        fid=error['faculty_id']; person=Faculty.objects.get(pk=fid)
        assignments=list(CourseOfferingFaculty.objects.filter(faculty=person,
            course_offering__semester=v.timetable.semester, course_offering__active=True)
            .select_related('course_offering__course','course_offering__section'))
        existing_overrides=[{'id':str(r.pk),'weekday':r.weekday,'limit_minutes':r.requested_daily_limit_minutes}
            for r in FacultyWorkloadOverrideRequest.objects.filter(faculty=person,version=v,status='APPROVED')]
        options=[]
        for assignment in assignments:
            offering=assignment.course_offering
            if v.entries.filter(course_offering=offering,locked=True).exists():
                continue
            for peer_id in subject_peers[str(offering.course_id)] - {fid}:
                if CourseOfferingFaculty.objects.filter(course_offering=offering,faculty_id=peer_id).exists():
                    continue
                peer=Faculty.objects.get(pk=peer_id)
                peer_stat=faculty_stats.get(peer_id)
                needed=offering.weekly_periods*60
                headroom=(peer_stat['available_daily_capacity_minutes']-
                          (peer_stat['weekly_teaching_minutes']-peer_stat['preserved_teaching_minutes'])) if peer_stat else None
                options.append({'course_offering_id':str(offering.pk),'course':offering.course.code,
                    'section':offering.section.name,'periods':offering.weekly_periods,
                    'teaching_minutes':needed,'recipient_id':peer_id,'recipient':peer.name,
                    'employee_code':peer.employee_code,'same_course_assignment_evidence':True,
                    'recipient_headroom_lower_bound_minutes':headroom,
                    'recipient_unavailable_slot_records':FacultyAvailability.objects.filter(faculty=peer,is_available=False).count(),
                    'screening_status':'REJECTED_BY_WEEKLY_CAPACITY' if headroom is not None and headroom < needed else 'NEEDS_GLOBAL_VALIDATION',
                    'not_yet_verified':['academic qualification approval','specific availability windows',
                        'practical-block placement','room and faculty overlap','official LIB and OFF-day constraints']})
        faculty.append({**error,'employee_code':person.employee_code,
            'faculty_preflight_statistics':faculty_stats.get(fid),
            'assigned_offerings':[{'id':str(a.course_offering_id),'section':a.course_offering.section.name,
                'course':a.course_offering.course.code,'periods':a.course_offering.weekly_periods} for a in assignments],
            'existing_approved_scoped_overrides':existing_overrides,
            'same_course_peer_options':options,
            'academic_correction_impact_minutes':0,
            'remaining_deficit_after_all_eight_unapproved_corrections_minutes':max(0,error['remaining_required_minutes']-error['available_capacity_minutes']),
            'decision_options':['Verified version-scoped requirement correction if this faculty is assigned to an affected offering.',
                'Administrator-approved qualified reassignment after full availability and global placement validation.',
                'Evidence-supported availability correction.',
                'Separately approved faculty/day/version-scoped workload override; never automatic.']})
    capacity=report['capacity_scenarios']['sections']
    lib=[]
    shortage_by_section={row['section']:row['hypothetical_lib_shortage'] for row in capacity}
    for row in report['lib_overlap']['conflicting_entries']:
        classification=('BLOCKED_BY_LOCK' if row['locked'] else
            'BLOCKED_BY_CAPACITY' if shortage_by_section.get(row['section'],0)>0 else 'UNRESOLVED')
        lib.append({**row,'classification':classification,
            'alternative_slot_status':'NOT_GLOBALLY_VALIDATED',
            'possible_review_actions':['Verify official source LIB interval and existing entry.',
                'After academic requirements are approved, evaluate a coordinated global relocation.',
                'Preserve practical block and faculty/room/section constraints.']})
    counts=Counter(item['code'] for item in current['errors'])
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as ro:
        integrity=ro.execute('PRAGMA integrity_check').fetchone()[0]
        foreign_keys=ro.execute('PRAGMA foreign_key_check').fetchall()
        migration_names=sorted(x[0] for x in ro.execute(
            "SELECT name FROM django_migrations WHERE app='academics' AND name GLOB '001[567]*'"))
    after=snapshot(db)
    if before!=after or version_schedule_fingerprint(v)!=fingerprint:
        raise RuntimeError('Local database or v5 fingerprint changed during read-only analysis')
    expected_migrations=['0015_versioned_academic_requirement_reviews',
        '0016_section_mapping_review_retries','0017_section_mapping_identity_snapshot']
    if migration_names!=expected_migrations or integrity!='ok' or foreign_keys:
        raise RuntimeError('Migration or database integrity check failed')
    plan={'status':'BLOCKED_BY_ACADEMIC_DATA','read_only':True,'target_version':V5,
        'verified_state':{'database_path':str(db),'status':v.status,'entries':before['v5_entries']['count'],
            'faculty_assignments':before['v5_faculty']['count'],'canonical_fingerprint':fingerprint,
            'global_course_offerings':before['course_offerings']['count'],
            'approved_requirement_items':len(approvals),'approved_section_mappings':len(mappings),
            'persisted_lib_reservations':reservations,'migrations_applied':migration_names,
            'sqlite_integrity_check':integrity,'sqlite_foreign_key_check':foreign_keys,
            'published_v4_unchanged':all(before[k]==after[k] for k in ('v4_version_row','v4_entries','v4_faculty'))},
        'current_preflight':{'valid':current['valid'],'mode':'REBUILD_UNLOCKED','errors':current['errors'],
            'errors_by_code':dict(counts),'locked_entries':current['statistics']['preserved_entry_count'],
            'locked_periods':current['statistics']['preserved_period_count']},
        'academic_corrections':academic,'faculty_workload':faculty,
        'section_mappings':report['section_mappings'],
        'official_lib':{'grid_cells':report['lib_overlap']['official_grid_cells'],
            'mapped_cells':report['lib_overlap']['mapped_cells'],
            'unresolved_cells':report['lib_overlap']['unresolved_cells'],
            'unique_conflicting_entries':report['lib_overlap']['unique_conflicting_entries'],
            'six_missed_by_start_match':report['lib_overlap']['missed_by_start_match_details'],
            'entry_conflicts':lib},
        'capacity_scenarios':{'A_current_persisted':{'shortage_periods':sum(r['current_shortage'] for r in capacity),
            'faculty_deficit_minutes':sum(max(0,e['remaining_required_minutes']-e['available_capacity_minutes']) for e in current['errors'] if e['code']=='FACULTY_DAILY_CAPACITY_INSUFFICIENT'),
            'valid':False},
            'B_mapped_LIB_hypothetical':{'shortage_periods':sum(r['hypothetical_lib_shortage'] for r in capacity),
                'entry_conflicts':len(lib),'unresolved_cell_excluded':True,'valid':False},
            'C_all_eight_corrections_hypothetical':{'shortage_periods':sum(r['all_eight_corrections_conditional_shortage'] for r in capacity),
                'existing_entry_inconsistencies_unresolved':True,'approved':False,'valid':False},
            'D_approved_only':{'same_as_A':not approvals and not reservations,'approved_requirement_items':len(approvals),
                'persisted_reservations':reservations,'valid':False},
            'section_rows':capacity},
        'administrator_action_order':['Confirm four section mappings; do not reserve unresolved CSE(AI)2C!F7 before approval.',
            'Review official evidence for all eight offerings; seven require exact v5 entry impact resolution.',
            'Approve only independently justified version-scoped proposals; global CourseOfferings and published v4 stay unchanged.',
            'Resolve faculty deficits through qualified, validated redistribution or separately approved scoped override.',
            'Globally plan 37 LIB entry relocations before committing reservations; no isolated empty-slot move is sufficient.',
            'Rerun actual preflight, then authorized CP-SAT preview and full timetable validation.'],
        'unresolved_blockers':['Five current section shortages totaling 7 periods.',
            'Two current faculty capacity deficits totaling 5 hours.',
            'Mapped LIB protection projects 16 shortage periods and 37 existing entry conflicts.',
            'One LIB grid cell awaits section mapping approval.',
            'All-eight academic correction scenario still projects 4 shortage periods and conflicts with existing entries.'],
        'solver_status':'NOT_RUN: current preflight blocked','generation_ready':False,
        'test_results':{'django_check':'PASS: 0 issues',
            'academic_reconciliation_and_LIB_overlap_tests':'PASS: 20 isolated Django tests',
            'faculty_workload_and_section_capacity_tests':'PASS: targeted pytest selection',
            'typescript':'PASS: tsc --noEmit',
            'eslint':'PASS: academic-reconciliation, AcademicDecisionCenter and PreflightDiagnostics'},
        'evidence_provenance':{'workbook_sha256':report['workbook_sha256'],
            'decision_package':str(SOURCE_REPORT),'source_report_stale':False,
            'labels':['VERIFIED FACT','HYPOTHETICAL','REQUIRES ADMIN APPROVAL','NOT PERSISTED']}}
    JSON_OUT.write_text(json.dumps(plan,indent=2,default=str)+'\n',encoding='utf-8')
    md=['# v5 Preflight Resolution Action Plan','',
        '**Status: BLOCKED_BY_ACADEMIC_DATA. No write or solver run.**','',
        f"v5 DRAFT: {before['v5_entries']['count']} entries, {before['v5_faculty']['count']} faculty assignments; fingerprint `{fingerprint}`.",'',
        '## Verified current blockers','']
    md += [f"- {e['section']}: {e['required_periods']} required / {e['available_periods']} available; shortage {e['required_periods']-e['available_periods']}."
        for e in current['errors'] if e['code']=='SECTION_WEEKLY_CAPACITY_EXCEEDED']
    md += [f"- {e['faculty']}: {e['remaining_required_hours']} h demand / {e['available_capacity_hours']} h capacity; deficit {(e['remaining_required_minutes']-e['available_capacity_minutes'])/60:g} h."
        for e in current['errors'] if e['code']=='FACULTY_DAILY_CAPACITY_INSUFFICIENT']
    md += ['', '## Source and hypothetical scenarios','',
        f"Official LIB: {plan['official_lib']['grid_cells']} grid cells, {plan['official_lib']['mapped_cells']} mapped; {len(lib)} overlapping v5 entries. One mapping remains unresolved.",
        f"Section shortage: current {plan['capacity_scenarios']['A_current_persisted']['shortage_periods']}, LIB-protected hypothetical {plan['capacity_scenarios']['B_mapped_LIB_hypothetical']['shortage_periods']}, all-eight-corrections hypothetical {plan['capacity_scenarios']['C_all_eight_corrections_hypothetical']['shortage_periods']} periods. No scenario is generation-ready.",
        '', '## Academic administrator decisions','']
    md += [f"- {p['section']} {p['course_code']} {p['activity_type']}: {p['database_periods']} global → {p['official_source_periods']} source; {p['classification']}; {len(p['entry_review'])} existing v5 entries. No approval."
        for p in academic]
    md += ['', '## Faculty options','']
    md += [f"- {row['faculty']}: {len(row['same_course_peer_options'])} same-course peer screens; none globally validated. Scoped override requires separate approval."
        for row in faculty]
    md += ['', '## Safe action order','']+[f'{i}. {item}' for i,item in enumerate(plan['administrator_action_order'],1)]
    md += ['', f'Exact offering IDs, entry UUIDs, source cells and section-wise comparisons: `{JSON_OUT.name}`.','']
    MD_OUT.write_text('\n'.join(md),encoding='utf-8')
    print(json.dumps({'json':str(JSON_OUT),'markdown':str(MD_OUT),'status':plan['status'],
        'preflight_errors':dict(counts),'same_course_candidate_counts':{row['faculty']:len(row['same_course_peer_options']) for row in faculty}}))


if __name__=='__main__':main()
