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


def add_tab(book, tab, cells, courses):
    """One class tab: day rows, the grid cells, and the course list (code, meta data, faculty name)."""
    sheet = book.create_sheet(tab)
    for row, day in enumerate(['Mon', 'Tue', 'Wed', 'Thu', 'Fri'], 7):
        sheet.cell(row, 2, day)
    sheet['C13'] = 'Codes'
    for row, (code, meta, name) in enumerate(courses, 14):
        sheet.cell(row, 3, code)
        sheet.cell(row, 7, meta)
        sheet.cell(row, 9, name)
    for address, value in cells.items():
        sheet[address] = value


def workbook(cells, tab='CS-1A', faculty='Trainer One'):
    book = openpyxl.Workbook()
    book.remove(book.active)
    add_tab(book, tab, cells, [('TMP101', 'L/TB/TO', faculty), ('TMP102', 'P/TB/TO', faculty)])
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
    d['faculty'].initials = 'XX'  # the initial the test cells use
    d['faculty'].save()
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
    # faculty comes from the sheet's Faculty Name, not from the initials in the cell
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
    second['I14'] = 'Someone Else'  # another teacher in the same room: a real room clash, not a combined class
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
    assert mailoutbox[1].to == ['trainer@test.local'] and len(mailoutbox[1].attachments) == 1  # his own timetable PDF
    assert mailoutbox[1].subject.startswith('Your Timetable: ')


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
        assert faculty_mail.queue(data['version'], data['admin']) == 0
    assert mailoutbox == []  # Free Person has no classes: skipped (and logged) unless "include faculty with no classes" is chosen
    from scheduling.models import FacultyTimetableMail
    assert FacultyTimetableMail.objects.get(faculty__name='Free Person').reason == 'No classes allotted'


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
        response = data['client'].post(url(body), {'email_faculty': True, 'faculty_ids': [str(other.pk)], 'include_empty': True}, format='json')
    assert response.status_code == 200 and response.data['emailing'] == 1
    assert mailoutbox[0].to == ['free@test.local']
    assert all('trainer@test.local' not in m.to for m in mailoutbox)  # the trainer was not picked

    mailoutbox.clear()
    body = data['client'].post(URL).data
    with django_capture_on_commit_callbacks(execute=True):
        response = data['client'].post(url(body), {'email_faculty': True}, format='json')  # no list = everyone
    assert response.data['emailing'] == 1  # Free Person has no classes, so by default gets no mail
    assert {m.to[0] for m in mailoutbox} == {'trainer@test.local'}


def two_sections(data, stale_name='Trainer One', sheet_name='Other Person'):
    """CS-1A and CS-1B both have a class Monday 09:00. In the sheet Trainer One teaches CS-1A only.

    The stored Course Offering of CS-1B is stale: it still names Trainer One."""
    from academics.models import Course, Section
    from faculty.models import Faculty
    section = Section.objects.create(program=data['program'], semester=data['semester'], year=1, name='CS-1B')
    course = Course.objects.create(code='TMP201', name='Second course', short_code='TB2', credit=3)
    offering = CourseOffering.objects.create(semester=data['semester'], section=section, course=course, weekly_periods=2,
                                             default_class_type='LECTURE', required_block_size=1)
    stale = Faculty.objects.get(name=stale_name)
    CourseOfferingFaculty.objects.create(course_offering=offering, faculty=stale)
    Room.objects.create(code='T-102', building='Main', floor='1', capacity=50, room_type='CLASSROOM')
    if sheet_name == 'Other Person':
        Faculty.objects.create(name='Other Person', employee_code='T-2', department=data['department'])
    book = openpyxl.Workbook()
    book.remove(book.active)
    add_tab(book, 'CS-1A', {'C7': 'L/TB/XX/T-101'}, [('TMP101', 'L/TB/TO', 'Trainer One')])
    add_tab(book, 'CS-1B', {'C7': 'L/TB2/XX/T-102'}, [('TMP201', 'L/TB2/XX', sheet_name)])
    out = io.BytesIO()
    book.save(out)
    data['serve'](out.getvalue())
    return offering


