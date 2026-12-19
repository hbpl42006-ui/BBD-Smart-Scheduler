import json

import pytest
from django.core.management import call_command, CommandError

from accounts.models import Role, User
from academics.models import AcademicSession, Section, Semester
from institutions.models import Department, Institution, Program
from scheduling.management.commands import plan_v5_conflict_resolution as planner
from scheduling.models import Timetable, TimetableVersion


pytestmark = pytest.mark.django_db


@pytest.fixture
def planner_version():
    institution = Institution.objects.create(name='Planner University', code='PVU')
    department = Department.objects.create(institution=institution, name='Computing', code='PC')
    program = Program.objects.create(department=department, name='BTech', code='PBT', duration_years=4)
    session = AcademicSession.objects.create(institution=institution, name='2026-27',
                                             start_date='2026-07-01', end_date='2027-06-30')
    semester = Semester.objects.create(session=session, name='Odd', number=1, type='ODD',
                                       start_date='2026-07-01', end_date='2026-12-31')
    Section.objects.create(program=program, semester=semester, year=1, name='A')
    user = User.objects.create_user('planner-admin@test.local', 'pass', role=Role.SUPER_ADMIN)
    timetable = Timetable.objects.create(institution=institution, academic_session=session,
                                         semester=semester, department=department, title='Planner',
                                         created_by=user)
    return TimetableVersion.objects.create(timetable=timetable, version_no=1,
                                           status='DRAFT', created_by=user)


def test_v5_conflict_planner_is_read_only_and_checks_version_identity(planner_version, tmp_path, monkeypatch):
    version = planner_version
    version.version_no = 5
    version.status = 'DRAFT'
    version.save(update_fields=['version_no', 'status'])
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(version.pk))
    audit_path = tmp_path / 'audit.json'
    report_path = tmp_path / 'plan.json'
    audit_path.write_text(json.dumps({'versions': [{
        'version_id': str(version.pk), 'entry_count': 0,
        'policy_after': {'faculty_day_findings': []},
    }]}), encoding='utf-8')

    def blocked_preflight(_version, config):
        if config['mode'] == 'REBUILD_UNLOCKED':
            return {'valid': False, 'errors': [{'code': 'SECTION_WEEKLY_CAPACITY_EXCEEDED'}]}
        return {'valid': True, 'errors': []}

    monkeypatch.setattr(planner, 'preflight_generation', blocked_preflight)

    entry_count_before = version.entries.count()
    call_command('plan_v5_conflict_resolution', audit=str(audit_path), output=str(report_path),
                 max_entry_searches=0, stdout=None)

    report = json.loads(report_path.read_text(encoding='utf-8'))
    version.refresh_from_db()
    assert report['target']['unchanged'] is True
    assert report['global_feasibility']['status'] == 'BLOCKED_BY_ACADEMIC_DATA'
    assert report['global_feasibility']['cp_sat_run'] is False
    assert report['target']['entry_count_after'] == entry_count_before == 0
    assert version.entries.count() == 0


def test_v5_planner_does_not_call_cp_sat_when_rebuild_preflight_fails(planner_version, tmp_path, monkeypatch):
    version = planner_version
    version.version_no = 5
    version.save(update_fields=['version_no'])
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(version.pk))
    monkeypatch.setattr(planner, 'preflight_generation', lambda _v, _config: {
        'valid': False, 'errors': [{'code': 'SECTION_WEEKLY_CAPACITY_EXCEEDED'}],
    })
    monkeypatch.setattr('scheduling.services.v5_global_preview.solve_v5_global_preview',
                        lambda *_args, **_kwargs: pytest.fail('CP-SAT must be gated by successful preflight'))
    audit_path = tmp_path / 'audit.json'
    audit_path.write_text(json.dumps({'versions': [{
        'version_id': str(version.pk), 'entry_count': 0,
        'policy_after': {'faculty_day_findings': []},
    }]}), encoding='utf-8')

    call_command('plan_v5_conflict_resolution', audit=str(audit_path),
                 output=str(tmp_path / 'plan.json'), max_entry_searches=0, stdout=None)
    report = json.loads((tmp_path / 'plan.json').read_text(encoding='utf-8'))
    assert report['global_feasibility']['solver_status'] == 'BLOCKED_BY_ACADEMIC_DATA'
    assert report['global_feasibility']['cp_sat_run'] is False


def test_v5_conflict_planner_refuses_non_v5_target(planner_version, tmp_path, monkeypatch):
    monkeypatch.setattr(planner, 'TARGET_V5_ID', str(planner_version.pk))
    audit_path = tmp_path / 'audit.json'
    audit_path.write_text(json.dumps({'versions': []}), encoding='utf-8')
    with pytest.raises(CommandError, match='not a v5 DRAFT'):
        call_command('plan_v5_conflict_resolution', audit=str(audit_path),
                     output=str(tmp_path / 'plan.json'), max_entry_searches=0)
