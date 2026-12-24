"""Class reminders (milestone 6a): which classes, when, once only, and the settings API. FCM is mocked."""
import json
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from io import StringIO
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.utils import timezone

from academics.models import Course, CourseOffering, Section
from accounts.models import Role, User
from push import reminders
from push.models import DeviceToken, NotificationSettings, PushLog, ReminderLog
from push.tests import fcm  # noqa: F401
from rooms.models import Room
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, TemporaryScheduleBlock, TemporarySchedulePlan
from scheduling.tests.test_faculty_page_and_time import client_for
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

IST = ZoneInfo('Asia/Kolkata')
MONDAY, TUESDAY, SUNDAY = date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 27)


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), tzinfo=IST)


@pytest.fixture
def rd(temporary_data):
    """Trainer One teaches section A on Monday 9:00 (TMP101 Base class, room T-101), and has the app installed."""
    d = temporary_data
    d['semester'].type = 'EVEN'  # live_version() serves the Even semester
    d['semester'].save()
    d['section'].name = 'CSAI 2A'
    d['section'].save()
    user = User.objects.create_user(email='trainer@bbdu.test', password='x-Test-12345', role=Role.FACULTY)
    d['faculty'].user = user
    d['faculty'].save()
    DeviceToken.objects.create(user=user, token='fcm-token-' + 'r' * 40)
    d['user'] = user
    return d


def entry(d, weekday, slot, *, section=None, offering=None, length=1, kind='LECTURE', room=None, faculty=True):
    row = ScheduleEntry.objects.create(version=d['version'], section=section or d['section'], course_offering=offering or d['offering'],
                                       weekday=weekday, start_slot=d['slots'][slot], block_length=length, entry_type=kind,
                                       room=room or d['room'])
    if faculty:
        ScheduleEntryFaculty.objects.create(schedule_entry=row, faculty=d['faculty'])
    return row


def lab_offering(d, code='LAB201', name='Operating Systems Lab'):
    course = Course.objects.create(code=code, name=name, short_code=code[:4], credit=1)
    return CourseOffering.objects.create(semester=d['semester'], section=d['section'], course=course, weekly_periods=2,
                                         default_class_type='PRACTICAL', required_block_size=2)


def due(d, moment):
    return reminders.due(d['faculty'], moment)


@pytest.mark.django_db
def test_lead_time_window(rd):
    assert [a.start for a in due(rd, at(MONDAY, 8, 50))] == [time(9, 0)]
    assert due(rd, at(MONDAY, 8, 49)) == []
    assert len(due(rd, at(MONDAY, 8, 59))) == 1  # a late job still sends before the class starts
    assert due(rd, at(MONDAY, 9, 0)) == []  # never once the class has begun
    prefs = reminders.settings_for(rd['user'])
    prefs.lead_minutes = 15
    prefs.save()
    assert len(due(rd, at(MONDAY, 8, 45))) == 1 and due(rd, at(MONDAY, 8, 44)) == []


@pytest.mark.django_db
def test_message_text_and_data(rd):
    [alert] = due(rd, at(MONDAY, 8, 50))
    title, body, data = alert.message('Trainer One')
    assert title == 'Class at 9:00 AM'
    assert body == 'CSAI-2A | Base class | Room T-101'
    assert data['type'] == 'class_reminder' and data['date'] == '2026-12-28' and data['period'] == '1'
    assert data['time_24h'] == '09:00' and data['course_code'] == 'TMP101' and data['room'] == 'T-101'
    assert json.loads(data['section_list']) == ['CSAI-2A'] and data['room_type'] == 'classroom'
    assert data['is_lab_block'] == 'false' and data['faculty_name'] == 'Trainer One'


@pytest.mark.django_db
def test_two_period_lab_reminds_once_and_lab_room(rd):
    lab = Room.objects.create(code='Lab514', building='Main', floor='5', capacity=30, room_type='LAB')
    entry(rd, 0, 1, offering=lab_offering(rd), length=2, kind='PRACTICAL', room=lab)  # 10:00-12:00 as one entry
    alerts = reminders.classes_on(rd['faculty'], MONDAY)
    lab_alert = next(a for a in alerts if a.course_code == 'LAB201')
    assert lab_alert.is_lab_block and lab_alert.end == time(12, 0) and lab_alert.room_type == 'lab'
    assert lab_alert.message()[1] == 'CSAI-2A | Operating Systems Lab | Lab514'
    assert len(due(rd, at(MONDAY, 9, 55))) == 1 and due(rd, at(MONDAY, 10, 55)) == []


