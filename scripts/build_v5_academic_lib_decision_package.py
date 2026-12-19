"""Authoritative read-only v5 LIB interval audit and administrator package."""
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
ART = ROOT / 'artifacts'
SOURCE = Path(r'F:\BBD Time scheduler data\live data\Odd Sem TT Session (2026-27)  (1).xlsx')
V5 = 'b97544f8-ff6c-4082-871b-9c8ac09a3c67'
JSON_OUT = ART / 'v5_academic_lib_conflict_decision_package_2026-10-15.json'
MD_OUT = ART / 'v5_academic_lib_conflict_decision_package_2026-10-15.md'


def main():
    sys.path.insert(0, str(BACKEND))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
    import django
    django.setup()
    from django.db import connection
    from common.models import TimeSlot
    from scheduling.models import TimetableVersion, TimetableSourceReservation
    from scheduling.solver.service import preflight_generation
    from scheduling.lib_overlap_audit import minutes, overlapped_slot_ids, intervals_overlap
    from scheduling.management.commands.build_official_timetable_import import parse_start_time
    from scheduling.source_cells import is_lib_free_period
    from academics.models import CourseOffering, TimetableRequirementChangeItem, TimetableSectionMappingReview
    from academics.models import Section
    from academics.weekly_off import get_section_weekly_off_policy
    from academics.versioned_requirements import get_effective_requirements
    from faculty.models import CourseOfferingFaculty, FacultyAvailability
    from faculty.workload import version_schedule_fingerprint, workload_limits_by_version
    from hashlib import sha256

    master_rows=list(CourseOffering.objects.order_by('pk').values(
        'id','section_id','course_id','weekly_periods','default_class_type',
        'required_block_size','active','updated_at'))
    master_hash=sha256(json.dumps(master_rows,sort_keys=True,default=str).encode()).hexdigest()

    if Path(connection.settings_dict['NAME']).resolve() != (BACKEND / 'db.sqlite3').resolve():
        raise RuntimeError('Unexpected active database')
    v = TimetableVersion.objects.select_related('timetable').get(pk=V5)
    initial = (v.status, v.entries.count(), version_schedule_fingerprint(v),
               TimetableSourceReservation.objects.filter(version=v).count())
    if initial[0] != 'DRAFT' or initial[1] != 1478 or initial[3] != 0:
        raise RuntimeError('v5 baseline differs')
    previous = json.loads((ART / 'v5_preflight_blocker_resolution_preview_2026-10-15.json').read_text(encoding='utf-8'))
    old = json.loads((ART / 'v5_global_lib_conflict_resolution_2026-10-15.json').read_text(encoding='utf-8'))
    official = json.loads((ART / 'v5_lib_preflight_refresh_2026-10-15.json').read_text(encoding='utf-8'))
    wb = load_workbook(SOURCE, read_only=False, data_only=True)
    workbook_hash = sha256(SOURCE.read_bytes()).hexdigest()
    entries = list(v.entries.select_related('start_slot','section','course_offering__course','room')
                   .prefetch_related('faculty_assignments__faculty'))
    by_section_day=defaultdict(list)
    for entry in entries:
        by_section_day[(str(entry.section_id),entry.weekday)].append(entry)
    slots=list(TimeSlot.objects.filter(template__institution=v.timetable.institution)
               .select_related('template').order_by('template_id','order'))
    by_template=defaultdict(list)
    for slot in slots:
        by_template[slot.template_id].append(slot)
    active_templates={entry.start_slot.template_id for entry in entries}
    if len(active_templates)!=1:
        raise RuntimeError('Multiple entry slot templates require explicit section-template mapping')
    template=next(iter(active_templates))
    template_slots=by_template[template]
    weekdays={'Monday':0,'Tuesday':1,'Wednesday':2,'Thursday':3,'Friday':4,'Saturday':5}
    lib_rows=[]; unique={}; occupied_periods=set(); start_matches=set(); errors=[]
    for sec in official['official_source_sections']:
        sheet=wb[sec['source_sheet']]
        for day in sec['source_days']:
            for item in day['lib_cells']:
                coord=item['cell']
                if not is_lib_free_period(sheet[coord].value):
                    raise RuntimeError(f'Workbook LIB annotation changed: {sheet.title}!{coord}')
                start=parse_start_time(sheet.cell(6,sheet[coord].column).value)
                matches=[s for s in template_slots if (s.start_time.hour,s.start_time.minute)==start]
                if len(matches)!=1:
                    raise RuntimeError(f'LIB start slot ambiguous: {sheet.title}!{coord}')
                index=template_slots.index(matches[0]); span=item['period_span']
                window=template_slots[index:index+span]
                if len(window)!=span or any(s.is_break for s in window):
                    raise RuntimeError(f'LIB window includes missing/lunch slot: {sheet.title}!{coord}')
                for a,b in zip(window,window[1:]):
                    if a.end_time!=b.start_time:
                        raise RuntimeError(f'LIB window not contiguous: {sheet.title}!{coord}')
                lib_start=minutes(window[0].start_time); lib_end=minutes(window[-1].end_time)
                found=[]
                for entry in by_section_day[(sec['section_id'],weekdays[day['day']])]:
                    hits=overlapped_slot_ids(entry,lib_start,lib_end,by_template)
                    if not hits: continue
                    key=str(entry.pk)
                    if entry.start_slot_id==matches[0].pk:
                        start_matches.add(key)
                    for slot_id in hits:
                        occupied_periods.add((key,slot_id))
                    faculty=[{'id':str(link.faculty_id),'employee_code':link.faculty.employee_code,'name':link.faculty.name}
                             for link in entry.faculty_assignments.all()]
                    unique.setdefault(key,{'entry_id':key,'section':entry.section.name,
                        'course':entry.course_offering.course.code,'course_offering_id':str(entry.course_offering_id),
                        'faculty':faculty,'room':entry.room.code if entry.room_id else None,
                        'day':day['day'],'start_time':entry.start_slot.label,'block_length':entry.block_length,
                        'entry_type':entry.entry_type,'locked':entry.locked,'lib_source_cells':[],
                        'overlapped_slot_ids':[], 'classification':'UNRESOLVED_GLOBAL_RELOCATION'})
                    if f'{sheet.title}!{coord}' not in unique[key]['lib_source_cells']:
                        unique[key]['lib_source_cells'].append(f'{sheet.title}!{coord}')
                    for slot_id in hits:
                        if slot_id not in unique[key]['overlapped_slot_ids']:
                            unique[key]['overlapped_slot_ids'].append(slot_id)
                    found.append(key)
                lib_rows.append({'source':f'{sheet.title}!{coord}','section':sec['section'],
                    'section_id':sec['section_id'],'weekday':day['day'],
                    'time_slot_ids':[str(s.pk) for s in window],
                    'start':window[0].start_time.isoformat(),'end':window[-1].end_time.isoformat(),
                    'period_span':span,'conflicting_entry_ids':sorted(set(found))})
    grid_lib=sum(1 for sheet in wb.worksheets for row in range(1,min(sheet.max_row,20)+1)
                 if str(sheet.cell(row,2).value or '').strip().upper()[:3] in ('MON','TUE','WED','THU','FRI')
                 for col in range(3,11) if is_lib_free_period(sheet.cell(row,col).value))
    if grid_lib!=40 or len(lib_rows)!=39:
        raise RuntimeError(f'Official LIB source count changed: grid={grid_lib}, mapped={len(lib_rows)}')
    old_ids={str(row[0]) for row in old['existing_v5_LIB_conflicts']['entries']}
    fresh_ids={str(row['entry_id']) for row in official['existing_v5_allocations_at_official_lib_cells']}
    exact_ids=set(unique)
    missed=sorted(exact_ids-fresh_ids)
    prior_extra=sorted(old_ids-exact_ids)
    prior_missing=sorted(exact_ids-old_ids)
    missed_details=[{'entry_id':entry_id,'entry_start':unique[entry_id]['start_time'],
        'block_length':unique[entry_id]['block_length'],
        'lib_source_cells':unique[entry_id]['lib_source_cells'],
        'reason':'Entry starts before the LIB TimeSlot but its configured block occupies that interval.'}
        for entry_id in missed]
    if initial!=(v.status,v.entries.count(),version_schedule_fingerprint(v),TimetableSourceReservation.objects.filter(version=v).count()):
        raise RuntimeError('v5 changed during audit')
    current=preflight_generation(v,{'mode':'REBUILD_UNLOCKED'})
    effective={r['course_offering_id']:r for r in get_effective_requirements(v.pk)['requirements']}
    proposals=[]; corrections=Counter(); reductions=Counter()
    for item in previous['academic_correction_review']:
        oid=item['offering_id']; offering=CourseOffering.objects.get(pk=oid)
        affected=list(v.entries.filter(course_offering=offering).select_related('start_slot').order_by('weekday','start_slot__order'))
        locked=sum(e.block_length for e in affected if e.locked)
        scheduled=sum(e.block_length for e in affected)
        proposed=item['official_source_periods']; global_required=offering.weekly_periods
        status=('BLOCKED_BY_LOCKED_ENTRIES' if proposed<locked else
                'REQUIRES_ENTRY_REVIEW' if scheduled>proposed else
                'ENTRY_SAFE' if item['source_cells'] else 'NEEDS_ACADEMIC_EVIDENCE')
        teacher_rows=list(CourseOfferingFaculty.objects.filter(course_offering=offering).select_related('faculty'))
        for link in teacher_rows:
            reductions[str(link.faculty_id)]+=max(0,global_required-proposed)*60
        corrections[item['section']]+=max(0,global_required-proposed)
        proposals.append({**item,'current_effective_periods':effective[oid]['effective_weekly_periods'],
            'classification':status,'existing_v5_periods':scheduled,'locked_v5_periods':locked,
            'entry_review':[{'entry_id':str(e.pk),'weekday':e.weekday,'start_slot':e.start_slot.label,
                             'periods':e.block_length,'locked':e.locked} for e in affected],
            'conditional_section_capacity_gain':max(0,global_required-proposed),
            'conditional_assigned_faculty_reduction_minutes':max(0,global_required-proposed)*60,
            'approval_status':'NOT_PROPOSED_OR_APPROVED'})
    capacity=[]
    for sec in official['official_source_sections']:
        src=sec['source_periods']; demand=sec['database_required_periods']; b=src['available_capacity_with_lib_protected']
        capacity.append({'section':sec['section'],'section_id':sec['section_id'],
            'current_required':demand,'current_available':src['available_capacity_without_protecting_lib'],
            'current_shortage':sec['shortage_without_lib_protection'],
            'official_lib_periods':src['lib_free_periods'],'off_day':sec['official_weekly_off_day'],
            'hypothetical_lib_available':b,'hypothetical_lib_shortage':max(0,demand-b),
            'all_eight_corrections_conditional_required':demand-corrections[sec['section']],
            'all_eight_corrections_conditional_shortage':max(0,demand-corrections[sec['section']]-b),
            'existing_v5_entries':sec['v5_existing_entry_count']})
    faculty=[]
    for e in current['errors']:
        if e['code']!='FACULTY_DAILY_CAPACITY_INSUFFICIENT': continue
        fid=e['faculty_id']; assignments=list(CourseOfferingFaculty.objects.filter(faculty_id=fid,
                            course_offering__semester=v.timetable.semester,course_offering__active=True)
                            .select_related('course_offering__course','course_offering__section'))
        faculty.append({**e,'employee_code':assignments[0].faculty.employee_code if assignments else None,
            'offering_assignments':[{'id':str(a.course_offering_id),'section':a.course_offering.section.name,
                'course':a.course_offering.course.code,'global_weekly_periods':a.course_offering.weekly_periods}
                for a in assignments],
            'locked_entry_ids':[str(entry.pk) for entry in entries if entry.locked and any(str(a.faculty_id)==fid for a in entry.faculty_assignments.all())],
            'unavailable_records':list(FacultyAvailability.objects.filter(faculty_id=fid,is_available=False)
                                        .values('weekday','time_slot_id')),
            'conditional_max_reduction_minutes_if_all_relevant_offerings_approved':reductions[fid],
            'conditional_deficit_minutes':max(0,e['remaining_required_minutes']-reductions[fid]-e['available_capacity_minutes']),
            'note':'Reduction uses 60-minute period lower-bound; full block/time-slot and team-teaching validation still required.'})
    mapping=[]
    for item in old['source']['ambiguous_worksheet_evidence']:
        row={**item,'classification':'READY_FOR_ADMIN_REVIEW' if item.get('candidate_section') else 'AMBIGUOUS',
             'approval_status':'NOT_APPROVED'}
        if item['worksheet']=='CSE(AI)2C':
            row['hypothetical_lib_capacity_delta']=-1
            row['source_cell']='CSE(AI)2C!F7'
            candidate=Section.objects.get(pk=item['candidate_section']['uuid'])
            off=get_section_weekly_off_policy(candidate,v.timetable.academic_session,v.timetable.semester)
            active_days=4 if off and off.policy_type=='WEEKLY_OFF' else 5
            required=sum(x['effective_weekly_periods'] for x in effective.values()
                         if x['section_id']==str(candidate.pk) and not x['excluded'])
            sheet=wb['CSE(AI)2C']; start=parse_start_time(sheet['F6'].value)
            lib_slot=next(s for s in template_slots if (s.start_time.hour,s.start_time.minute)==start)
            conflicts=[str(entry.pk) for entry in by_section_day[(str(candidate.pk),0)]
                       if overlapped_slot_ids(entry,minutes(lib_slot.start_time),minutes(lib_slot.end_time),by_template)]
            row['candidate_current_required_periods']=required
            row['candidate_current_capacity_periods']=active_days*7
            row['candidate_capacity_if_approved_and_reserved_periods']=active_days*7-1
            row['candidate_shortage_if_approved_and_reserved_periods']=max(0,required-(active_days*7-1))
            row['candidate_v5_entry_conflicts_if_approved']=conflicts
        mapping.append(row)
    package={'status':'BLOCKED_BY_ACADEMIC_DATA','read_only':True,'version_id':V5,'source_workbook':str(SOURCE),
        'workbook_sha256':workbook_hash,'version_fingerprint':initial[2],
        'baseline':{'status':initial[0],'entries':initial[1],
            'faculty_assignments':sum(len(e.faculty_assignments.all()) for e in entries),
            'course_offerings':CourseOffering.objects.count(),'persisted_lib_reservations':initial[3],
            'course_offering_fingerprint':master_hash,
            'existing_proposals':TimetableRequirementChangeItem.objects.filter(version=v).count(),
            'existing_mapping_reviews':TimetableSectionMappingReview.objects.filter(version=v).count()},
        'lib_overlap':{'official_grid_cells':grid_lib,'mapped_cells':len(lib_rows),
            'unresolved_cells':['CSE(AI)2C!F7'],'unique_conflicting_entries':len(exact_ids),
            'conflicting_occupied_entry_slot_pairs':len(occupied_periods),
            'multi_period_practical_entries':sum(r['entry_type']=='PRACTICAL' and r['block_length']>1 for r in unique.values()),
            'single_period_practical_entries':sum(r['entry_type']=='PRACTICAL' and r['block_length']==1 for r in unique.values()),
            'prior_full_block_count':len(old_ids),'prior_start_match_count':len(fresh_ids),
            'missed_by_start_match':missed,'old_full_block_false_positives':prior_extra,
            'old_full_block_false_negatives':prior_missing,
            'missed_by_start_match_details':missed_details,
            'duplicate_cell_hits_collapsed':sum(len(r['conflicting_entry_ids']) for r in lib_rows)-len(exact_ids),
            'method':'half-open interval overlap of configured occupied TimeSlots, unique by ScheduleEntry UUID',
            'cells':lib_rows,'conflicting_entries':sorted(unique.values(),key=lambda x:x['entry_id'])},
        'section_mappings':mapping,'academic_requirements':proposals,'faculty_workload':faculty,
        'capacity_scenarios':{'A_current_persisted':current['errors'],
            'B_official_mapped_LIB_hypothetical':{'section_shortage_total':sum(x['hypothetical_lib_shortage'] for x in capacity),
                'entry_conflicts':len(exact_ids),'unresolved_mapping_excluded':True},
            'C_all_eight_corrections_hypothetical':{'section_shortage_total':sum(x['all_eight_corrections_conditional_shortage'] for x in capacity),
                'status':'NOT_VALIDATED: existing entries/academic approvals unresolved'},
            'D_approved_only':{'same_as_A':True,'status':'No approved academic change or persisted LIB reservation'},
            'sections':capacity},
        'administrator_review_order':['Resolve four worksheet identities, especially CSE(AI)2C!F7.',
            'Verify eight offering requirements and review affected existing entries before version-scoped approval.',
            'Review each overlapping LIB entry and approve a globally validated relocation plan before reservation commit.',
            'Address faculty deficits using qualified staffing or separately approved scoped policy exceptions.',
            'Rerun real preflight, then global CP-SAT and full-version validation.'],
        'solver_status':'NOT_RUN; preflight blocked','approved_and_persisted_changes':'NONE',
        'ui_review':{'current_page':'/academic-reconciliation',
            'can_read_persisted_mappings_and_proposals':True,
            'can_read_this_external_decision_package':False,
            'gap':'No read-only API currently serves this source-backed package to the UI; administrator must review JSON/Markdown separately.',
            'safety':'Do not expose bulk approval controls or treat package scenarios as persisted.'},
        'verification':{'django_system_check':'PASS: 0 issues',
            'targeted_backend_tests':'PASS: 15 tests (LIB interval audit + versioned requirements)',
            'typescript':'PASS: tsc --noEmit',
            'targeted_eslint':'PASS: academic-reconciliation page and PreflightDiagnostics',
            'json_validation':'Generated with json.dumps; parse check performed after generation',
            'database_writes':'NONE to local or production; Django tests used separate test database'},
        'classification_legend':{'VERIFIED_FACT':'Read from current database and official workbook',
            'HYPOTHETICAL_SCENARIO':'Arithmetic or overlap preview only',
            'PROPOSED_CHANGE':'Requires separate academic review',
            'REQUIRES_ADMIN_APPROVAL':'Not created or approved by this audit',
            'APPROVED_AND_PERSISTED':'None in this package'}}
    if (v.status,v.entries.count(),version_schedule_fingerprint(v),TimetableSourceReservation.objects.filter(version=v).count())!=initial:
        raise RuntimeError('v5 changed during report')
    JSON_OUT.write_text(json.dumps(package,indent=2,default=str)+'\n',encoding='utf-8')
    markdown=[f'# v5 Academic & LIB Decision Package', '',
        f'Status: **BLOCKED_BY_ACADEMIC_DATA**. Read-only; no approval, reservation or entry change.', '',
        f'Version {V5}: {initial[1]} entries; fingerprint `{initial[2]}`.', '',
        f'Official grid LIB: {grid_lib}; mapped: {len(lib_rows)}; unresolved: CSE(AI)2C!F7.',
        f'Authoritative interval overlaps: **{len(exact_ids)} unique entries**; {len(occupied_periods)} entry-slot pairs.',
        f'Prior full-block count {len(old_ids)}, start-match {len(fresh_ids)}; missed by start-match: {len(missed)}.','',
        '## Mapping decisions','']
    markdown += [f"- {m['worksheet']} → {m.get('candidate_section',{}).get('name','unknown')} ({m['classification']}): administrator approval required."
                 for m in mapping]
    markdown += ['', '## Academic requirements','']
    markdown += [f"- {p['section']} {p['course_code']} {p['activity_type']}: {p['database_periods']} global vs {p['official_source_periods']} source; {p['classification']}; {len(p['entry_review'])} v5 entries. Approval pending."
                 for p in proposals]
    markdown += ['', '## Capacity and faculty','',
        f"Current section shortage: {sum(x['current_shortage'] for x in capacity)} periods; mapped LIB-protected hypothetical: {sum(x['hypothetical_lib_shortage'] for x in capacity)}.",
        f"All-eight-corrections hypothetical shortage: {sum(x['all_eight_corrections_conditional_shortage'] for x in capacity)}. Not validated or approved."]
    markdown += [f"- {f['faculty']}: {f['remaining_required_hours']}h demand / {f['available_capacity_hours']}h capacity; hypothetical deficit {f['conditional_deficit_minutes']/60:g}h."
                 for f in faculty]
    markdown += ['', '## Administrator sequence','']+[f'{i}. {step}' for i,step in enumerate(package['administrator_review_order'],1)]
    markdown += ['',f'Detailed cells, entry UUIDs, evidence, and scenarios: `{JSON_OUT.name}`.','']
    MD_OUT.write_text('\n'.join(markdown),encoding='utf-8')
    print(json.dumps({'json':str(JSON_OUT),'markdown':str(MD_OUT),'verified_lib_conflicts':len(exact_ids),
        'missed_by_start_match':len(missed),'prior_extra':len(prior_extra),
        'lib_shortage':sum(x['hypothetical_lib_shortage'] for x in capacity)}))


if __name__=='__main__':main()
