import io

import openpyxl
import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from academics.models import CourseOffering, Section
from faculty.models import CourseOfferingFaculty
from rooms.models import Room
from scheduling.models import ScheduleEntry, TimetableSourceReservation, TimetableVersion
from scheduling.services import sheet_sync
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

URL = '/api/timetable/sync-sheet/'


def workbook(cells, tab='CS-1A'):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = tab
    for row, day in enumerate(['Mon', 'Tue', 'Wed', 'Thu', 'Fri'], 7):
        sheet.cell(row, 2, day)
    sheet['C13'] = 'Codes'
    sheet['C14'], sheet['G14'] = 'TMP101', 'L/TB/TO'
    sheet['C15'], sheet['G15'] = 'TMP102', 'P/TB/TO'
    for address, value in cells.items():
        sheet[address] = value
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture
def data(temporary_data, settings, monkeypatch):
    d = temporary_data
    settings.GOOGLE_SHEET_ID = 'x' * 30
    d['semester'].type = 'EVEN'
    d['semester'].save()
    d['section'].name = 'CS-1A'
    d['section'].save()
    from scheduling.models import Timetable
    Timetable.objects.filter(pk=d['version'].timetable_id).update(active=True)
    CourseOfferingFaculty.objects.create(course_offering=d['offering'], faculty=d['faculty'])
    client = APIClient()
    client.force_authenticate(d['admin'])
    d['client'] = client
    d['serve'] = lambda content: monkeypatch.setattr(sheet_sync, 'download_workbook', lambda: content)
    return d


@pytest.mark.django_db
def test_sync_makes_a_draft_reports_diff_and_publish_is_separate(data):
    data['serve'](workbook({'C7': 'L/TB/XX/T-101', 'D8': 'LIB'}))
    body = data['client'].post(URL).data
    assert body['problems'] == [] and body['clashes'] == [] and body['can_publish']
    assert body['diff'] == {'unchanged': 1, 'room_changed': 0, 'removed': 0, 'added': 1,
                            'sections_changed': ['CS-1A']}
    draft = TimetableVersion.objects.get(pk=body['version_id'])
    live = TimetableVersion.objects.get(pk=data['version'].pk)
    assert draft.status == 'DRAFT' and live.status == 'PUBLISHED' and live.entries.count() == 1
    # faculty comes from the offering, not from the initials in the cell
    assert ScheduleEntry.objects.get(version=draft).faculty_assignments.get().faculty == data['faculty']
    assert TimetableSourceReservation.objects.get(version=draft).source_cell == 'D8'
    assert data['client'].post(f"{URL}{draft.pk}/publish/").status_code == 200
    live.refresh_from_db()
    draft.refresh_from_db()
    assert draft.status == 'PUBLISHED' and live.status == 'ARCHIVED'


@pytest.mark.django_db
def test_problems_and_clashes_name_the_cell_and_block_publish(data):
    Room.objects.create(code='506', building='M', floor='5', capacity=60, room_type='CLASSROOM')
    Room.objects.create(code='Lab506', building='M', floor='5', capacity=60, room_type='LAB')
    other = Section.objects.create(program=data['program'], semester=data['semester'], year=1, name='CS-1B')
    CourseOffering.objects.create(semester=data['semester'], section=other, course=data['course'],
        weekly_periods=2, default_class_type='LECTURE', required_block_size=1)
    content = workbook({'C7': 'L/TB/XX/506', 'D7': 'L/NOPE/XX/T-101', 'E7': 'L/TB/XX/999'})
    book = openpyxl.load_workbook(io.BytesIO(content))
    second = book.copy_worksheet(book['CS-1A'])
    second.title = 'CS-1B'
    second['C7'] = 'L/TB/XX/Lab506'
    second['D7'] = second['E7'] = None
    out = io.BytesIO()
    book.save(out)
    data['serve'](out.getvalue())
    body = data['client'].post(URL).data
    assert {(p['sheet'], p['cell']) for p in body['problems']} == {('CS-1A', 'D7'), ('CS-1A', 'E7')}
    room = [c for c in body['clashes'] if c['type'] == 'room']
    assert {x['cell'] for x in room[0]['classes']} == {'CS-1A!C7', 'CS-1B!C7'}
    response = data['client'].post(f"{URL}{body['version_id']}/publish/")
    assert response.status_code == 400 and not body['can_publish']


