"""GET /api/faculty/options/: every active faculty in one list (the /faculty/ list pages by 10)."""
import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from faculty.models import Faculty
from institutions.models import Department, Institution

URL = '/api/faculty/options/'


@pytest.fixture
def people(db):
    institution = Institution.objects.create(name='Test University', code='TU')
    cse = Department.objects.create(institution=institution, name='Computer Science & Engineering', code='CSE')
    ece = Department.objects.create(institution=institution, name='Electronics', code='ECE')
    for i in range(128):
        Faculty.objects.create(name=f'Faculty {i:03d}', employee_code=f'EMP{i:03d}', department=cse, email=f'f{i}@bbdu.test')
    Faculty.objects.create(name='Dr. Harsh Dev', employee_code='9838549850', department=cse, email='harsh@bbdu.test')  # a mobile number in the code column
    Faculty.objects.create(name='Ms. Other Dept', employee_code='ECE-1', department=ece)
    Faculty.objects.create(name='Mr. Left Already', employee_code='OLD-1', department=cse, active=False)
    admin = User.objects.create_user('admin@bbdu.test', 'x-Test-12345', role=Role.SUPER_ADMIN)
    return {'cse': cse, 'ece': ece, 'admin': admin}


def client(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user)
    return c


@pytest.mark.django_db
def test_all_active_faculty_in_one_unpaginated_sorted_list(people):
    c = client(people['admin'])
    old = c.get('/api/faculty/').json()
    assert old['count'] == 130 and len(old['results']) == 10 and old['next']  # the old list: only 10 per page
    rows = c.get(URL).json()
    assert isinstance(rows, list) and len(rows) == 130       # every active one, nobody inactive
    assert 'Mr. Left Already' not in {r['name'] for r in rows}
    assert [r['name'] for r in rows] == sorted((r['name'] for r in rows), key=str.casefold)


@pytest.mark.django_db
def test_only_safe_fields_and_no_mobile_numbers(people):
    rows = client(people['admin']).get(URL).json()
    assert set(rows[0]) == {'id', 'name', 'employee_code', 'initials', 'department', 'department_name'}  # no email, no login
    harsh = next(r for r in rows if r['name'] == 'Dr. Harsh Dev')
    assert harsh['employee_code'] is None and '9838549850' not in str(rows)
    assert next(r for r in rows if r['name'] == 'Faculty 007')['employee_code'] == 'EMP007'


@pytest.mark.django_db
def test_department_filter(people):
    rows = client(people['admin']).get(URL, {'department': str(people['ece'].pk)}).json()
    assert [r['name'] for r in rows] == ['Ms. Other Dept']
    assert len(client(people['admin']).get(URL, {'department': str(people['cse'].pk)}).json()) == 129


@pytest.mark.django_db
def test_same_permission_as_the_faculty_list(people):
    assert client().get(URL).status_code == client().get('/api/faculty/').status_code == 401
    teacher = User.objects.create_user('t@bbdu.test', 'x-Test-12345', role=Role.FACULTY)
    assert client(teacher).get(URL).status_code == client(teacher).get('/api/faculty/').status_code == 200
    assert client(people['admin']).post(URL, {}).status_code == 405  # read only
