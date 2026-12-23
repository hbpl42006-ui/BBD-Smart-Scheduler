import pytest
from rest_framework.test import APIClient

from academics.models import Course, CourseOffering, Section
from accounts.models import Role, User
from faculty.models import Faculty
from scheduling import faculty_book
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, Timetable
from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401

URL = '/api/faculty-timetables/all-pdf/'


@pytest.fixture
def book(temporary_data, monkeypatch):
    d = temporary_data
    d['semester'].type = 'EVEN'
    d['semester'].save()
    Timetable.objects.filter(pk=d['version'].timetable_id).update(active=True)
    slots, room, dept = d['slots'], d['room'], d['department']
    practical = Faculty.objects.create(name='Ms. Alpha Practical', employee_code='T-2', department=dept)
    Faculty.objects.create(name='Dr. Zed Empty', employee_code='T-3', department=dept)
    shared = Faculty.objects.create(name='Mr. Shared', employee_code='T-4', department=dept)
    lab = CourseOffering.objects.create(semester=d['semester'], section=d['section'], default_class_type='PRACTICAL', weekly_periods=2,
                                        required_block_size=2, course=Course.objects.create(code='LAB1', name='Lab', short_code='LB', credit=1))
    entry = ScheduleEntry.objects.create(version=d['version'], section=d['section'], course_offering=lab, weekday=1,
                                         start_slot=slots[1], block_length=2, room=room, entry_type='PRACTICAL')
    ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=practical)
    other = Section.objects.create(program=d['program'], semester=d['semester'], year=1, name='B')
    second = CourseOffering.objects.create(semester=d['semester'], section=other, course=d['course'], weekly_periods=1)
    for section, offering, day, slot in ((d['section'], d['offering'], 2, slots[0]), (other, second, 3, slots[2])):
        row = ScheduleEntry.objects.create(version=d['version'], section=section, course_offering=offering, weekday=day,
                                           start_slot=slot, room=room)
        ScheduleEntryFaculty.objects.create(schedule_entry=row, faculty=shared)
    # a class that has no faculty at all (for example an external trainer's)
    ScheduleEntry.objects.create(version=d['version'], section=other, course_offering=second, weekday=4, start_slot=slots[3],
                                 room=room, external_trainer='IBM Industry Trainer')
    seen = []
    real = faculty_book._draw_page

    def spy(faculty, department, semester, slots_, entries, footer=''):
        commands = real(faculty, department, semester, slots_, entries, footer)
        seen.append((faculty.name, [c for c in commands if 'Total weekly hours' in c]))
        return commands

    monkeypatch.setattr(faculty_book, '_draw_page', spy)
    client = APIClient()
    client.force_authenticate(d['admin'])
    d.update(client=client, seen=seen)
    return d


def pages(content):
    return content.count(b'/Type /Page ')


@pytest.mark.django_db
def test_one_page_per_faculty_with_classes_in_alphabetical_order(book):
    response = book['client'].get(URL)
    assert response.status_code == 200 and response['Content-Type'] == 'application/pdf'
    assert response['Content-Disposition'] == 'attachment; filename="Faculty_Timetables_Live_v1.pdf"' and response['Cache-Control'] == 'no-store'
    assert response.content.startswith(b'%PDF') and pages(response.content) == 3
    assert [name for name, _ in book['seen']] == ['Ms. Alpha Practical', 'Mr. Shared', 'Trainer One']  # Dr. Zed Empty is skipped


@pytest.mark.django_db
def test_hours_split_merged_practical_and_shared_faculty(book):
    book['client'].get(URL)
    totals = {name: lines[0] for name, lines in book['seen']}
    assert 'Total weekly hours: 2   \\(Theory 0, Practical 2\\)' in totals['Ms. Alpha Practical']  # one 2-period block, counted once
    assert 'Total weekly hours: 2   \\(Theory 2, Practical 0\\)' in totals['Mr. Shared']  # two sections, different times
    assert 'Total weekly hours: 1   \\(Theory 1, Practical 0\\)' in totals['Trainer One']


@pytest.mark.django_db
def test_include_empty_adds_the_faculty_without_classes(book):
    response = book['client'].get(URL, {'include_empty': '1'})
    assert pages(response.content) == 4
    assert [name for name, _ in book['seen']][-1] == 'Dr. Zed Empty'


@pytest.mark.django_db
def test_a_class_without_faculty_does_not_crash_and_a_draft_can_be_requested(book):
    response = book['client'].get(URL, {'version': str(book['version'].pk)})
    assert response.status_code == 200 and pages(response.content) == 3
    assert book['client'].get(URL, {'version': '00000000-0000-0000-0000-000000000000'}).status_code == 404
    assert book['client'].get(URL, {'version': 'not-a-uuid'}).status_code == 404


@pytest.mark.django_db
def test_permissions(book):
    for role, status in ((Role.FACULTY, 403), (Role.READ_ONLY_VIEWER, 403), (Role.TIMETABLE_COORDINATOR, 200)):
        client = APIClient()
        client.force_authenticate(User.objects.create_user(f'{role}@x.com', 'pass-word-1', role=role))
        assert client.get(URL).status_code == status
    assert APIClient().get(URL).status_code == 401
