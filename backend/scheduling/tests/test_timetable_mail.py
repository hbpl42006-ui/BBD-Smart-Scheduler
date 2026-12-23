"""Each faculty gets one mail with their own timetable PDF and nobody else's."""
import re
import zlib

import pytest
from django.core import mail as django_mail
from rest_framework.test import APIClient

from accounts.models import Role, User
from faculty.models import Faculty
from scheduling.models import FacultyTimetableMail as Log, ScheduleEntry, ScheduleEntryFaculty, TimetableVersion
from scheduling.services import faculty_mail, timetable_mail
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401


@pytest.fixture
def mail_data(temporary_data, settings):
    settings.TIMETABLE_MAIL_INLINE = True
    settings.TIMETABLE_MAIL_RETRY_DELAY = 0
    settings.EMAIL_TEST_RECIPIENT = ''
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    d = temporary_data
    d['semester'].type = 'EVEN'
    d['semester'].save()
    one = d['faculty']
    one.email, one.employee_code = 'one@bbdu.test', 'SECRET-CODE-1'
    one.save()
    dept = d['department']
    two = Faculty.objects.create(name='Ms. Second Person', employee_code='T-2', department=dept, email='two@bbdu.test')
    no_email = Faculty.objects.create(name='Dr. Gaurav Nomail', employee_code='T-3', department=dept)
    idle = Faculty.objects.create(name='Mr. Idle Person', employee_code='T-4', department=dept, email='idle@bbdu.test')
    for who, slot in ((two, 1), (no_email, 2)):
        entry = ScheduleEntry.objects.create(version=d['version'], section=d['section'], course_offering=d['offering'],
                                             weekday=1, start_slot=d['slots'][slot], room=d['room'])
        ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=who)
    ScheduleEntry.objects.create(version=d['version'], section=d['section'], course_offering=d['offering'], weekday=2,
                                 start_slot=d['slots'][0], room=d['room'], external_trainer='IBM Industry Trainer')
    d.update(two=two, no_email=no_email, idle=idle)
    return d


def pdf_text(message):
    assert len(message.attachments) == 1
    name, content, kind = message.attachments[0]
    assert kind == 'application/pdf' and content.startswith(b'%PDF')
    drawn = b' '.join(zlib.decompress(m) for m in re.findall(rb'stream\n(.*?)\nendstream', content, re.S))
    return name, drawn.decode('cp1252')


def run(d, **options):
    timetable_mail.prepare(d['version'], **options)
    timetable_mail.start(d['version'].pk)


@pytest.mark.django_db
def test_one_mail_per_faculty_with_only_their_own_pdf(mail_data):
    d = mail_data
    run(d)
    by_to = {m.to[0]: m for m in django_mail.outbox}
    assert sorted(by_to) == ['one@bbdu.test', 'two@bbdu.test']  # no mail for no-email, idle or the external trainer
    for message in django_mail.outbox:
        assert len(message.to) == 1 and not message.cc and not message.bcc
    name, text = pdf_text(by_to['one@bbdu.test'])
    assert 'Faculty: Trainer One' in text and 'Second Person' not in text and 'Gaurav' not in text
    assert 'Dean \\(School of Engineering\\)' in text and 'Head-B.Tech' in text  # same footer as the faculty book
    assert name == 'Timetable_Trainer_One_Even_2026-27_v1.pdf'
    _, text = pdf_text(by_to['two@bbdu.test'])
    assert 'Faculty: Ms. Second Person' in text and 'Trainer One' not in text
    assert 'IBM' not in text  # an external trainer is on no faculty page
    assert all(m.from_email.startswith('BBD Smart Scheduler') for m in django_mail.outbox)


@pytest.mark.django_db
def test_mail_text(mail_data):
    d = mail_data
    run(d)
    message = next(m for m in django_mail.outbox if m.to == ['two@bbdu.test'])
    assert message.subject == 'Your Timetable: Odd 2026-27 (v1)'
    assert 'Dear Ms. Second Person' in message.body and 'total weekly hours: 1' in message.body.lower()
    assert 'Free day' in message.body and 'attached' in message.body and 'Timetable Coordinator' in message.body
    for private in ('T-2', 'SECRET-CODE', 'two@bbdu.test'):
        assert private not in message.body and private not in message.alternatives[0][0]


@pytest.mark.django_db
def test_skips_are_reported_and_logged(mail_data):
    d = mail_data
    run(d)
    rows = {r.faculty_name: r for r in Log.objects.filter(version=d['version'])}
    assert rows['Dr. Gaurav Nomail'].status == 'skipped' and rows['Dr. Gaurav Nomail'].reason == 'No email address'
    assert rows['Mr. Idle Person'].status == 'skipped' and rows['Mr. Idle Person'].reason == 'No classes allotted'
    assert rows['Trainer One'].status == 'sent' and rows['Trainer One'].sent_at
    d['client'] = APIClient()
    d['client'].force_authenticate(d['admin'])
    preview = d['client'].post('/api/timetable-mail/preview/', {}, format='json').json()
    assert {s['name']: s['reason'] for s in preview['skipped']} == {'Dr. Gaurav Nomail': 'No email address', 'Mr. Idle Person': 'No classes allotted'}
    assert preview['will_send'] == 0 and preview['already_sent'] == 2