@pytest.mark.django_db
def test_private_sheet_and_permissions(data, monkeypatch):
    class Page(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(sheet_sync.urllib.request, 'urlopen', lambda *a, **k: Page(b'<html>Sign in</html>'))
    response = data['client'].post(URL)
    assert response.status_code == 400 and 'private' in response.data['detail']
    assert TimetableVersion.objects.count() == 1
    client = APIClient()
    client.force_authenticate(User.objects.create_user('c@test.local', 'p', role=Role.TIMETABLE_COORDINATOR))
    assert client.post(URL).status_code == 403


def test_year_four_without_room_is_online_and_practical_uses_its_own_code():
    book = openpyxl.load_workbook(io.BytesIO(workbook({'C7': 'L/TB/XX', 'E7': 'P/TB/XX/L1'}, tab='CS-4A')))
    entries, _, read = sheet_sync.parse_workbook(book, {'CS 4A': 4})
    lecture, lab = entries
    assert read == {'CS 4A'} and lecture['delivery_mode'] == 'ONLINE' and lecture['room_code'] is None
    assert (lab['course_code'], lab['block_length'], lab['delivery_mode']) == ('TMP102', 2, 'OFFLINE')


@pytest.mark.django_db
def test_faculty_email_only_when_asked(data, mailoutbox, monkeypatch, django_capture_on_commit_callbacks):
    from scheduling.services import faculty_mail
    monkeypatch.setattr(faculty_mail, '_start', faculty_mail._deliver)
    data['faculty'].email = 'trainer@test.local'
    data['faculty'].save()
    data['serve'](workbook({'C7': 'L/TB/XX/T-101'}))
    body = data['client'].post(URL).data
    assert body['faculty_to_email'] == 1
    assert data['client'].post(f"{URL}{body['version_id']}/test-email/").status_code == 200
    assert mailoutbox[0].to == [data['admin'].email]
    with django_capture_on_commit_callbacks(execute=True):
        response = data['client'].post(f"{URL}{body['version_id']}/publish/", {'email_faculty': True}, format='json')
    assert response.data['emailing'] == 1
    assert mailoutbox[1].to == ['trainer@test.local'] and 'CS-1A' in mailoutbox[1].body


@pytest.mark.django_db
def test_publish_without_the_box_sends_nothing(data, mailoutbox, django_capture_on_commit_callbacks):
    data['serve'](workbook({'C7': 'L/TB/XX/T-101'}))
    body = data['client'].post(URL).data
    with django_capture_on_commit_callbacks(execute=True):
        assert data['client'].post(f"{URL}{body['version_id']}/publish/").status_code == 200
    assert mailoutbox == []


@pytest.mark.django_db
def test_every_faculty_is_mailed_and_publisher_gets_a_report(data, mailoutbox, settings, django_capture_on_commit_callbacks, monkeypatch):
    from faculty.models import Faculty
    from scheduling.services import faculty_mail
    monkeypatch.setattr(faculty_mail, '_start', faculty_mail._deliver)
    Faculty.objects.create(name='Free Person', employee_code='F-2', department=data['department'], email='free@test.local')
    assert not faculty_mail.automatic()
    settings.FACULTY_PUBLISH_EMAIL = True
    assert faculty_mail.automatic()
    with django_capture_on_commit_callbacks(execute=True):
        assert faculty_mail.queue(data['version'], data['admin']) == 1
    note, report = mailoutbox
    assert note.to == ['free@test.local'] and 'No class is assigned' in note.body
    assert report.to == [data['admin'].email] and 'Trainer One' in report.body


@pytest.mark.django_db
def test_publish_mails_only_the_chosen_faculty(data, mailoutbox, monkeypatch, django_capture_on_commit_callbacks):
    from faculty.models import Faculty
    from scheduling.services import faculty_mail
    monkeypatch.setattr(faculty_mail, '_start', faculty_mail._deliver)
    data['faculty'].email = 'trainer@test.local'
    data['faculty'].save()
    other = Faculty.objects.create(name='Free Person', employee_code='F-2', department=data['department'], email='free@test.local')
    data['serve'](workbook({'C7': 'L/TB/XX/T-101'}))
    url = lambda body: f"{URL}{body['version_id']}/publish/"

    body = data['client'].post(URL).data
    response = data['client'].post(url(body), {'email_faculty': True, 'faculty_ids': []}, format='json')
    assert response.status_code == 400 and 'at least one' in response.data['detail']
    assert mailoutbox == []

    with django_capture_on_commit_callbacks(execute=True):
        response = data['client'].post(url(body), {'email_faculty': True, 'faculty_ids': [str(other.pk)]}, format='json')
    assert response.status_code == 200 and response.data['emailing'] == 1
    assert mailoutbox[0].to == ['free@test.local']
    assert all('trainer@test.local' not in m.to for m in mailoutbox)  # the trainer was not picked

    mailoutbox.clear()
    body = data['client'].post(URL).data
    with django_capture_on_commit_callbacks(execute=True):
        response = data['client'].post(url(body), {'email_faculty': True}, format='json')  # no list = everyone
    assert response.data['emailing'] == 2
    assert {m.to[0] for m in mailoutbox} >= {'trainer@test.local', 'free@test.local'}
