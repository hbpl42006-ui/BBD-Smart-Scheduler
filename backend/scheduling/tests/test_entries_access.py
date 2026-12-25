"""Faculty see only their own timetable.

GET /api/versions/<id>/entries/ returns every class of a version, so Faculty users get 403.
GET /api/versions/<id>/faculty-timetable/ gives Faculty users only their own record (the My Faculty Timetable page).
GET /api/versions/<id>/room-allocation/ (every room's classes) is staff only: Faculty get 403. Local test accounts only."""
import pytest
from rest_framework.test import APIClient

from accounts.models import Role
from scheduling.models import ScheduleEntry
from accounts.test_mobile_app_access import make_user, people, world  # noqa: F401
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def entries_url(world):
    return f"/api/versions/{world['version'].pk}/entries/"


@pytest.mark.django_db
def test_faculty_cannot_list_all_entries(world, people):
    response = client_for(people['faculty']).get(entries_url(world))
    assert response.status_code == 403
    assert 'entries' not in response.json()


@pytest.mark.django_db
def test_faculty_cannot_list_entries_of_any_version(world, people):
    draft = world['version'].timetable.versions.create(version_no=99, created_by=people['super_admin'])
    assert client_for(people['faculty']).get(f'/api/versions/{draft.pk}/entries/').status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize('role_key', ['super_admin', 'coordinator', 'academic_admin', 'dean', 'hod'])
def test_staff_can_still_list_entries(world, people, role_key):
    response = client_for(people[role_key]).get(entries_url(world))
    assert response.status_code == 200
    assert len(response.json()) == ScheduleEntry.objects.filter(version=world['version']).count() >= 3


@pytest.mark.django_db
def test_superuser_with_faculty_role_is_not_blocked(world):
    admin = make_user('super-faculty@app.test', Role.FACULTY, is_superuser=True, is_staff=True)
    assert client_for(admin).get(entries_url(world)).status_code == 200


@pytest.mark.django_db
def test_unauthenticated_entries_is_401(world):
    assert APIClient().get(entries_url(world)).status_code == 401


def faculty_url(world, faculty=None):
    query = f'?faculty={faculty.pk}' if faculty else ''
    return f"/api/versions/{world['version'].pk}/faculty-timetable/{query}"


def entry_ids(response):
    return sorted(row['id'] for row in response.json()['entries'])


@pytest.mark.django_db
def test_faculty_gets_own_timetable(world, people):
    client = client_for(people['faculty'])
    expected = sorted(str(pk) for pk in ScheduleEntry.objects.filter(
        version=world['version'], faculty_assignments__faculty=world['cse_teacher']).distinct().values_list('pk', flat=True))
    own = client.get(faculty_url(world, world['cse_teacher']))
    assert own.status_code == 200 and entry_ids(own) == expected and expected
    # Without an id the page still gets their own week, never everyone's.
    assert entry_ids(client.get(faculty_url(world))) == expected


@pytest.mark.django_db
def test_faculty_cannot_open_another_faculty_timetable(world, people):
    response = client_for(people['faculty']).get(faculty_url(world, world['ee_teacher']))
    assert response.status_code == 403
    assert 'entries' not in response.json()


@pytest.mark.django_db
def test_faculty_without_record_gets_404(world):
    unlinked = make_user('unlinked-faculty@app.test', Role.FACULTY)
    assert client_for(unlinked).get(faculty_url(world, world['ee_teacher'])).status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize('role_key', ['super_admin', 'coordinator', 'dean'])
def test_staff_can_open_any_faculty_timetable(world, people, role_key):
    response = client_for(people[role_key]).get(faculty_url(world, world['ee_teacher']))
    assert response.status_code == 200 and len(response.json()['entries']) == 2


@pytest.mark.django_db
def test_room_allocation_is_closed_for_faculty(world, people):
    assert client_for(people['faculty']).get(f"/api/versions/{world['version'].pk}/room-allocation/").status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize('role_key', ['super_admin', 'coordinator', 'academic_admin', 'dean', 'hod', 'viewer'])
def test_room_allocation_unchanged_for_staff(world, people, role_key):
    assert client_for(people[role_key]).get(f"/api/versions/{world['version'].pk}/room-allocation/").status_code == 200