@pytest.mark.django_db
def test_stale_course_offering_is_reported_and_makes_no_fake_faculty_clash(data):
    offering = two_sections(data)
    body = data['client'].post(URL).data
    assert body['clashes'] == [], 'faculty must come from the sheet, not the stale offering'
    assert body['problems'] == [] and body['can_publish']
    assert body['mismatches'] == [{'section': 'CS-1B', 'subject': 'TMP201 Second course', 'database': ['Trainer One'],
                                   'sheet': 'Other Person', 'status': 'ok', 'can_apply': True}]
    draft = TimetableVersion.objects.get(pk=body['version_id'])
    assert ScheduleEntry.objects.get(version=draft, section__name='CS-1B').faculty_assignments.get().faculty.name == 'Other Person'


@pytest.mark.django_db
def test_a_real_clash_in_the_sheet_still_shows_with_subject_and_source(data):
    two_sections(data, sheet_name='Trainer One')  # the sheet itself puts Trainer One in both sections
    body = data['client'].post(URL).data
    assert len(body['clashes']) == 1 and body['clashes'][0]['name'] == 'Trainer One'
    classes = body['clashes'][0]['classes']
    assert {c['subject'] for c in classes} == {'TMP101 Base class', 'TMP201 Second course'}
    assert {c['faculty_source'] for c in classes} == {'Google Sheet'} and all(c['cell'] for c in classes)
    assert not body['can_publish']


@pytest.mark.django_db
def test_unknown_faculty_name_is_never_guessed(data):
    two_sections(data, sheet_name='Dr. Nobody Known')
    body = data['client'].post(URL).data
    assert body['clashes'] == []
    assert body['unmatched_faculty'] == [{'name': 'Dr. Nobody Known', 'classes': 1, 'cells': ['CS-1B!C7'], 'suggestion': ''}]
    assert ScheduleEntry.objects.get(version_id=body['version_id'], section__name='CS-1B').faculty_assignments.count() == 0
    assert body['mismatches'][0]['status'] == 'unknown'


@pytest.mark.django_db
def test_update_offering_faculty_previews_then_backs_up_and_applies_only_when_confirmed(data, monkeypatch):
    offering = two_sections(data)
    taken = []
    monkeypatch.setattr(sheet_sync, 'backup_database', lambda label: taken.append(label) or '/backups/copy.sqlite3')
    body = data['client'].post(URL).data
    url = f"{URL}{body['version_id']}/apply-offering-faculty/"
    preview = data['client'].post(url, {}, format='json').data
    assert preview['applied'] is False and preview['changes'] == [
        {'section': 'CS-1B', 'subject': 'TMP201 Second course', 'from': ['Trainer One'], 'to': ['Other Person']}]
    assert taken == [] and offering.faculties.get().faculty.name == 'Trainer One'
    done = data['client'].post(url, {'confirmed': True}, format='json').data
    assert done['applied'] and done['updated'] == 1 and done['backup'] == '/backups/copy.sqlite3' and taken
    assert [link.faculty.name for link in offering.faculties.all()] == ['Other Person']
    assert data['client'].post(f"{URL}{body['version_id']}/apply-offering-faculty/", {}, format='json').data['changes'] == []
    # the live timetable was not touched
    assert TimetableVersion.objects.get(pk=data['version'].pk).status == 'PUBLISHED'


