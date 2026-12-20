import re
import zlib

from rest_framework.test import APIClient
import pytest

from accounts.models import Role, User
from academics.models import Section
from rooms.models import Room
from scheduling.models import ScheduleEntry, TemporarySchedulePlan
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401


def _post(user, rows, action='check'):
    client = APIClient()
    client.force_authenticate(user)
    return client, client.post('/api/training-schedules/', {'action': action, 'title': 'Technical training',
        'trainer': 'Learnovate', 'start_date': '2026-10-05', 'end_date': '2026-10-09', 'rows': rows}, format='json')


def _row(section, room, shift='MORNING'):
    return {'section': str(section.pk), 'room': str(room.pk), 'shift': shift}


@pytest.mark.django_db
def test_check_saves_nothing_publish_saves_and_pdf(temporary_data):
    d = temporary_data
    rows = [_row(d['section'], d['room'])]
    client, response = _post(d['admin'], rows)
    assert response.data['errors'] == [] and response.data['working_days'] == 5
    assert not TemporarySchedulePlan.objects.exists()
    client, response = _post(d['admin'], rows, 'publish')
    assert response.status_code == 201
    plan = TemporarySchedulePlan.objects.get()
    assert plan.status == 'PUBLISHED' and ScheduleEntry.objects.count() == 1
    listed = client.get('/api/training-schedules/').data['plans'][0]
    assert listed['rows'][0]['room'] == 'T-101' and listed['trainer'] == 'Learnovate'
    assert client.get(f'/api/training-schedules/{plan.pk}/pdf/').content.startswith(b'%PDF-')
    book = client.get(f'/api/training-schedules/{plan.pk}/timetables-pdf/')
    assert book.status_code == 200
    text = b''.join(zlib.decompress(part) for part in re.findall(rb'stream\n(.*?)\nendstream', book.content, re.S))
    assert b'LEARNOVATE TECHNICAL TRAINING' in text and b'ROOM NO - T-101' in text
    assert b'/TB/' in text  # the 09:00 regular class is outside the training hours
    # the published training now blocks the room for another batch
    other = Section.objects.create(program=d['program'], semester=d['semester'], year=1, name='B')
    assert _post(d['admin'], [_row(other, d['room'])], 'publish')[1].data['errors']


@pytest.mark.django_db
def test_lab_alias_and_double_room_are_rejected(temporary_data):
    d = temporary_data
    other = Section.objects.create(program=d['program'], semester=d['semester'], year=1, name='B')
    plain = Room.objects.create(code='506', building='Main', floor='5', capacity=10, room_type='CLASSROOM')
    lab = Room.objects.create(code='Lab506', building='Main', floor='5', capacity=60, room_type='LAB')
    response = _post(d['admin'], [_row(d['section'], plain), _row(other, lab)], 'publish')[1]
    assert response.data['errors'] and not TemporarySchedulePlan.objects.exists()
    d['entry'].room = lab
    d['entry'].save()
    response = _post(d['admin'], [_row(other, plain)])[1]
    assert not response.data['errors']  # regular class is 09:00, training starts at 10:00


@pytest.mark.django_db
def test_faculty_role_cannot_create(temporary_data):
    user = User.objects.create_user('f@test.local', 'pass', role=Role.FACULTY)
    assert _post(user, [_row(temporary_data['section'], temporary_data['room'])])[1].status_code == 403


def test_room_names_of_one_room_share_a_key():
    from scheduling.training_schedules import room_key
    assert room_key('Lab-4') == room_key('Lab4') and room_key('506') == room_key('Lab506') != room_key('Lab5')


@pytest.mark.django_db
def test_training_publish_mails_faculty_with_suspended_classes(temporary_data, mailoutbox, monkeypatch, django_capture_on_commit_callbacks):
    from scheduling.services import faculty_mail
    monkeypatch.setattr(faculty_mail, '_start', faculty_mail._deliver)
    d = temporary_data
    d['faculty'].email = 'trainer@test.local'
    d['faculty'].save()
    d['entry'].start_slot = d['slots'][1]  # 10:00, inside the morning shift
    d['entry'].save()
    client = APIClient()
    client.force_authenticate(d['admin'])
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post('/api/training-schedules/', {'action': 'publish', 'email_faculty': True,
            'title': 'Soft Skill', 'start_date': '2026-10-05', 'end_date': '2026-10-09',
            'rows': [_row(d['section'], d['room'])]}, format='json')
    assert response.data['emailing'] == 1
    note = mailoutbox[0]
    assert note.to == ['trainer@test.local'] and 'suspended' in note.body and 'Monday 10:00' in note.body