@pytest.mark.django_db
def test_lab_stored_as_two_single_periods_reminds_once(rd):
    offering = lab_offering(rd, 'LAB301', 'Networks Lab')
    entry(rd, 0, 5, offering=offering, kind='PRACTICAL')  # 14:00
    entry(rd, 0, 6, offering=offering, kind='PRACTICAL')  # 15:00
    labs = [a for a in reminders.classes_on(rd['faculty'], MONDAY) if a.course_code == 'LAB301']
    assert len(labs) == 1 and labs[0].start == time(14, 0) and labs[0].end == time(16, 0) and labs[0].is_lab_block
    assert len(due(rd, at(MONDAY, 13, 50))) == 1 and due(rd, at(MONDAY, 14, 50)) == []


@pytest.mark.django_db
def test_combined_sections_in_one_reminder(rd):
    other = Section.objects.create(program=rd['program'], semester=rd['semester'], year=2, name='CSAI 2B')
    entry(rd, 0, 0, section=other)  # same 9:00 class, second section
    [alert] = due(rd, at(MONDAY, 8, 50))
    assert alert.sections == ['CSAI-2A', 'CSAI-2B']
    assert alert.message()[1].startswith('CSAI-2A, CSAI-2B | Base class')


@pytest.mark.django_db
def test_free_day_lib_and_other_faculty_are_skipped(rd):
    assert reminders.classes_on(rd['faculty'], TUESDAY) == []  # no class on Tuesday
    lib = Course.objects.create(code='LIB', name='Library', short_code='LIB', credit=0)
    lib_offering = CourseOffering.objects.create(semester=rd['semester'], section=rd['section'], course=lib, weekly_periods=1)
    entry(rd, 1, 2, offering=lib_offering, kind='LIBRARY')
    entry(rd, 1, 3, offering=lib_offering)  # coded LIB even when typed as a lecture
    entry(rd, 1, 4, faculty=False)  # an unassigned class is nobody's reminder
    assert reminders.classes_on(rd['faculty'], TUESDAY) == []


@pytest.mark.django_db
def test_temporary_plan_overrides_the_regular_class(rd):
    plan = TemporarySchedulePlan.objects.create(base_timetable_version=rd['version'], title='Workshop', event_type='WORKSHOP',
                                                start_date=MONDAY, end_date=MONDAY, created_by=rd['admin'], status='PUBLISHED')
    plan.sections.add(rd['section'])
    block = TemporaryScheduleBlock.objects.create(plan=plan, section=rd['section'], weekday=0, start_slot=rd['slots'][0],
                                                  event_type='WORKSHOP', title='AI Workshop', room=rd['room'], override_regular_class=True)
    block.faculty.add(rd['faculty'])
    [alert] = due(rd, at(MONDAY, 8, 50))
    assert alert.is_temporary and alert.course_name == 'AI Workshop'
    assert [a.course_name for a in reminders.classes_on(rd['faculty'], MONDAY + timedelta(days=7))] == ['Base class']  # plan over


@pytest.mark.django_db
def test_job_sends_once_as_data_only_reminder(rd, fcm):
    first = reminders.run(at(MONDAY, 8, 50))
    assert [r['status'] for r in first] == ['sent']
    again = reminders.run(at(MONDAY, 8, 51))
    assert [r['status'] for r in again] == ['already sent']
    assert len(fcm) == 1
    message = fcm[0]
    assert message['title'] == '' and message['channel'] == 'class-reminders-v1'  # data-only: the app speaks and shows it
    assert message['data']['title'] == 'Class at 9:00 AM' and message['data']['type'] == 'class_reminder'
    assert ReminderLog.objects.filter(user=rd['user'], date=MONDAY, slot_start=time(9, 0), sent=1).count() == 1


@pytest.mark.django_db
def test_time_zone_boundaries(rd, fcm):
    utc = dt_timezone.utc
    assert reminders.run(datetime(2026, 12, 28, 3, 19, tzinfo=utc)) == []  # 8:49 AM IST
    assert [r['start'] for r in reminders.run(datetime(2026, 12, 28, 3, 20, tzinfo=utc))] == ['09:00']  # 8:50 AM IST
    ReminderLog.objects.all().delete()
    # 11:50 PM IST on Sunday is 18:20 UTC: Sunday in India, so Monday's class is not due yet.
    assert reminders.run(datetime(2026, 12, 27, 18, 20, tzinfo=utc)) == []
    # 00:05 AM IST Monday is still Sunday in UTC: the Indian date (Monday) is used, and 9:00 is hours away.
    assert reminders.run(datetime(2026, 12, 27, 18, 35, tzinfo=utc)) == []
    assert reminders.local(datetime(2026, 12, 27, 18, 35, tzinfo=utc)).date() == MONDAY


@pytest.mark.django_db
def test_switched_off_and_quiet_day(rd, fcm):
    prefs = reminders.settings_for(rd['user'])
    prefs.class_reminders_enabled = False
    prefs.save()
    assert reminders.run(at(MONDAY, 8, 50)) == []
    prefs.class_reminders_enabled, prefs.quiet_days = True, [0]
    prefs.save()
    assert reminders.run(at(MONDAY, 8, 50)) == []
    assert fcm == []


