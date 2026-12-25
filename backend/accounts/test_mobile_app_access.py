"""Mobile app access for faculty and staff: login, personal pages, reminders and the read only Browse.

Local test accounts only. TEST_PASSWORD is a made up test value, never a real password."""
from datetime import time

import pytest
from rest_framework.test import APIClient

from academics.models import Course, CourseOffering, Section
from accounts.app_access import APP_REFUSED_MESSAGE, SCOPE_MISSING_MESSAGE
from accounts.models import Role, User
from faculty.models import Faculty
from institutions.models import Department, Program
from push.models import DeviceToken
from push import reminders
from rooms.models import Room
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

TEST_PASSWORD = 'Local-Test-Only-42'


@pytest.fixture
def world(temporary_data):
    """Two departments in one published Even Semester timetable, with one class each and a shared lab (515 / Lab515)."""
    d = temporary_data
    d['semester'].type = 'EVEN'
    d['semester'].save()
    cse, version, slots = d['department'], d['version'], d['slots']
    ee = Department.objects.create(institution=d['institution'], name='Electrical', code='EE')
    ee_program = Program.objects.create(department=ee, name='Electrical', code='EEP', duration_years=4)
    ee_section = Section.objects.create(program=ee_program, semester=d['semester'], year=2, name='EE 2A')
    ee_course = Course.objects.create(code='EE201', name='Circuits Lab', short_code='CL', credit=2)
    ee_offering = CourseOffering.objects.create(semester=d['semester'], section=ee_section, course=ee_course, weekly_periods=2,
                                                default_class_type='PRACTICAL', required_block_size=2)
    lab, lab_alias, ee_only = (Room.objects.create(code=code, building='Main', floor='5', capacity=40, room_type='LAB')
                               for code in ('515', 'Lab515', 'EE-LAB'))
    cse_teacher = d['faculty']
    ee_teacher = Faculty.objects.create(name='Test EE Teacher', employee_code='EE-1', department=ee)
    # CSE class in Lab515 on Tuesday, EE two period practical in 515 on Wednesday and one in EE-LAB on Thursday.
    cse_lab = ScheduleEntry.objects.create(version=version, section=d['section'], course_offering=d['offering'], weekday=1,
                                           start_slot=slots[1], room=lab_alias)
    ScheduleEntryFaculty.objects.create(schedule_entry=cse_lab, faculty=cse_teacher)
    for weekday, room in ((2, lab), (3, ee_only)):
        entry = ScheduleEntry.objects.create(version=version, section=ee_section, course_offering=ee_offering, weekday=weekday,
                                             start_slot=slots[1], block_length=2, room=room, entry_type='PRACTICAL')
        ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=ee_teacher)
    d.update(cse=cse, ee=ee, ee_section=ee_section, ee_teacher=ee_teacher, cse_teacher=cse_teacher, ee_only=ee_only)
    return d


def make_user(email, role, **extra):
    departments = extra.pop('departments', None)
    user = User.objects.create_user(email, TEST_PASSWORD, role=role, **extra)
    if departments:
        user.managed_departments.set(departments)
    return user


@pytest.fixture
def people(world):
    w = world
    faculty = make_user('faculty@app.test', Role.FACULTY)
    w['cse_teacher'].user = faculty
    w['cse_teacher'].save()
    return {
        'faculty': faculty,
        'hod': make_user('hod@app.test', Role.HOD_OR_DEAN_APPROVER, management_scope='HOD', departments=[w['cse']]),
        'dean': make_user('dean@app.test', Role.HOD_OR_DEAN_APPROVER, management_scope='DEAN', departments=[w['cse'], w['ee']]),
        'hod_no_scope': make_user('hod-unset@app.test', Role.HOD_OR_DEAN_APPROVER),
        'coordinator': make_user('coordinator@app.test', Role.TIMETABLE_COORDINATOR),
        'ee_coordinator': make_user('ee-coordinator@app.test', Role.TIMETABLE_COORDINATOR, departments=[w['ee']]),
        'super_admin': make_user('root@app.test', Role.SUPER_ADMIN),
        'academic_admin': make_user('academic@app.test', Role.ACADEMIC_ADMIN),
        'viewer': make_user('viewer@app.test', Role.READ_ONLY_VIEWER),
        'class_coordinator': make_user('class@app.test', Role.CLASS_COORDINATOR),
        'inactive': make_user('inactive@app.test', Role.FACULTY, is_active=False),
    }


def client_for(user=None):
    client = APIClient()
    if user:
        client.force_authenticate(user)
    return client


def mobile_login(email, password=TEST_PASSWORD):
    return APIClient().post('/api/auth/login/', {'email': email, 'password': password, 'client': 'mobile'}, format='json')


# Login

