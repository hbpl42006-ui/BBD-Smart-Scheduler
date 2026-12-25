"""Push notifications: device registration, sending rules and the publish hooks (FCM is mocked)."""
from datetime import date

import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from push import events, services
from push.models import DeviceToken, PushLog
from scheduling.models import TemporaryScheduleBlock, TemporarySchedulePlan
from scheduling.tests.test_faculty_page_and_time import client_for, faculty_user, live  # noqa: F401
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401
from scheduling.tests.test_timetable_mail import mail_data  # noqa: F401

URL = '/api/me/devices/'
TOKEN = 'fcm-token-' + 'a' * 40


@pytest.fixture
def fcm(settings, tmp_path, monkeypatch):
    """Pretend Firebase is set up and record every message instead of sending it."""
    key = tmp_path / 'service-account.json'
    key.write_text('{}')
    settings.FIREBASE_CREDENTIALS_FILE = str(key)
    sent = []

    def fake_send(token, title, body, data, channel):
        if token.startswith('dead'):
            raise services.TokenInvalid('UnregisteredError')
        sent.append({'token': token, 'title': title, 'body': body, 'data': data, 'channel': channel})
        return f'msg-{len(sent)}'
    monkeypatch.setattr(services, '_send_one', fake_send)
    return sent


def phone(user, token=TOKEN):
    return DeviceToken.objects.create(user=user, token=token)


@pytest.mark.django_db
def test_faculty_registers_refreshes_and_a_token_moves_to_the_new_account(live):
    one, two = faculty_user(live['faculty'], 'one'), faculty_user(live['two'], 'two')
    r = client_for(one).post(URL, {'token': TOKEN, 'platform': 'android', 'app_version': '1.0.0', 'device_name': 'Pixel 7'}, format='json')
    assert r.status_code == 201
    assert client_for(one).post(URL, {'token': TOKEN, 'platform': 'android'}, format='json').status_code == 200  # same phone again
    assert client_for(two).post(URL, {'token': TOKEN}, format='json').status_code == 200  # phone handed to a colleague
    device = DeviceToken.objects.get(token=TOKEN)
    assert device.user == two and DeviceToken.objects.count() == 1
    listed = client_for(two).get(URL).json()
    assert listed[0]['token_end'] == TOKEN[-6:] and 'token' not in listed[0]  # the full token is never echoed back


@pytest.mark.django_db
def test_any_signed_in_user_registers_but_only_faculty_get_faculty_pushes(live):
    """Any signed-in user may register a phone (an admin, for TEST pushes); faculty pushes still go to faculty only."""
    from push import services
    assert APIClient().post(URL, {'token': TOKEN}, format='json').status_code == 401
    admin = client_for(live['admin'])
    assert admin.post(URL, {'token': TOKEN}, format='json').status_code == 201
    assert not services.faculty_recipients([live['admin'].pk]).exists()
    DeviceToken.objects.filter(token=TOKEN).delete()
    one = client_for(faculty_user(live['faculty'], 'one'))
    assert one.post(URL, {'token': 'short'}, format='json').status_code == 400
    assert one.post(URL, {'token': TOKEN, 'platform': 'windows'}, format='json').status_code == 400


@pytest.mark.django_db
def test_unregister_removes_only_my_own_device(live):
    one, two = faculty_user(live['faculty'], 'one'), faculty_user(live['two'], 'two')
    phone(two)
    assert client_for(one).delete(URL, {'token': TOKEN}, format='json').status_code == 404
    assert DeviceToken.objects.filter(token=TOKEN).exists()
    assert client_for(two).post(URL + 'unregister/', {'token': TOKEN}, format='json').status_code == 204
    assert not DeviceToken.objects.exists()


@pytest.mark.django_db
def test_without_firebase_credentials_pushes_are_skipped_and_logged(live):
    one = faculty_user(live['faculty'], 'one')
    phone(one)
    assert services.send_now([one.pk], kind='test', title='Hello', body='World') == {'sent': 0, 'failed': 0, 'skipped': 1}
    log = PushLog.objects.get()
    assert log.status == 'SKIPPED' and 'not configured' in log.error