@pytest.mark.django_db
def test_include_empty_sends_a_mail_without_attachment(mail_data):
    d = mail_data
    run(d, include_empty=True)
    idle = next(m for m in django_mail.outbox if m.to == ['idle@bbdu.test'])
    assert not idle.attachments and 'No classes are allotted' in idle.body
    assert len(django_mail.outbox) == 3


@pytest.mark.django_db
def test_sending_twice_does_not_duplicate_and_resend_all_does(mail_data):
    d = mail_data
    run(d)
    run(d)
    assert len(django_mail.outbox) == 2
    run(d, resend_all=True)
    assert len(django_mail.outbox) == 4


@pytest.mark.django_db
def test_failed_send_is_retried_logged_and_does_not_break_publish(mail_data, monkeypatch, django_capture_on_commit_callbacks):
    d = mail_data
    calls = []

    def boom(self, fail_silently=False):
        calls.append(self.to)
        raise OSError('smtp down')

    monkeypatch.setattr('django.core.mail.EmailMessage.send', boom)
    with django_capture_on_commit_callbacks(execute=True):
        assert faculty_mail.queue(d['version'], d['admin']) == 2  # returns at once, never raises
    rows = {r.faculty_name: r for r in Log.objects.filter(version=d['version'])}
    assert rows['Trainer One'].status == 'failed' and 'smtp down' in rows['Trainer One'].error and rows['Trainer One'].attempts == 3
    assert len(calls) == 6  # 3 tries each, and the second person was still tried
    monkeypatch.undo()
    admin = APIClient()
    admin.force_authenticate(d['admin'])
    assert admin.post('/api/timetable-mail/retry-failed/', {}, format='json').status_code == 200
    assert sorted(m.to[0] for m in django_mail.outbox) == ['one@bbdu.test', 'two@bbdu.test']


@pytest.mark.django_db
def test_test_recipient_redirects_everything(mail_data, settings):
    d = mail_data
    settings.EMAIL_TEST_RECIPIENT = 'me@example.com'
    run(d)
    assert len(django_mail.outbox) == 2
    assert all(m.to == ['me@example.com'] for m in django_mail.outbox)
    assert sorted(m.subject.split(']')[0] for m in django_mail.outbox) == ['[TEST for Ms. Second Person', '[TEST for Trainer One']
    assert 'Test mode' in timetable_mail.test_mode()['message']


@pytest.mark.django_db
def test_drafts_are_refused_for_faculty_and_roles_are_checked(mail_data):
    d = mail_data
    draft = TimetableVersion.objects.create(timetable=d['version'].timetable, version_no=2, status='DRAFT', created_by=d['admin'])
    admin = APIClient()
    admin.force_authenticate(d['admin'])
    response = admin.post('/api/timetable-mail/send/', {'version': str(draft.pk)}, format='json')
    assert response.status_code == 400 and 'published' in response.json()['detail'] and not django_mail.outbox
    assert admin.post('/api/timetable-mail/test/', {'version': str(draft.pk), 'faculty_id': str(d['faculty'].pk)}, format='json').status_code == 400
    for role in (Role.FACULTY, Role.TIMETABLE_COORDINATOR):
        outsider = APIClient()
        outsider.force_authenticate(User.objects.create_user(f'{role}@test.local', 'pass', role=role))
        for url in ('options/', 'status/'):
            assert outsider.get(f'/api/timetable-mail/{url}').status_code == 403
        assert outsider.post('/api/timetable-mail/send/', {}, format='json').status_code == 403
    assert APIClient().get('/api/timetable-mail/options/').status_code in (401, 403)
    assert not django_mail.outbox


@pytest.mark.django_db
def test_test_mail_goes_only_to_the_logged_in_admin(mail_data):
    d = mail_data
    admin = APIClient()
    admin.force_authenticate(d['admin'])
    response = admin.post('/api/timetable-mail/test/', {'faculty_id': str(d['two'].pk)}, format='json')
    assert response.status_code == 200
    assert len(django_mail.outbox) == 1 and django_mail.outbox[0].to == ['temp-admin@test.local']
    assert django_mail.outbox[0].subject.startswith('[TEST for Ms. Second Person]') and not Log.objects.exists()


@pytest.mark.django_db
def test_send_endpoint_and_status(mail_data):
    d = mail_data
    admin = APIClient()
    admin.force_authenticate(d['admin'])
    response = admin.post('/api/timetable-mail/send/', {'faculty_ids': [str(d['two'].pk)]}, format='json')
    assert response.status_code == 200 and response.json()['queued'] == 1
    assert [m.to[0] for m in django_mail.outbox] == ['two@bbdu.test']
    assert admin.post('/api/timetable-mail/send/', {'faculty_ids': []}, format='json').status_code == 400
    status = admin.get('/api/timetable-mail/status/').json()
    assert status['counts']['sent'] == 1 and status['rows'][0]['status'] == 'sent'
    assert admin.get('/api/timetable-mail/options/').json()['test_mode'] is True  # locmem backend
