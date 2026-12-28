"""Timetable change notices: the diff engine, one notice per (version, faculty), retries with backoff, and the API.

Local test data only (made up people). FCM is replaced by a fake; nothing leaves the machine."""
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from academics.models import Course, CourseOffering, Section
from accounts.models import Role, User
from faculty.models import Faculty
from notifications.models import Notification, NotificationDelivery
from push import change_notices, services
from push.models import DeviceToken, TimetableChangeNotice as Notice
from rooms.models import Room
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, TemporaryScheduleBlock, TemporarySchedulePlan, TimetableVersion
from scheduling.services import change_diff
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

TOKEN_A = 'test-device-token-a-' + 'x' * 40  # made up, never a real FCM token


@pytest.fixture(autouse=True)
def after_commit_runs_now(monkeypatch, settings):
    """Tests run inside one transaction, so 'after commit' work is run at once here. No mail redirect in tests."""
    from types import SimpleNamespace
    from django.db import transaction
    monkeypatch.setattr(change_notices, 'transaction', SimpleNamespace(atomic=transaction.atomic, on_commit=lambda func: func()))
    settings.EMAIL_TEST_RECIPIENT = ''


@pytest.fixture
def tt(temporary_data):
    """v1 is live; v2 is a draft. Helpers put classes into either."""
    d = temporary_data
    d['entry'].delete()
    d['faculty'].delete()
    d['section_b'] = Section.objects.create(program=d['program'], semester=d['semester'], year=1, name='B')
    d['os'] = Course.objects.create(code='TMP202', name='Operating Systems', short_code='OS', credit=3)
    d['os_offering'] = CourseOffering.objects.create(semester=d['semester'], section=d['section'], course=d['os'], weekly_periods=2)
    d['dc_b'] = CourseOffering.objects.create(semester=d['semester'], section=d['section_b'], course=d['course'], weekly_periods=2)
    d['room2'] = Room.objects.create(code='T-102', building='Main', floor='1', capacity=50, room_type='CLASSROOM')
    d['lab'] = Room.objects.create(code='515', building='Main', floor='5', capacity=40, room_type='LAB')
    d['lab_alias'] = Room.objects.create(code='Lab515', building='Main', floor='5', capacity=40, room_type='LAB')
    d['old'] = d['version']
    d['old'].published_at = timezone.now() - timedelta(days=1)
    d['old'].save()
    d['new'] = TimetableVersion.objects.create(timetable=d['old'].timetable, version_no=2, status='DRAFT', created_by=d['admin'])
    d['users'] = {}
    return d


def person(d, code, name, with_user=True):
    user = None
    if with_user:
        user = User.objects.create_user(f'{code.lower() or name.split()[0].lower()}@test.local', 'Local-Test-Only-42', role=Role.FACULTY)
    return Faculty.objects.create(name=name, employee_code=code or None, department=d['department'], user=user, email=f'{name.split()[0].lower()}@mail.test')


def put(d, version, faculty, day, slot, offering=None, room=None, block=1, entry_type='LECTURE'):
    entry = ScheduleEntry.objects.create(version=version, section=(offering or d['offering']).section, course_offering=offering or d['offering'],
                                         weekday=day, start_slot=d['slots'][slot], block_length=block, room=room or d['room'], entry_type=entry_type)
    ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=faculty)
    return entry


def changes_for(d, faculty):
    result = change_diff.diff(d['old'], d['new'])
    return next((row['changes'] for row in result['faculty'] if row['faculty'].pk == faculty.pk), [])


# ---------- diff engine ----------

@pytest.mark.django_db
def test_simple_move(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 4, 0)
    put(tt, tt['new'], f, 0, 5)
    [change] = changes_for(tt, f)
    assert change['type'] == 'MOVED' and not change['room_changed']
    assert change['old']['day_short'] == 'Fri' and change['old']['short_time'] == '9-10'
    assert change['new']['day_short'] == 'Mon' and change['new']['short_time'] == '2-3'
    assert change['summary'] == 'TB A moved Fri 9-10 to Mon 2-3'