@pytest.mark.django_db
@pytest.mark.parametrize('who', ['faculty', 'hod', 'dean', 'coordinator', 'super_admin'])
def test_the_five_app_roles_can_sign_in_on_mobile(people, who):
    response = mobile_login(people[who].email)
    assert response.status_code == 200
    assert response.data['access'] and response.data['refresh']
    assert response.data['user']['app_access']['allowed'] is True


@pytest.mark.django_db
@pytest.mark.parametrize('who', ['academic_admin', 'viewer', 'class_coordinator', 'inactive'])
def test_other_roles_and_inactive_accounts_are_refused_on_mobile_without_tokens(people, who):
    response = mobile_login(people[who].email)
    assert response.status_code == 403
    assert response.data['detail'] == APP_REFUSED_MESSAGE
    assert 'access' not in response.data and 'refresh' not in response.data


@pytest.mark.django_db
def test_wrong_password_gets_the_usual_answer_and_does_not_reveal_the_account(people):
    for email in ('inactive@app.test', 'academic@app.test', 'nobody@app.test'):
        response = mobile_login(email, 'not-the-password')
        assert response.status_code == 401
        assert response.data['detail'] != APP_REFUSED_MESSAGE


@pytest.mark.django_db
def test_web_login_is_unchanged_for_other_roles(people):
    response = APIClient().post('/api/auth/login/', {'email': 'academic@app.test', 'password': TEST_PASSWORD}, format='json')
    assert response.status_code == 200 and response.data['access']


@pytest.mark.django_db
def test_me_tells_the_app_what_to_show(people):
    def access(who):
        return client_for(people[who]).get('/api/auth/me/').data['app_access']
    faculty = access('faculty')
    assert faculty['has_own_timetable'] and not faculty['can_browse'] and faculty['role_label'] == 'Faculty'
    hod = access('hod')
    assert hod['can_browse'] and hod['browse_scope_ready'] and not hod['has_own_timetable']
    assert hod['role_label'] == 'Head of Department' and hod['browse_scope'] == 'Computing'
    assert access('dean')['role_label'] == 'Dean'
    assert access('coordinator')['browse_scope'] == 'All departments'
    assert access('super_admin')['role_label'] == 'Super Admin'
    unset = access('hod_no_scope')
    assert unset['can_browse'] and not unset['browse_scope_ready']
    assert access('academic_admin')['allowed'] is False


# Browse: who may use it

BROWSE_URLS = ['/api/browse/options/', '/api/browse/workload/', '/api/browse/timetable/?kind=section&id=00000000-0000-0000-0000-000000000000']


@pytest.mark.django_db
@pytest.mark.parametrize('who', ['faculty', 'academic_admin', 'viewer', 'class_coordinator'])
def test_browse_is_403_for_faculty_and_other_roles(people, world, who):
    client = client_for(people[who])
    for url in BROWSE_URLS + [f"/api/browse/timetable/?kind=faculty&id={world['ee_teacher'].pk}",
                              f"/api/browse/timetable/?kind=section&id={world['ee_section'].pk}",
                              '/api/browse/timetable/?kind=room&id=515']:
        assert client.get(url).status_code == 403, url


@pytest.mark.django_db
def test_browse_needs_a_login(world):
    for url in BROWSE_URLS:
        assert client_for().get(url).status_code == 401


@pytest.mark.django_db
def test_hod_without_departments_is_told_to_ask_the_super_admin(people):
    response = client_for(people['hod_no_scope']).get('/api/browse/options/')
    assert response.status_code == 403
    assert response.data['code'] == 'BROWSE_SCOPE_MISSING' and response.data['detail'] == SCOPE_MISSING_MESSAGE


@pytest.mark.django_db
@pytest.mark.parametrize('who', ['hod', 'dean', 'coordinator', 'super_admin'])
def test_browse_is_read_only(people, who):
    client = client_for(people[who])
    for url in BROWSE_URLS:
        for method in (client.post, client.put, client.patch, client.delete):
            assert method(url, {}, format='json').status_code == 405


# Browse: scope

def names(rows):
    return sorted(row['name'] for row in rows)


@pytest.mark.django_db
def test_hod_sees_only_their_department(people, world):
    client = client_for(people['hod'])
    options = client.get('/api/browse/options/').data
    assert names(options['sections']) == ['A']
    assert names(options['faculty']) == ['Trainer One']
    assert [room['id'] for room in options['rooms']] == ['515', 'T101']
    assert options['all_departments'] is False
    assert client.get(f"/api/browse/timetable/?kind=section&id={world['ee_section'].pk}").status_code == 403
    assert client.get(f"/api/browse/timetable/?kind=faculty&id={world['ee_teacher'].pk}").status_code == 403
    assert client.get('/api/browse/timetable/?kind=room&id=EE-LAB').status_code == 403
    # The shared lab shows only this department's class.
    room = client.get('/api/browse/timetable/?kind=room&id=515').data
    classes = [c for day in room['days'] for c in day['classes']]
    assert [(c['code'], c['sections']) for c in classes] == [('TMP101', ['A'])]
    assert room['title'] == 'Lab515'  # only the code its own classes use
    workload = client.get('/api/browse/workload/').data['faculty']
    assert [row['id'] for row in workload] == [str(world['cse_teacher'].pk)]


