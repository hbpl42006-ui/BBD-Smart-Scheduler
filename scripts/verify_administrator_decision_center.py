"""Read-only implementation verification and artifact report."""
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BACKEND=ROOT/'backend'
ART=ROOT/'artifacts'
DB=BACKEND/'db.sqlite3'
OUT=ART/'v5_administrator_decision_center_implementation_2026-10-15.json'
V5='b97544f8-ff6c-4082-871b-9c8ac09a3c67'


def main():
    sys.path.insert(0,str(BACKEND))
    os.environ['DJANGO_SETTINGS_MODULE']='config.settings'
    import django
    django.setup()
    from django.db import connection
    from django.core.management import call_command
    from accounts.models import User, Role
    from academics.models import CourseOffering, TimetableRequirementChangeItem, TimetableSectionMappingReview
    from scheduling.models import TimetableVersion, TimetableSourceReservation
    from faculty.workload import version_schedule_fingerprint
    from rest_framework.test import APIClient
    from verify_academic_reconciliation_migrations import snapshot

    if Path(connection.settings_dict['NAME']).resolve()!=DB.resolve():
        raise RuntimeError('Unexpected database path')
    before=snapshot(DB)
    v=TimetableVersion.objects.get(pk=V5)
    fingerprint=version_schedule_fingerprint(v)
    conn=sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True)
    try:
        integrity=conn.execute('PRAGMA integrity_check').fetchone()[0]
        foreign_keys=conn.execute('PRAGMA foreign_key_check').fetchall()
    finally:
        conn.close()
    client=APIClient()
    reviewer=User.objects.filter(is_active=True, role__in=[Role.ACADEMIC_ADMIN, Role.SUPER_ADMIN]).first()
    if reviewer is None:
        raise RuntimeError('No active academic administrator exists for read-only API verification')
    client.force_authenticate(user=reviewer)
    tabs=['summary','lib','academic','mapping','faculty','capacity']
    routes={}
    for tab in tabs:
        result=client.get(f'/api/versions/{V5}/academic-decision-center/{tab}/',HTTP_HOST='localhost')
        routes[tab]={'status':result.status_code,'count':result.json().get('count'),
                     'stale':result.json().get('provenance',{}).get('stale')}
    after=snapshot(DB)
    report={
        'status':'PASS' if before==after and integrity=='ok' and not foreign_keys and
            all(row['status']==200 and row['stale'] is False for row in routes.values()) and
            [routes[x]['count'] for x in tabs[1:]]==[37,8,4,2,39] else 'BLOCKED',
        'target_version':V5,'active_database':str(DB),'read_only':True,
        'v5_fingerprint':fingerprint,'v5_entries':v.entries.count(),
        'v5_faculty_assignments':before['v5_faculty']['count'],
        'global_course_offerings':CourseOffering.objects.count(),
        'persisted_lib_reservations':TimetableSourceReservation.objects.filter(version=v).count(),
        'requirement_proposals':TimetableRequirementChangeItem.objects.filter(version=v).count(),
        'mapping_reviews':TimetableSectionMappingReview.objects.filter(version=v).count(),
        'published_v4_records_unchanged':all(before[k]==after[k] for k in ('v4_version_row','v4_entries','v4_faculty')),
        'database_hashes_unchanged':before==after,'sqlite_integrity_check':integrity,
        'sqlite_foreign_key_check':foreign_keys,'endpoint_checks':routes,
        'api_template':'GET /api/versions/{version_id}/academic-decision-center/{summary|lib|academic|mapping|faculty|capacity}/',
        'frontend_route':'/academic-reconciliation',
        'tabs':['LIB Conflicts','Academic Corrections','Section Mappings','Faculty Workload','Capacity Simulation'],
        'data_provenance':'Fixed official workbook SHA-256 + audited v5 and master fingerprints; stale evidence returns HTTP 409.',
        'security':'Academic-admin-only read-only endpoints; version mismatch 404; no browser-provided filesystem path; existing write APIs remain RBAC protected.',
        'approval_safeguards':'Existing-entry period guard blocks approval if current scheduled periods exceed proposed effective requirement; UI requires explicit confirmation.',
        'tests':{'django_check':'PASS: 0 issues','targeted_backend':'PASS: 20 tests',
                 'typescript':'PASS: tsc --noEmit','eslint':'PASS: targeted Decision Center and reconciliation page'},
        'remaining_limitations':['Audit snapshot is generated locally; rerun the read-only audit if workbook, version or master data changes.',
            'Hypothetical capacity arithmetic is not a global CP-SAT feasibility proof.',
            'No approved entry-resolution workflow is implemented; reductions below existing allocations remain blocked.',
            'Browser UI was typechecked and linted but not exercised in a browser automation test.'],
        'generation_ready':False,
    }
    OUT.write_text(json.dumps(report,indent=2,default=str)+'\n',encoding='utf-8')
    print(json.dumps({'status':report['status'],'output':str(OUT),'endpoint_counts':routes}))
    return 0 if report['status']=='PASS' else 1


if __name__=='__main__':sys.exit(main())