@pytest.mark.django_db
def test_swap_of_two_classes_is_two_moves(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0)                          # DC A Monday 9
    put(tt, tt['old'], f, 1, 1, offering=tt['os_offering'])  # OS A Tuesday 10
    put(tt, tt['new'], f, 1, 1)                          # swapped
    put(tt, tt['new'], f, 0, 0, offering=tt['os_offering'])
    changes = changes_for(tt, f)
    assert [c['type'] for c in changes] == ['MOVED', 'MOVED']
    assert {(c['old']['course_code'], c['old']['day'], c['new']['day']) for c in changes} == {('TMP101', 0, 1), ('TMP202', 1, 0)}


@pytest.mark.django_db
def test_room_change_only(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 2, 2)
    put(tt, tt['new'], f, 2, 2, room=tt['room2'])
    [change] = changes_for(tt, f)
    assert change['type'] == 'ROOM' and change['old']['room'] == 'T-101' and change['new']['room'] == 'T-102'


@pytest.mark.django_db
def test_move_and_room_change_together_is_one_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 2, 2)
    put(tt, tt['new'], f, 3, 3, room=tt['room2'])
    [change] = changes_for(tt, f)
    assert change['type'] == 'MOVED' and change['room_changed'] and 'room T-101 to T-102' in change['summary']


@pytest.mark.django_db
def test_room_alias_is_not_a_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 2, 2, room=tt['lab'])
    put(tt, tt['new'], f, 2, 2, room=tt['lab_alias'])
    assert changes_for(tt, f) == []


@pytest.mark.django_db
def test_section_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0)
    put(tt, tt['new'], f, 0, 0, offering=tt['dc_b'])
    [change] = changes_for(tt, f)
    assert change['type'] == 'SECTION' and change['old']['section'] == 'A' and change['new']['section'] == 'B'


@pytest.mark.django_db
def test_subject_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0)
    put(tt, tt['new'], f, 0, 0, offering=tt['os_offering'])
    [change] = changes_for(tt, f)
    assert change['type'] == 'SUBJECT' and change['new']['course_code'] == 'TMP202'


@pytest.mark.django_db
def test_two_hour_practical_counts_as_one_class(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0, block=2, entry_type='PRACTICAL')
    put(tt, tt['new'], f, 2, 5, block=2, entry_type='PRACTICAL')
    [change] = changes_for(tt, f)
    assert change['type'] == 'MOVED' and change['old']['short_time'] == '9-11' and change['new']['short_time'] == '2-4'


@pytest.mark.django_db
def test_practical_split_into_two_rows_is_not_a_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0, block=2, entry_type='PRACTICAL')
    put(tt, tt['new'], f, 0, 0, entry_type='PRACTICAL')
    put(tt, tt['new'], f, 0, 1, entry_type='PRACTICAL')
    assert changes_for(tt, f) == []


@pytest.mark.django_db
def test_faculty_without_employee_code_is_skipped(tt):
    coded = person(tt, 'E1', 'Asha One')
    blank = person(tt, '', 'Bina Code')
    put(tt, tt['old'], blank, 0, 0)
    put(tt, tt['new'], blank, 1, 0)
    put(tt, tt['old'], coded, 0, 2)
    put(tt, tt['new'], coded, 0, 2)
    result = change_diff.diff(tt['old'], tt['new'])
    assert result['faculty'] == [] and [row['name'] for row in result['skipped_no_code']] == ['Bina Code']


@pytest.mark.django_db
def test_faculty_with_no_change_gets_nothing(tt):
    f = person(tt, 'E1', 'Asha One')
    other = person(tt, 'E2', 'Ravi Two')
    put(tt, tt['old'], f, 0, 0)
    put(tt, tt['new'], f, 0, 0)
    put(tt, tt['old'], other, 1, 0)
    put(tt, tt['new'], other, 1, 1)
    result = change_diff.diff(tt['old'], tt['new'])
    assert [row['employee_code'] for row in result['faculty']] == ['E2'] and result['unchanged'] == 1


@pytest.mark.django_db
def test_reassignment_tells_both_faculty_their_own_change(tt):
    old_teacher, new_teacher = person(tt, 'E1', 'Asha One'), person(tt, 'E2', 'Ravi Two')
    put(tt, tt['old'], old_teacher, 0, 0)
    put(tt, tt['new'], new_teacher, 0, 0)
    assert [c['type'] for c in changes_for(tt, old_teacher)] == ['REMOVED']
    assert [c['type'] for c in changes_for(tt, new_teacher)] == ['ADDED']