@pytest.mark.django_db
@pytest.mark.parametrize('sheet_name, shown, external', [
    ('IBM (Industry Trainer)', 'IBM Industry Trainer (external trainer)', 'IBM Industry Trainer'),
    ('Dr. Nobody Known', '(unassigned, sheet says Dr. Nobody Known)', ''),
])
def test_update_preview_clears_stored_faculty_when_sheet_names_an_external_or_unknown_trainer(data, monkeypatch, sheet_name, shown, external):
    monkeypatch.setattr(sheet_sync, 'backup_database', lambda label: '/backups/copy.sqlite3')
    offering = two_sections(data, sheet_name=sheet_name)
    body = data['client'].post(URL).data
    url = f"{URL}{body['version_id']}/apply-offering-faculty/"
    assert data['client'].post(url, {}, format='json').data['changes'] == [
        {'section': 'CS-1B', 'subject': 'TMP201 Second course', 'from': ['Trainer One'], 'to': [shown]}]
    assert data['client'].post(url, {'confirmed': True}, format='json').data['updated'] == 1
    assert offering.faculties.count() == 0  # cleared, and nobody else was guessed
    offering.refresh_from_db()
    assert offering.external_trainer == external


@pytest.mark.django_db
def test_external_trainer_is_shown_but_has_no_workload_clash_or_email(data):
    from scheduling.serializers import ScheduleEntrySerializer
    from scheduling.services import faculty_mail
    two_sections(data, sheet_name='IBM')
    body = data['client'].post(URL).data
    assert body['external_trainers'] == [{'name': 'IBM Industry Trainer', 'classes': 1}]
    assert body['unmatched_faculty'] == [] and body['clashes'] == []
    entry = ScheduleEntry.objects.get(version_id=body['version_id'], section__name='CS-1B')
    assert entry.faculty_assignments.count() == 0 and entry.external_trainer == 'IBM Industry Trainer'
    assert ScheduleEntrySerializer(entry).data['external_trainer_name'] == 'IBM Industry Trainer'  # shown on the cell
    to_send, skipped = faculty_mail.timetable_mail.plan(TimetableVersion.objects.get(pk=body['version_id']))
    assert all('IBM' not in p.name for p, _, _ in to_send) and all('IBM' not in s['faculty'].name for s in skipped)  # no email, no Faculty record
    from faculty.models import Faculty
    assert not Faculty.objects.filter(name__icontains='IBM').exists()


@pytest.mark.django_db
def test_name_suggestion_only_for_the_same_person(data):
    from faculty.models import Faculty
    for name, code in (('Dr. Anjali Awasthi', 'S1'), ('Ms. Ayushi Verma', 'S2'), ('Mr. Saurabh Pandey', 'S3'),
                       ('Dr. Gazala Roohi Fatima', 'S4')):
        Faculty.objects.create(name=name, employee_code=code, department=data['department'])
    index = sheet_sync.FacultyIndex()
    assert index.suggest('Dr. Anjali Awasti') == 'Dr. Anjali Awasthi'
    assert index.suggest('Mr. Shaurbh Pandey') == 'Mr. Saurabh Pandey'
    assert index.suggest('Dr. Gazala Fatima') == 'Dr. Gazala Roohi Fatima'
    assert index.suggest('Ms. Abha Verma') == ''  # Abha and Ayushi are different people
    assert index.suggest('Dr. Gaurav Kant') == ''


@pytest.mark.django_db
def test_add_missing_faculty_dry_run_commit_and_twice(data, monkeypatch):
    from django.core.management import call_command
    from faculty.models import Faculty
    from institutions.models import Department
    Department.objects.create(institution=data['department'].institution, name='Computer Science & Engineering', code='CSE')
    monkeypatch.setattr(sheet_sync, 'backup_database', lambda label: '/backups/copy.sqlite3')
    monkeypatch.setattr('faculty.management.commands.add_missing_faculty.backup_database', lambda label: '/backups/copy.sqlite3')
    before = Faculty.objects.count()
    call_command('add_missing_faculty')
    assert Faculty.objects.count() == before  # a dry run changes nothing
    call_command('add_missing_faculty', '--commit')
    assert Faculty.objects.count() == before + 2
    call_command('add_missing_faculty', '--commit')
    assert Faculty.objects.count() == before + 2  # no duplicates
    added = Faculty.objects.get(employee_code='8874015355')
    assert (added.name, added.email, added.active, added.department.code) == ('Dr. Gaurav Kant', '', True, 'CSE')
    assert Faculty.objects.get(employee_code='7571864656').name == 'Ms. Abha Verma'


