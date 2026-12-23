"""The PDFs must show the faculty stored on the class rows of the version they export, and say which version it is."""
import pytest
from rest_framework.test import APIClient

from academics.models import CourseOffering
from faculty.models import CourseOfferingFaculty, Faculty
from scheduling import faculty_book, timetable_book
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, Timetable, TimetableVersion
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

SECTION_URL = '/api/section-timetables/all-pdf/'
FACULTY_URL = '/api/faculty-timetables/all-pdf/'


@pytest.fixture
def two_versions(temporary_data, monkeypatch):
    d = temporary_data
    d['semester'].type = 'EVEN'
    d['semester'].save()
    Timetable.objects.filter(pk=d['version'].timetable_id).update(active=True)
    a_person = d['faculty']
    a_person.initials = 'AAA'
    a_person.save()
    b_person = Faculty.objects.create(name='Ms. Other Person', employee_code='T-2', initials='BBB', department=d['department'])
    stale = Faculty.objects.create(name='Mr. Stale Offering', employee_code='T-3', initials='SSS', department=d['department'])
    CourseOfferingFaculty.objects.create(course_offering=d['offering'], faculty=stale)  # the Course Offering says someone else
    ScheduleEntryFaculty.objects.filter(schedule_entry__version=d['version']).update(faculty=a_person)
    draft = TimetableVersion.objects.create(timetable=d['version'].timetable, version_no=2, status='DRAFT', created_by=d['admin'])
    row = ScheduleEntry.objects.create(version=draft, section=d['section'], course_offering=d['offering'], weekday=0,
                                       start_slot=d['slots'][0], room=d['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=row, faculty=b_person)
    pages = []
    for module in (timetable_book, faculty_book):
        real = module._draw_page

        def spy(*args, _real=real, **kwargs):
            commands = _real(*args, **kwargs)
            pages.append(' '.join(commands))
            return commands

        monkeypatch.setattr(module, '_draw_page', spy)
    client = APIClient()
    client.force_authenticate(d['admin'])
    d.update(client=client, pages=pages)
    return d


def text(d):
    """Everything drawn by the last request."""
    out = ' '.join(d['pages'])
    d['pages'].clear()
    return out


@pytest.mark.django_db
def test_each_version_shows_its_own_faculty_and_never_the_course_offering(two_versions):
    d = two_versions
    live = d['client'].get(SECTION_URL)
    assert live['Content-Disposition'] == 'attachment; filename="Timetables_Live_v1.pdf"' and live['Cache-Control'] == 'no-store'
    shown = text(d)
    assert 'AAA' in shown and 'Trainer One' in shown and 'Live v1' in shown
    assert 'BBB' not in shown and 'Other Person' not in shown
    assert 'SSS' not in shown and 'Stale Offering' not in shown  # not even in the course table at the bottom

    draft = d['client'].get(SECTION_URL, {'source': 'draft'})
    assert draft['Content-Disposition'] == 'attachment; filename="Timetables_Draft_v2.pdf"'
    shown = text(d)
    assert 'BBB' in shown and 'Other Person' in shown and 'Draft v2 \\(not published\\)' in shown
    assert 'AAA' not in shown and 'Trainer One' not in shown and 'SSS' not in shown and 'Stale Offering' not in shown

    explicit = d['client'].get(SECTION_URL, {'version': str(d['version'].pk)})
    assert explicit['Content-Disposition'].endswith('Timetables_Live_v1.pdf"')
    assert 'AAA' in text(d)


@pytest.mark.django_db
def test_faculty_book_follows_the_same_choice(two_versions):
    d = two_versions
    assert d['client'].get(FACULTY_URL)['Content-Disposition'] == 'attachment; filename="Faculty_Timetables_Live_v1.pdf"'
    shown = text(d)
    assert 'Trainer One' in shown and 'Other Person' not in shown and 'Live v1' in shown
    draft = d['client'].get(FACULTY_URL, {'source': 'draft'})
    assert draft['Content-Disposition'] == 'attachment; filename="Faculty_Timetables_Draft_v2.pdf"'
    shown = text(d)
    assert 'Other Person' in shown and 'Trainer One' not in shown and 'Draft v2' in shown


@pytest.mark.django_db
def test_unknown_choices_and_missing_draft_give_a_clear_error(two_versions):
    d = two_versions
    assert d['client'].get(SECTION_URL, {'source': 'weird'}).status_code == 404
    assert d['client'].get(SECTION_URL, {'version': 'not-a-uuid'}).status_code == 404
    TimetableVersion.objects.filter(status='DRAFT').delete()
    response = d['client'].get(SECTION_URL, {'source': 'draft'})
    assert response.status_code == 404 and 'no draft' in response.json()['detail']


@pytest.mark.django_db
def test_external_trainer_on_the_class_row_is_in_the_pdf(two_versions):
    d = two_versions
    ScheduleEntry.objects.filter(version__status='DRAFT').update(external_trainer='IBM Industry Trainer')
    d['client'].get(SECTION_URL, {'source': 'draft'})
    assert 'IBM' in text(d)