@pytest.mark.django_db
def test_first_publish_sends_no_change_notice(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['new'], f, 0, 0)
    assert change_diff.diff(None, tt['new'])['first_publish'] is True
    assert change_notices.create(tt['new'], None) == [] and not Notice.objects.exists()


@pytest.mark.django_db
def test_training_plan_creates_no_change(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0)
    put(tt, tt['new'], f, 0, 0)
    plan = TemporarySchedulePlan.objects.create(base_timetable_version=tt['old'], title='Training', event_type='WORKSHOP',
                                                start_date=timezone.localdate(), end_date=timezone.localdate(), created_by=tt['admin'], status='PUBLISHED')
    TemporaryScheduleBlock.objects.create(plan=plan, section=tt['section'], weekday=0, start_slot=tt['slots'][0], block_length=1,
                                          event_type='WORKSHOP', title='Suspended for training', room=tt['room'], override_regular_class=True)
    assert change_diff.diff(tt['old'], tt['new'])['faculty'] == []


@pytest.mark.django_db
def test_push_text_is_short_and_plain(tt):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 4, 0)
    put(tt, tt['old'], f, 1, 2, offering=tt['os_offering'])
    put(tt, tt['new'], f, 0, 5)
    put(tt, tt['new'], f, 3, 3, offering=tt['os_offering'], room=tt['room2'])
    put(tt, tt['new'], f, 2, 6, offering=tt['dc_b'])
    title, body = change_diff.push_text(changes_for(tt, f))
    assert title == 'Your timetable changed'
    assert body.startswith('3 changes: ') and body.endswith('Tap to see details.') and '\u2014' not in body


# ---------- notices: create, send, retry ----------

class FakeFcm:
    def __init__(self):
        self.sent, self.fail_with = [], None

    def __call__(self, token, title, body, data, channel):
        if self.fail_with:
            raise self.fail_with
        self.sent.append({'token': token, 'title': title, 'body': body, 'data': data, 'channel': channel})
        return f'msg-{len(self.sent)}'


@pytest.fixture
def fcm(monkeypatch):
    fake = FakeFcm()
    monkeypatch.setattr(services, '_send_one', fake)
    monkeypatch.setattr(services, 'configured', lambda: True)
    return fake


def changed_teacher(tt, token=True):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 4, 0)
    put(tt, tt['new'], f, 0, 5)
    if token:
        DeviceToken.objects.create(user=f.user, token=TOKEN_A)
    return f


@pytest.mark.django_db
def test_create_sends_one_push_and_saves_an_update(tt, fcm):
    f = changed_teacher(tt)
    [notice] = change_notices.create(tt['new'], tt['old'], push=True)
    notice.refresh_from_db()
    assert notice.push_status == 'sent' and notice.attempts == 1 and notice.next_retry_at is None
    assert len(fcm.sent) == 1 and fcm.sent[0]['channel'] == 'timetable_changes'
    assert fcm.sent[0]['title'] == 'Your timetable changed' and fcm.sent[0]['data']['type'] == 'timetable_changes'
    update = Notification.objects.get(recipient=f.user, event_type='TIMETABLE_UPDATED')
    assert update.metadata['changes'][0]['type'] == 'MOVED' and str(notice.pk) == update.metadata['notice_id']


@pytest.mark.django_db
def test_publish_twice_notifies_once(tt, fcm):
    changed_teacher(tt)
    change_notices.create(tt['new'], tt['old'])
    assert change_notices.create(tt['new'], tt['old']) == []
    assert Notice.objects.count() == 1 and len(fcm.sent) == 1 and Notification.objects.filter(event_type='TIMETABLE_UPDATED').count() == 1


@pytest.mark.django_db
def test_failure_is_retried_with_backoff_then_sent(tt, fcm):
    changed_teacher(tt)
    fcm.fail_with = ConnectionError('network down')
    [notice] = change_notices.create(tt['new'], tt['old'])
    notice.refresh_from_db()
    assert notice.push_status == 'failed' and notice.attempts == 1
    first_retry = notice.next_retry_at
    now = timezone.now()
    assert timedelta(seconds=50) < first_retry - now <= timedelta(minutes=1)
    assert change_notices.process_due(now=now)['processed'] == 0  # not due yet
    fcm.fail_with = None
    assert change_notices.process_due(now=first_retry + timedelta(seconds=1))['processed'] == 1
    notice.refresh_from_db()
    assert notice.push_status == 'sent' and notice.attempts == 2 and notice.last_error == ''