@pytest.mark.django_db
def test_sheet_publish_uses_the_same_change_notices(data, django_capture_on_commit_callbacks):
    """The Google Sheet Publish and the Versions page Publish share push.change_notices and the new diff."""
    from push.models import TimetableChangeNotice
    data['serve'](workbook({'D8': 'L/TB/XX/T-101'}))  # live has this class on Monday, first period
    body = data['client'].post(URL).data
    preview = data['client'].get(f"/api/versions/{body['version_id']}/change-preview/").json()
    assert preview['faculty_count'] == 1 and preview['faculty'][0]['changes'][0]['type'] == 'MOVED'
    with django_capture_on_commit_callbacks(execute=True):
        response = data['client'].post(f"{URL}{body['version_id']}/publish/", {'notify_faculty': False}, format='json')
    assert response.status_code == 200 and response.data['faculty_notified'] == 1
    notice = TimetableChangeNotice.objects.get()
    assert notice.push_status == 'skipped' and notice.push_detail and notice.changes[0]['type'] == 'MOVED'


def combined_sheet(data, second_cell='L/TB/XX/T-101', second_courses=(('TMP101', 'L/TB/TO', 'Trainer One'),)):
    """CS-1A and CS-1B: Trainer One teaches TMP101 to both on Monday at 09:00 (a combined class)."""
    other = Section.objects.create(program=data['program'], semester=data['semester'], year=1, name='CS-1B')
    CourseOffering.objects.create(semester=data['semester'], section=other, course=data['course'],
                                  weekly_periods=2, default_class_type='LECTURE', required_block_size=1)
    book = openpyxl.Workbook()
    book.remove(book.active)
    add_tab(book, 'CS-1A', {'C7': 'L/TB/XX/T-101'}, [('TMP101', 'L/TB/TO', 'Trainer One')])
    add_tab(book, 'CS-1B', {'C7': second_cell}, list(second_courses))
    out = io.BytesIO()
    book.save(out)
    data['serve'](out.getvalue())


@pytest.mark.django_db
def test_combined_class_is_allowed_and_counted_once(data, django_capture_on_commit_callbacks):
    from scheduling.faculty_book import build_faculty_book
    combined_sheet(data)
    body = data['client'].post(URL).data
    assert body['clashes'] == [] and body['problems'] == [] and body['can_publish']
    assert [(c['faculty'], c['sections']) for c in body['combined_classes']] == [('Trainer One', ['CS-1A', 'CS-1B'])]
    with django_capture_on_commit_callbacks(execute=True):
        assert data['client'].post(f"{URL}{body['version_id']}/publish/").status_code == 200
    draft = TimetableVersion.objects.get(pk=body['version_id'])
    info = {}
    build_faculty_book(Section.objects.all(), version=draft, info=info, only=[data['faculty'].pk])
    page = info['models'][data['faculty'].pk]
    monday = [item for cell in page['rows'][0]['cells'] for item in cell['items']]
    assert len(monday) == 1 and monday[0]['section'] == 'CS-1A, CS-1B' and monday[0]['combined']
    assert page['totals']['total'] == '1'  # one hour, not two
    report = data['client'].get('/api/reports/faculty-workload/', {'version': str(draft.pk), 'faculty': str(data['faculty'].pk)}).json()
    row = next(item for item in report if item['faculty_id'] == str(data['faculty'].pk))
    assert row['total_scheduled_periods'] == 1


