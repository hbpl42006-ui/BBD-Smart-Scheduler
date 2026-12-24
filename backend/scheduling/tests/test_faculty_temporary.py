"""GET /api/faculty-timetable-page/me/temporary/: published training/temporary changes for the logged in faculty only."""
from datetime import date

import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from scheduling.models import TemporaryScheduleBlock, TemporarySchedulePlan
from scheduling.services import temporary_schedules as ts
from scheduling.tests.test_faculty_page_and_time import client_for, faculty_user, live  # noqa: F401
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401
from scheduling.tests.test_timetable_mail import mail_data  # noqa: F401

URL = '/api/faculty-timetable-page/me/temporary/'


@pytest.fixture
def plans(live, monkeypatch):
    d = live
    monkeypatch.setattr(ts, 'academic_today', lambda: date(2026, 10, 1))

    def plan(title, status='PUBLISHED', start=date(2026, 10, 5), end=date(2026, 10, 16)):
        p = TemporarySchedulePlan.objects.create(base_timetable_version=d['version'], title=title, event_type='TRAINING',
                                                 start_date=start, end_date=end, created_by=d['admin'], status=status)
        p.sections.add(d['section'])
        return p
    # Replaces "one"'s Monday 9 AM class (slot 0) with a training run by an outside trainer.
    training = plan('IBM training week')
    TemporaryScheduleBlock.objects.create(plan=training, section=d['section'], weekday=0, start_slot=d['slots'][0], block_length=1,
                                          event_type='TRAINING', title='IBM training', room=d['room'], override_regular_class=True)
    # A Wednesday session taken by "two" (a new class for two only).
    special = plan('Special classes')
    block = TemporaryScheduleBlock.objects.create(plan=special, section=d['section'], weekday=2, start_slot=d['slots'][3], block_length=1,
                                                  event_type='SPECIAL_CLASS', title='Extra revision', room=d['room'])
    block.faculty.add(d['two'])
    # Must never show: a draft plan and a plan that already ended.
    draft = plan('Draft plan', status='DRAFT')
    TemporaryScheduleBlock.objects.create(plan=draft, section=d['section'], weekday=0, start_slot=d['slots'][0], title='Draft session', override_regular_class=True)
    old = plan('Old plan', start=date(2026, 9, 1), end=date(2026, 9, 20))
    TemporaryScheduleBlock.objects.create(plan=old, section=d['section'], weekday=0, start_slot=d['slots'][0], title='Old session', override_regular_class=True)
    return d


@pytest.mark.django_db
def test_faculty_sees_own_cancelled_classes_with_times_in_12_hours(plans):
    data = client_for(faculty_user(plans['faculty'], 'one')).get(URL).json()
    assert [p['title'] for p in data['plans']] == ['IBM training week']
    changes = data['plans'][0]['changes']
    assert [c['date'] for c in changes] == ['2026-10-05', '2026-10-12']  # the two Mondays inside the plan
    first = changes[0]
    assert first['cancelled'] and first['kind'] == 'cancelled' and first['new'] is None
    assert first['original'] == {'time': '9:00 AM - 10:00 AM', 'start': '09:00', 'end': '10:00', 'room': 'T-101'}
    assert first['course_code'] == 'TMP101' and first['section'] == 'A' and first['reason'] == 'IBM training'


@pytest.mark.django_db
def test_another_faculty_sees_only_their_own_plan(plans):
    data = client_for(faculty_user(plans['two'], 'two')).get(URL).json()
    assert [p['title'] for p in data['plans']] == ['Special classes']  # not the IBM week, which only touches "one"
    change = data['plans'][0]['changes'][0]
    assert change['kind'] == 'new' and change['new']['time'] == '12:00 PM - 1:00 PM' and change['course_name'] == 'Extra revision'
    text = str(data)
    assert 'Draft' not in text and 'Old plan' not in text and 'IBM' not in text


@pytest.mark.django_db
def test_faculty_without_changes_gets_an_empty_list(plans):
    data = client_for(faculty_user(plans['idle'], 'idle')).get(URL).json()
    assert data['plans'] == [] and data['today'] == '2026-10-01'


@pytest.mark.django_db
def test_other_roles_behave_like_the_other_me_endpoints(plans):
    admin = client_for(plans['admin'])
    assert admin.get(URL).status_code == admin.get('/api/faculty-timetable-page/me/').status_code
    viewer = User.objects.create_user('viewer@test.local', 'x-Test-12345', role=Role.ACADEMIC_ADMIN)
    viewer_client = client_for(viewer)
    assert viewer_client.get(URL).status_code == viewer_client.get('/api/faculty-timetable-page/me/').status_code
    unlinked = User.objects.create_user('nolink2@test.local', 'x-Test-12345', role=Role.FACULTY)
    r = client_for(unlinked).get(URL)
    assert r.status_code == 404 and r.json()['code'] == 'FACULTY_PROFILE_NOT_LINKED'
    assert client_for(faculty_user(plans['faculty'], 'one')).get(URL + '?source=draft').status_code == 403


@pytest.mark.django_db
def test_not_signed_in_is_401(plans):
    assert APIClient().get(URL).status_code == 401


@pytest.mark.django_db
def test_page_slots_carry_24h_start_and_end_for_the_app(plans):
    page = client_for(faculty_user(plans['faculty'], 'one')).get('/api/faculty-timetable-page/me/').json()['page']
    assert page['slots'][0]['start'] == '09:00' and page['slots'][0]['end'] == '10:00'
    assert page['slots'][0]['full'] == '9:00 AM - 10:00 AM'