@pytest.mark.django_db
def test_backoff_is_1_5_15_60_then_failed_for_good(tt, fcm):
    changed_teacher(tt)
    fcm.fail_with = ConnectionError('network down')
    [notice] = change_notices.create(tt['new'], tt['old'])
    gaps = []
    for _ in range(4):
        notice.refresh_from_db()
        gaps.append(notice.next_retry_at)
        change_notices.process_due(now=notice.next_retry_at)
    notice.refresh_from_db()
    assert notice.attempts == 5 and notice.push_status == 'failed' and notice.next_retry_at is None
    assert 'ConnectionError' in notice.last_error and TOKEN_A not in notice.last_error
    minutes = [round((b - a).total_seconds() / 60) for a, b in zip(gaps, gaps[1:])]
    assert minutes == [5, 15, 60]


@pytest.mark.django_db
def test_two_runners_cannot_send_the_same_notice(tt, fcm):
    changed_teacher(tt)
    with mock.patch.object(change_notices, 'start'):  # keep it pending, as if the thread had not run yet
        [notice] = change_notices.create(tt['new'], tt['old'])
    now = timezone.now()
    first = change_notices.claim(notice.pk, 0, now)
    second = change_notices.claim(notice.pk, 0, now)  # the other runner read the same row a moment ago
    assert first is not None and second is None
    change_notices.send(first, now)
    assert change_notices.process_due(now=now)['processed'] == 0
    assert len(fcm.sent) == 1


@pytest.mark.django_db
def test_stuck_sending_goes_back_to_pending(tt, fcm):
    changed_teacher(tt)
    with mock.patch.object(change_notices, 'start'):
        [notice] = change_notices.create(tt['new'], tt['old'])
    now = timezone.now()
    claimed = change_notices.claim(notice.pk, 0, now)
    assert claimed.push_status == 'sending'
    assert change_notices.process_due(now=now + timedelta(minutes=5))['released'] == 0
    result = change_notices.process_due(now=now + timedelta(minutes=11))
    notice.refresh_from_db()
    assert result['released'] == 1 and notice.push_status == 'sent' and len(fcm.sent) == 1


@pytest.mark.django_db
def test_push_not_configured_is_skipped_and_logged(tt, monkeypatch, caplog):
    changed_teacher(tt)
    monkeypatch.setattr(services, 'configured', lambda: False)
    [notice] = change_notices.create(tt['new'], tt['old'])
    notice.refresh_from_db()
    assert notice.push_status == 'skipped' and notice.push_detail == 'push not configured' and notice.next_retry_at is None
    assert 'Push not configured' in caplog.text and TOKEN_A not in caplog.text


@pytest.mark.django_db
def test_invalid_token_is_switched_off(tt, fcm):
    f = changed_teacher(tt)
    fcm.fail_with = services.TokenInvalid('UnregisteredError')
    [notice] = change_notices.create(tt['new'], tt['old'])
    notice.refresh_from_db()
    assert DeviceToken.objects.get(user=f.user).active is False
    assert notice.push_status == 'skipped' and 'no longer valid' in notice.push_detail


@pytest.mark.django_db
def test_no_app_means_email_only(tt, fcm):
    changed_teacher(tt, token=False)
    with mock.patch('push.change_notices.send_delivery', side_effect=lambda d: (setattr(d, 'status', 'SENT'), d)[1]):
        [notice] = change_notices.create(tt['new'], tt['old'], push=True, email=True)
    notice.refresh_from_db()
    assert notice.push_status == 'skipped' and notice.push_detail == 'no app installed'
    assert notice.email_status == 'sent' and NotificationDelivery.objects.filter(channel='EMAIL', recipient_address='asha@mail.test').exists()


@pytest.mark.django_db
def test_notify_faculty_off_sends_no_push_but_keeps_the_update(tt, fcm):
    f = changed_teacher(tt)
    [notice] = change_notices.create(tt['new'], tt['old'], push=False)
    notice.refresh_from_db()
    assert notice.push_status == 'skipped' and not fcm.sent
    assert Notification.objects.filter(recipient=f.user, event_type='TIMETABLE_UPDATED').exists()


# ---------- through the Publish API ----------