@pytest.mark.django_db
@pytest.mark.parametrize('who', ['dean', 'coordinator', 'super_admin'])
def test_dean_coordinator_and_super_admin_see_both_departments(people, world, who):
    client = client_for(people[who])
    options = client.get('/api/browse/options/').data
    assert names(options['sections']) == ['A', 'EE 2A']
    assert len(options['faculty']) >= 2
    ee = client.get(f"/api/browse/timetable/?kind=section&id={world['ee_section'].pk}")
    assert ee.status_code == 200
    wednesday = ee.data['days'][2]['classes']
    assert wednesday == [{'start': '10:00', 'end': '12:00', 'periods': 2, 'code': 'EE201', 'subject': 'Circuits Lab', 'type': 'Practical',
                          'sections': ['EE 2A'], 'rooms': ['515'], 'faculty': ['Test EE Teacher']}]
    room = client.get('/api/browse/timetable/?kind=room&id=Lab515').data
    assert sorted(c['code'] for day in room['days'] for c in day['classes']) == ['EE201', 'TMP101']


@pytest.mark.django_db
def test_coordinator_with_departments_is_limited_to_them(people, world):
    client = client_for(people['ee_coordinator'])
    options = client.get('/api/browse/options/').data
    assert names(options['sections']) == ['EE 2A']
    assert client.get(f"/api/browse/timetable/?kind=section&id={world['section'].pk}").status_code == 403


@pytest.mark.django_db
def test_workload_hours_follow_the_published_timetable(people, world):
    rows = {row['name']: row for row in client_for(people['super_admin']).get('/api/browse/workload/').data['faculty']}
    ee = rows['Test EE Teacher']
    assert (ee['practical_hours'], ee['theory_hours'], ee['total_hours'], ee['periods']) == (4.0, 0.0, 4.0, 4)
    cse = rows['Trainer One']
    assert (cse['theory_hours'], cse['practical_hours'], cse['periods']) == (2.0, 0.0, 2)


@pytest.mark.django_db
def test_bad_kind_or_id_is_rejected(people):
    client = client_for(people['super_admin'])
    assert client.get('/api/browse/timetable/?kind=teacher&id=1').status_code == 400
    assert client.get('/api/browse/timetable/?kind=section&id=not-a-uuid').status_code == 403


# Personal pages and reminders for staff who teach

@pytest.mark.django_db
def test_hod_who_teaches_gets_their_own_page_and_reminders(people, world):
    hod = people['hod']
    world['ee_teacher'].user = hod
    world['ee_teacher'].save()
    client = client_for(hod)
    assert client.get('/api/auth/me/').data['app_access']['has_own_timetable'] is True
    page = client.get('/api/faculty-timetable-page/me/')
    assert page.status_code == 200 and page.data['page']['faculty']['id'] == str(world['ee_teacher'].pk)
    assert client.get('/api/faculty-timetable-page/me/?source=draft').status_code == 403
    assert client.get('/api/faculty-timetable-page/me/temporary/').status_code == 200
    assert client.get('/api/me/notification-settings/').status_code == 200
    DeviceToken.objects.create(user=hod, token='t' * 40, platform='android')
    assert hod in reminders.candidates()


@pytest.mark.django_db
def test_staff_without_a_faculty_record_have_no_personal_page_or_reminders(people):
    client = client_for(people['coordinator'])
    assert client.get('/api/faculty-timetable-page/me/').status_code == 403
    assert client.get('/api/me/notification-settings/').status_code == 403
    # A phone may be registered by any signed-in user (for TEST pushes), but faculty pushes never reach this account.
    assert client.get('/api/me/devices/').status_code == 200
    from push import services
    assert not services.faculty_recipients([people['coordinator'].pk]).exists()


@pytest.mark.django_db
def test_faculty_still_sees_only_their_own_page(people, world):
    client = client_for(people['faculty'])
    assert client.get('/api/faculty-timetable-page/me/').status_code == 200
    assert client.get(f"/api/faculty-timetable-page/{world['ee_teacher'].pk}/").status_code == 403
    assert client.get('/api/me/notification-settings/').status_code == 200


@pytest.mark.django_db
def test_other_roles_linked_to_a_faculty_record_get_no_reminders(people, world):
    admin = people['academic_admin']
    world['ee_teacher'].user = admin
    world['ee_teacher'].save()
    DeviceToken.objects.create(user=admin, token='a' * 40, platform='android')
    assert admin not in reminders.candidates()
    assert client_for(admin).get('/api/me/notification-settings/').status_code == 403