@pytest.mark.django_db
def test_only_faculty_receive_and_the_test_user_limit(live, fcm, settings):
    one, two = faculty_user(live['faculty'], 'one'), faculty_user(live['two'], 'two')
    phone(one, TOKEN), phone(two, 'fcm-token-' + 'b' * 40), phone(live['admin'], 'fcm-token-' + 'c' * 40)
    assert services.send_now([one.pk, two.pk, live['admin'].pk], kind='test', title='T', body='B')['sent'] == 2  # admin never
    assert {m['token'] for m in fcm} == {TOKEN, 'fcm-token-' + 'b' * 40}
    fcm.clear()
    settings.PUSH_TEST_USER_EMAIL = one.email.upper()
    services.send_now([one.pk, two.pk], kind='test', title='T', body='B')
    assert [m['token'] for m in fcm] == [TOKEN]


@pytest.mark.django_db
def test_a_dead_token_is_switched_off_and_not_retried(live, fcm):
    one = faculty_user(live['faculty'], 'one')
    dead = phone(one, 'dead-token-' + 'x' * 40)
    assert services.send_now([one.pk], kind='test', title='T', body='B') == {'sent': 0, 'failed': 1, 'skipped': 0}
    dead.refresh_from_db()
    assert not dead.active and PushLog.objects.get().status == 'FAILED'
    assert services.send_now([one.pk], kind='test', title='T', body='B')['skipped'] == 1  # no active device left


@pytest.mark.django_db
def test_publish_push_goes_to_the_chosen_faculty_only(live, fcm, django_capture_on_commit_callbacks):
    one, two = faculty_user(live['faculty'], 'one'), faculty_user(live['two'], 'two')
    phone(one, TOKEN), phone(two, 'fcm-token-' + 'b' * 40)
    with django_capture_on_commit_callbacks(execute=True):
        events.timetable_published(live['version'], [live['faculty'].pk])
    assert [m['token'] for m in fcm] == [TOKEN]
    assert fcm[0]['data'] == {'type': 'timetable_published', 'version_id': str(live['version'].pk)}
    assert fcm[0]['channel'] == 'timetable-updates-v1'
    fcm.clear()
    with django_capture_on_commit_callbacks(execute=True):
        events.timetable_published(live['version'])  # no choice: everyone with classes in the version
    assert {m['token'] for m in fcm} == {TOKEN, 'fcm-token-' + 'b' * 40}


@pytest.mark.django_db
def test_temporary_plan_publish_pushes_only_the_affected_faculty(live, fcm, django_capture_on_commit_callbacks):
    d = live
    one, two = faculty_user(d['faculty'], 'one'), faculty_user(d['two'], 'two')
    phone(one, TOKEN), phone(two, 'fcm-token-' + 'b' * 40)
    plan = TemporarySchedulePlan.objects.create(base_timetable_version=d['version'], title='IBM training week', event_type='TRAINING',
                                                start_date=date(2026, 10, 5), end_date=date(2026, 10, 16), created_by=d['admin'])
    plan.sections.add(d['section'])
    # Replaces "one"'s Monday 9 AM class only; "two" teaches on Tuesday.
    TemporaryScheduleBlock.objects.create(plan=plan, section=d['section'], weekday=0, start_slot=d['slots'][0], block_length=1,
                                          event_type='TRAINING', title='IBM training', room=d['room'], override_regular_class=True)
    assert events.affected_faculty(plan) == {d['faculty'].pk}
    with django_capture_on_commit_callbacks(execute=True):
        r = client_for(d['admin']).post(f'/api/temporary-schedules/{plan.pk}/publish/')
    assert r.status_code == 200, r.content
    assert [m['token'] for m in fcm] == [TOKEN]
    assert fcm[0]['data']['type'] == 'temporary_plan' and fcm[0]['title'] == 'IBM training week'
    assert '05 Oct to 16 Oct' in fcm[0]['body']


@pytest.mark.django_db
def test_a_push_failure_never_breaks_the_caller(live, settings, tmp_path, monkeypatch):
    key = tmp_path / 'k.json'
    key.write_text('{}')
    settings.FIREBASE_CREDENTIALS_FILE = str(key)
    monkeypatch.setattr(services, '_send_one', lambda *a: (_ for _ in ()).throw(RuntimeError('quota exceeded')))
    one = faculty_user(live['faculty'], 'one')
    phone(one)
    assert services.send_now([one.pk], kind='test', title='T', body='B') == {'sent': 0, 'failed': 1, 'skipped': 0}
    assert 'quota exceeded' in PushLog.objects.get().error