def publish_through_versions_page(client, tt, body=None):
    reviewer = User.objects.create_user('publisher@test.local', 'Local-Test-Only-42', role=Role.ACADEMIC_ADMIN)
    tt['new'].status = 'APPROVED'
    tt['new'].save()
    client.force_authenticate(reviewer)
    return client.post(f"/api/versions/{tt['new'].pk}/publish/", body or {}, format='json')


@pytest.mark.django_db
def test_publish_succeeds_when_fcm_is_down(tt, fcm, django_capture_on_commit_callbacks):
    changed_teacher(tt)
    fcm.fail_with = RuntimeError('FCM unavailable')
    with mock.patch('scheduling.views._validation', return_value={'valid': True, 'conflicts': []}), \
            django_capture_on_commit_callbacks(execute=True):
        response = publish_through_versions_page(APIClient(), tt)
    assert response.status_code == 200
    tt['new'].refresh_from_db()
    notice = Notice.objects.get()
    assert tt['new'].status == 'PUBLISHED' and notice.push_status == 'failed' and notice.next_retry_at is not None


@pytest.mark.django_db
def test_publish_with_notify_off_sends_no_push(tt, fcm, django_capture_on_commit_callbacks):
    changed_teacher(tt)
    with mock.patch('scheduling.views._validation', return_value={'valid': True, 'conflicts': []}), \
            django_capture_on_commit_callbacks(execute=True):
        assert publish_through_versions_page(APIClient(), tt, {'notify_faculty': False}).status_code == 200
    assert Notice.objects.get().push_status == 'skipped' and not fcm.sent


@pytest.mark.django_db
def test_publish_with_no_changes_notifies_nobody(tt, fcm, django_capture_on_commit_callbacks):
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['old'], f, 0, 0)
    put(tt, tt['new'], f, 0, 0)
    admin = APIClient()
    admin.force_authenticate(tt['admin'])
    preview = admin.get(f"/api/versions/{tt['new'].pk}/change-preview/").json()
    assert preview['no_faculty_affected'] is True and preview['faculty_count'] == 0
    with mock.patch('scheduling.views._validation', return_value={'valid': True, 'conflicts': []}), \
            django_capture_on_commit_callbacks(execute=True):
        assert publish_through_versions_page(APIClient(), tt).status_code == 200
    assert not Notice.objects.exists() and not fcm.sent


# ---------- API: preview, summary, updates, devices, test push ----------

@pytest.mark.django_db
def test_preview_lists_people_changes_and_skipped(tt, fcm):
    changed_teacher(tt)
    blank = person(tt, '', 'Bina Code')
    put(tt, tt['new'], blank, 2, 2)
    admin = APIClient()
    admin.force_authenticate(tt['admin'])
    data = admin.get(f"/api/versions/{tt['new'].pk}/change-preview/").json()
    assert data['first_publish'] is False and data['previous_version_no'] == 1 and data['push_configured'] is True
    assert [(p['name'], p['changes_count'], p['has_app']) for p in data['faculty']] == [('Asha One', 1, True)]
    assert [p['name'] for p in data['skipped_no_code']] == ['Bina Code']


@pytest.mark.django_db
def test_preview_says_first_publish(tt):
    tt['old'].delete()
    f = person(tt, 'E1', 'Asha One')
    put(tt, tt['new'], f, 0, 0)
    admin = APIClient()
    admin.force_authenticate(tt['admin'])
    data = admin.get(f"/api/versions/{tt['new'].pk}/change-preview/").json()
    assert data['first_publish'] is True and data['faculty'] == []


@pytest.mark.django_db
def test_faculty_cannot_see_preview_or_summary(tt):
    f = changed_teacher(tt, token=False)
    client = APIClient()
    client.force_authenticate(f.user)
    assert client.get(f"/api/versions/{tt['new'].pk}/change-preview/").status_code == 403
    assert client.get(f"/api/versions/{tt['new'].pk}/change-notices/").status_code == 403


@pytest.mark.django_db
def test_summary_after_publish(tt, fcm):
    changed_teacher(tt)
    change_notices.create(tt['new'], tt['old'])
    admin = APIClient()
    admin.force_authenticate(tt['admin'])
    data = admin.get(f"/api/versions/{tt['new'].pk}/change-notices/").json()
    assert data['total'] == 1 and data['push']['sent'] == 1 and data['rows'][0]['name'] == 'Asha One'