@pytest.mark.django_db
def test_only_faculty_with_a_phone_and_the_test_user(rd, fcm, settings):
    DeviceToken.objects.filter(user=rd['user']).update(active=False)
    assert reminders.run(at(MONDAY, 8, 50)) == []
    DeviceToken.objects.filter(user=rd['user']).update(active=True)
    settings.PUSH_TEST_USER_EMAIL = 'someone.else@bbdu.test'
    assert reminders.run(at(MONDAY, 8, 50)) == []
    settings.PUSH_TEST_USER_EMAIL = 'trainer@bbdu.test'
    assert len(reminders.run(at(MONDAY, 8, 50))) == 1


@pytest.mark.django_db
def test_throttle_three_per_minute(rd, fcm):
    for _ in range(3):
        PushLog.objects.create(user=rd['user'], kind='class_reminder', status=PushLog.Status.SENT)
    assert [r['status'] for r in reminders.run(at(MONDAY, 8, 50))] == ['throttled, next minute']
    assert fcm == [] and not ReminderLog.objects.exists()  # not claimed, so the next minute can send it


@pytest.mark.django_db
def test_morning_digest(rd, fcm):
    prefs = reminders.settings_for(rd['user'])
    prefs.morning_digest_enabled = True
    prefs.save()
    report = reminders.run(at(MONDAY, 7, 30))
    assert [(r['kind'], r['title']) for r in report] == [('digest', 'Today: 1 class')]
    assert report[0]['body'] == 'First at 9:00 AM | CSAI-2A | Room T-101'
    assert reminders.run(at(MONDAY, 7, 31))[0]['status'] == 'already sent'


@pytest.mark.django_db
def test_cleanup_keeps_thirty_days(rd):
    ReminderLog.objects.create(user=rd['user'], date=MONDAY - timedelta(days=31), slot_start=time(9, 0))
    ReminderLog.objects.create(user=rd['user'], date=MONDAY - timedelta(days=5), slot_start=time(9, 0))
    assert reminders.cleanup(at(MONDAY, 8, 0)) == 1 and ReminderLog.objects.count() == 1


@pytest.mark.django_db
def test_simulate_command_sends_and_writes_nothing(rd, fcm):
    out = StringIO()
    call_command('simulate_reminders', '--email', 'trainer@bbdu.test', '--at', '2026-12-28 08:50', stdout=out)
    text = out.getvalue()
    assert 'would send: Class at 9:00 AM | CSAI-2A | Base class | Room T-101' in text
    assert fcm == [] and not ReminderLog.objects.exists()
    out = StringIO()
    call_command('simulate_reminders', '--email', 'trainer@bbdu.test', '--day', '2026-12-28', stdout=out)
    assert '08:50  Class at 9:00 AM | CSAI-2A | Base class | Room T-101' in out.getvalue()


@pytest.mark.django_db
def test_settings_api(rd):
    c = client_for(rd['user'])
    r = c.get('/api/me/notification-settings/')
    assert r.status_code == 200
    assert r.json() == {'class_reminders_enabled': True, 'lead_minutes': 10, 'lead_choices': [5, 10, 15, 30],
                        'morning_digest_enabled': False, 'digest_time': '07:30', 'quiet_days': [5, 6], 'time_zone': 'Asia/Kolkata'}
    r = c.patch('/api/me/notification-settings/', {'lead_minutes': 15, 'class_reminders_enabled': False, 'digest_time': '08:00',
                                                   'quiet_days': [6]}, format='json')
    assert r.status_code == 200 and r.json()['lead_minutes'] == 15 and r.json()['digest_time'] == '08:00'
    prefs = NotificationSettings.objects.get(user=rd['user'])
    assert prefs.lead_minutes == 15 and not prefs.class_reminders_enabled and prefs.quiet_days == [6]
    for bad in ({'lead_minutes': 7}, {'lead_minutes': True}, {'digest_time': '7.30'}, {'quiet_days': [9]},
                {'class_reminders_enabled': 'yes'}, {'sound': 'bell'}):
        assert c.patch('/api/me/notification-settings/', bad, format='json').status_code == 400, bad
    admin = client_for(rd['admin'])
    assert admin.get('/api/me/notification-settings/').status_code == 403


@pytest.mark.django_db
def test_test_reminder_endpoint(rd, fcm):
    c = client_for(rd['user'])
    r = c.post('/api/me/notification-settings/test/')
    assert r.status_code == 200 and r.json()['sent'] == 1 and r.json()['data']['test'] == 'true'
    assert r.json()['title'].startswith('Class at')
    assert fcm[0]['channel'] == 'class-reminders-v1'