@pytest.mark.django_db
def test_same_faculty_other_subject_same_slot_is_still_a_clash(data):
    """TMP101 in CS-1A and TMP102 (a different subject) in CS-1B at the same time: blocked."""
    combined_sheet(data, second_cell='P/TB/XX/T-101',
                   second_courses=(('TMP101', 'L/TB/TO', 'Trainer One'), ('TMP102', 'P/TB/TO', 'Trainer One')))
    other = Section.objects.get(name='CS-1B')
    second = __import__('academics.models', fromlist=['Course']).Course.objects.create(code='TMP102', name='Lab course', short_code='TL', credit=1)
    CourseOffering.objects.create(semester=data['semester'], section=other, course=second, weekly_periods=2,
                                  default_class_type='PRACTICAL', required_block_size=2)
    body = data['client'].post(URL).data
    kinds = {c['type'] for c in body['clashes']}
    assert 'faculty' in kinds and body['combined_classes'] == [] and not body['can_publish']


@pytest.mark.django_db
def test_initial_not_in_faculty_table_is_shown_and_nobody_is_picked(data):
    data['serve'](workbook({'C7': 'L/TB/ZQX/T-101'}))
    body = data['client'].post(URL).data
    assert [p['message'] for p in body['problems']] == ['initial not found: ZQX'] and not body['can_publish']
    assert body['unknown_initials'] == [{'initial': 'ZQX', 'cells': 1, 'examples': ['CS-1A!C7']}]
    entry = ScheduleEntry.objects.get(version_id=body['version_id'])
    assert entry.faculty_assignments.count() == 0  # the course list's faculty is NOT used for this cell


@pytest.mark.django_db
def test_known_initials_and_several_initials(data):
    from faculty.models import Faculty
    Faculty.objects.create(name='Second Teacher', employee_code='T-9', initials='ST', department=data['department'])
    data['serve'](workbook({'C7': 'L/TB/xx+ST/T-101', 'D7': 'L/TB/XX, QQ/T-101'}))
    body = data['client'].post(URL).data
    assert [p['message'] for p in body['problems']] == ['initial not found: QQ']


def test_combined_class_helper():
    from types import SimpleNamespace
    from scheduling.services import combined_classes
    def entry(section, course, slot='s1'):
        return SimpleNamespace(weekday=0, start_slot_id=slot, block_length=1, entry_type='LECTURE', section_id=section,
                               course_offering=SimpleNamespace(course_id=course))
    assert combined_classes.is_combined([entry('A', 'DC'), entry('B', 'DC')])
    assert not combined_classes.is_combined([entry('A', 'DC'), entry('B', 'OS')])      # different subjects
    assert not combined_classes.is_combined([entry('A', 'DC'), entry('A', 'DC')])      # same section twice
    assert [len(g) for g in combined_classes.group([entry('A', 'DC'), entry('B', 'DC'), entry('C', 'OS')])] == [2, 1]


@pytest.mark.django_db
def test_versions_page_validation_also_allows_a_combined_class(data):
    from scheduling.services.validation import validate_version
    combined_sheet(data)
    body = data['client'].post(URL).data
    kinds = {c['type'] for c in validate_version(TimetableVersion.objects.get(pk=body['version_id']))['conflicts']}
    assert not kinds & {'FACULTY_CLASH', 'ROOM_CLASH', 'SECTION_CLASH'}


@pytest.mark.django_db
def test_versions_page_validation_still_blocks_other_subject_same_slot(data):
    from academics.models import Course
    from scheduling.services.validation import validate_version
    combined_sheet(data, second_cell='P/TB/XX/T-101',
                   second_courses=(('TMP101', 'L/TB/TO', 'Trainer One'), ('TMP102', 'P/TB/TO', 'Trainer One')))
    second = Course.objects.create(code='TMP102', name='Lab course', short_code='TL', credit=1)
    CourseOffering.objects.create(semester=data['semester'], section=Section.objects.get(name='CS-1B'), course=second,
                                  weekly_periods=2, default_class_type='PRACTICAL', required_block_size=2)
    body = data['client'].post(URL).data
    kinds = {c['type'] for c in validate_version(TimetableVersion.objects.get(pk=body['version_id']))['conflicts']}
    assert 'FACULTY_CLASH' in kinds