@pytest.mark.django_db
def test_faculty_sees_only_their_own_updates(tt, fcm):
    asha = changed_teacher(tt)
    ravi = person(tt, 'E2', 'Ravi Two')
    put(tt, tt['old'], ravi, 1, 0)
    put(tt, tt['new'], ravi, 1, 1)
    change_notices.create(tt['new'], tt['old'])
    client = APIClient()
    client.force_authenticate(asha.user)
    rows = client.get('/api/notifications/?kind=timetable').json()['results']
    assert len(rows) == 1 and rows[0]['metadata']['changes'][0]['old']['day'] == 4
    other = Notification.objects.get(recipient=ravi.user)
    assert client.post(f'/api/notifications/{other.pk}/read/').status_code == 404
    assert client.get('/api/notifications/unread-count/?kind=timetable').json()['count'] == 1


@pytest.mark.django_db
def test_any_signed_in_user_can_register_a_device(tt):
    admin = APIClient()
    admin.force_authenticate(tt['admin'])
    assert admin.post('/api/me/devices/', {'token': TOKEN_A}, format='json').status_code == 201
    assert DeviceToken.objects.get(token=TOKEN_A).user == tt['admin']
    assert admin.post('/api/me/devices/unregister/', {'token': TOKEN_A}, format='json').status_code == 204


@pytest.mark.django_db
def test_test_push_to_me_and_to_a_faculty(tt, fcm):
    f = changed_teacher(tt)
    root = APIClient()
    root.force_authenticate(tt['admin'])
    assert root.post('/api/push/test/', {}, format='json').status_code == 400  # admin has no phone yet
    DeviceToken.objects.create(user=tt['admin'], token='admin-device-token-' + 'y' * 40)
    mine = root.post('/api/push/test/', {}, format='json').json()
    assert mine['sent'] == 1 and fcm.sent[-1]['title'].startswith('TEST')
    assert [row['id'] for row in root.get('/api/push/test/faculty/').json()] == [str(f.pk)]
    theirs = root.post('/api/push/test/', {'faculty_id': str(f.pk)}, format='json').json()
    assert theirs['sent'] == 1 and fcm.sent[-1]['token'] == TOKEN_A and 'TEST' in fcm.sent[-1]['body']


@pytest.mark.django_db
def test_only_super_admin_can_test_a_faculty(tt, fcm):
    f = changed_teacher(tt)
    academic = User.objects.create_user('academic@test.local', 'Local-Test-Only-42', role=Role.ACADEMIC_ADMIN)
    client = APIClient()
    client.force_authenticate(academic)
    assert client.post('/api/push/test/', {'faculty_id': str(f.pk)}, format='json').status_code == 403
    assert client.get('/api/push/test/faculty/').status_code == 403
    teacher = APIClient()
    teacher.force_authenticate(f.user)
    assert teacher.post('/api/push/test/', {}, format='json').status_code == 403


@pytest.mark.django_db
def test_test_push_when_not_configured(tt, monkeypatch):
    monkeypatch.setattr(services, 'configured', lambda: False)
    DeviceToken.objects.create(user=tt['admin'], token='admin-device-token-' + 'y' * 40)
    root = APIClient()
    root.force_authenticate(tt['admin'])
    response = root.post('/api/push/test/', {}, format='json')
    assert response.status_code == 400 and response.json()['detail'] == 'Push not configured on this server.'


@pytest.mark.django_db
def test_change_email_lists_what_changed_on_top_of_the_pdf_mail(tt, fcm):
    from scheduling.services import timetable_mail
    f = changed_teacher(tt)
    change_notices.create(tt['new'], tt['old'])
    message = timetable_mail.compose(tt['new'], f, None, None, timetable_mail.changes_for(tt['new'], f))
    assert 'What changed:' in message.body and 'TB A moved Fri 9-10 to Mon 2-3' in message.body
    assert message.body.index('What changed:') < message.body.index('has been published')


@pytest.mark.django_db
def test_combined_class_is_one_class_in_the_diff(tt):
    f = person(tt, 'E1', 'Asha One')
    for version, day in ((tt['old'], 0), (tt['new'], 2)):
        put(tt, version, f, day, 0)                          # TB to section A
        put(tt, version, f, day, 0, offering=tt['dc_b'])     # the same subject to section B, same slot
    [change] = changes_for(tt, f)
    assert change['type'] == 'MOVED' and change['old']['section'] == 'A, B' and change['new']['day_short'] == 'Wed'
