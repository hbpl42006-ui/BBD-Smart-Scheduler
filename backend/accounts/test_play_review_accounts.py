"""create_play_review_accounts: two demo accounts, passwords only in the out file. Runs on the test database only."""
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from accounts.models import Role, User
from faculty.models import Faculty
from institutions.models import Department, Institution
from accounts.test_mobile_app_access import people, world  # noqa: F401
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401


@pytest.fixture
def department(db):
    institution = Institution.objects.create(name='Test University', code='TU')
    return Department.objects.create(institution=institution, name='Test Department', code='TD')


def run(*args):
    out = StringIO()
    call_command('create_play_review_accounts', *args, stdout=out)
    return out.getvalue()


def read_accounts(path):
    rows = [line.split() for line in Path(path).read_text(encoding='utf-8').splitlines() if line and not line.startswith('#')]
    return {kind: (email, password) for kind, email, password in rows}


def test_dry_run_creates_nothing(department, tmp_path):
    out_file = tmp_path / 'demo_accounts.txt'
    output = run('--department', 'td', '--out', str(out_file))
    assert 'Dry run' in output
    assert not out_file.exists()
    assert not User.objects.filter(email__startswith='play-review-').exists()


def test_creates_faculty_and_coordinator(department, tmp_path):
    out_file = tmp_path / 'demo_accounts.txt'
    output = run('--department', 'TD', '--out', str(out_file), '--yes')
    accounts = read_accounts(out_file)
    faculty_email, faculty_password = accounts['faculty']
    coordinator_email, coordinator_password = accounts['coordinator']

    assert faculty_password not in output and coordinator_password not in output
    assert faculty_email.endswith('@example.com') and coordinator_email.endswith('@example.com')

    faculty_user = User.objects.get(email=faculty_email)
    assert faculty_user.role == Role.FACULTY and not faculty_user.must_change_password
    record = Faculty.objects.get(user=faculty_user)
    assert record.department == department and record.active is False

    coordinator = User.objects.get(email=coordinator_email)
    assert coordinator.role == Role.TIMETABLE_COORDINATOR
    assert not Faculty.objects.filter(user=coordinator).exists()
    assert list(coordinator.managed_departments.all()) == [department]

    for email, password, own, browse in ((faculty_email, faculty_password, True, False),
                                         (coordinator_email, coordinator_password, False, True)):
        response = APIClient().post('/api/auth/login/', {'email': email, 'password': password, 'client': 'mobile'}, format='json')
        assert response.status_code == 200
        access = response.json()['user']['app_access']
        assert access['has_own_timetable'] is own and access['can_browse'] is browse


def test_second_run_makes_new_accounts_and_appends(department, tmp_path):
    out_file = tmp_path / 'demo_accounts.txt'
    run('--department', 'TD', '--out', str(out_file), '--yes')
    run('--department', 'TD', '--out', str(out_file), '--yes')
    assert User.objects.filter(email__startswith='play-review-').count() == 4
    assert Path(out_file).read_text(encoding='utf-8').count('# Play review demo accounts') == 2


def test_refuses_password_file_inside_repository(department):
    inside = Path(settings.BASE_DIR) / 'demo_accounts.txt'
    with pytest.raises(CommandError, match='outside the repository'):
        run('--department', 'TD', '--out', str(inside), '--yes')
    assert not inside.exists()
    assert not User.objects.filter(email__startswith='play-review-').exists()


def test_unknown_department(department, tmp_path):
    with pytest.raises(CommandError, match='not found'):
        run('--department', 'NOPE', '--out', str(tmp_path / 'x.txt'), '--yes')


@pytest.mark.django_db
def test_inactive_faculty_record_keeps_own_page_but_leaves_lists(world, people):
    """The Play review faculty record is inactive: its owner still sees their page, staff lists and admin views do not."""
    teacher = world['cse_teacher']
    teacher.active = False
    teacher.save()
    own = APIClient()
    own.force_authenticate(people['faculty'])
    assert own.get('/api/faculty-timetable-page/me/').status_code == 200

    dean = APIClient()
    dean.force_authenticate(people['dean'])
    assert str(teacher.pk) not in {row['id'] for row in dean.get('/api/browse/options/').json()['faculty']}
    admin = APIClient()
    admin.force_authenticate(people['super_admin'])
    assert admin.get(f'/api/faculty-timetable-page/{teacher.pk}/').status_code == 404
