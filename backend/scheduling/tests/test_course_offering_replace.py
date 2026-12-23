from scheduling.tests.test_temporary_schedules import temporary_data  # noqa: F401  (shared fixture)
import pytest

from academics.models import Course, CourseOffering
from common.course_offering_import import parse, replace_semester
from faculty.models import CourseOfferingFaculty, Faculty
from scheduling.models import ScheduleEntry


def row(section='A', code='TMP101', employee='T-1', periods=2):
    return {'Session': '2026-27', 'Semester': 'Odd', 'Course Code': code, 'Section': section, 'Weekly Periods': periods,
            'Employee Code': employee, 'Room No.': None, 'Class Type': 'LECTURE', 'Block Size': 1,
            'Room Type': 'CLASSROOM\n', 'Active': 'Yes', 'Faculty Role': 'PRIMARY', 'Priority': 1,
            'Faculty Name (reference only, delete before import)': 'Someone Else', 'Remark (reference only)': 'x'}


@pytest.mark.django_db
def test_replace_swaps_faculty_by_employee_code_and_removes_old_offerings(temporary_data):
    d = temporary_data
    stale = Faculty.objects.create(name='Stale Person', employee_code='T-9', department=d['department'])
    CourseOfferingFaculty.objects.create(course_offering=d['offering'], faculty=stale)
    unused = CourseOffering.objects.create(semester=d['semester'], section=d['section'], default_class_type='LECTURE',
                                           course=Course.objects.create(code='OLD1', name='Old', short_code='O1', credit=1), weekly_periods=1)
    in_use = CourseOffering.objects.create(semester=d['semester'], section=d['section'], default_class_type='LECTURE',
                                           course=Course.objects.create(code='OLD2', name='Old used', short_code='O2', credit=1), weekly_periods=1)
    ScheduleEntry.objects.create(version=d['version'], section=d['section'], course_offering=in_use, weekday=1,
                                 start_slot=d['slots'][1], room=d['room'])
    result, prepared = parse([row()])
    assert result['invalid'] == 0
    counts = replace_semester(prepared)
    assert [link.faculty.employee_code for link in d['offering'].faculties.all()] == ['T-1']  # the old link is gone, no initials involved
    assert not CourseOffering.objects.filter(pk=unused.pk).exists()
    assert CourseOffering.objects.filter(pk=in_use.pk).exists()  # a timetable still uses it, so it is kept and reported
    assert counts['offerings_deleted'] == 1 and counts['offerings_kept_in_use'] == ['A OLD2']


@pytest.mark.django_db
def test_blank_employee_code_imports_unassigned_and_never_guesses(temporary_data):
    d = temporary_data
    CourseOfferingFaculty.objects.create(course_offering=d['offering'], faculty=d['faculty'])
    result, prepared = parse([row(employee='')])
    assert result['warnings'] == 1 and result['invalid'] == 0
    replace_semester(prepared)
    assert d['offering'].faculties.count() == 0
