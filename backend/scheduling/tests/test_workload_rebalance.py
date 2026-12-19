import pytest
from types import SimpleNamespace

from academics.models import AcademicSession, Course, CourseOffering, Section, SectionWeeklyOffPolicy, Semester
from accounts.models import Role, User
from common.models import TimeSlot, TimeSlotTemplate
from faculty.models import CourseOfferingFaculty, Faculty, FacultyAvailability
from institutions.models import Department, Institution, Program
from rooms.models import Room
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, Timetable, TimetableVersion, WorkloadRebalancePlan
from scheduling.workload_rebalance import (
    analyze_workload_rebalance, apply_rebalance_plan, approve_rebalance_plan,
    create_rebalance_plan, rollback_rebalance_plan,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def data(db):
    admin = User.objects.create_user('workload-admin@test.local', 'pass', role=Role.SUPER_ADMIN)
    institution = Institution.objects.create(name='Workload Institute', code='WLI')
    department = Department.objects.create(institution=institution, name='Computing', code='COMP')
    program = Program.objects.create(department=department, name='BTech', code='BT', duration_years=4)
    session = AcademicSession.objects.create(institution=institution, name='2026', start_date='2026-01-01', end_date='2026-12-31')
    semester = Semester.objects.create(session=session, name='Semester 1', number=1, type='ODD', start_date='2026-01-01', end_date='2026-06-30')
    section = Section.objects.create(program=program, semester=semester, year=1, name='A', student_strength=30)
    course = Course.objects.create(code='WRK101', name='Workload Foundations', credit=3)
    offering = CourseOffering.objects.create(semester=semester, section=section, course=course, weekly_periods=2)
    faculty = Faculty.objects.create(name='Faculty One', employee_code='WRK-F1', department=department)
    room = Room.objects.create(code='WRK-R1', building='A', floor='1', capacity=30)
    template = TimeSlotTemplate.objects.create(name='Workload slots', institution=institution)
    slots = [TimeSlot.objects.create(template=template, label=f'S{i}', start_time=f'{i+9:02}:00', end_time=f'{i+10:02}:00', order=i) for i in range(5)]
    timetable = Timetable.objects.create(institution=institution, academic_session=session, semester=semester,
        department=department, title='Workload test', created_by=admin)
    version = TimetableVersion.objects.create(timetable=timetable, version_no=1, created_by=admin)
    return SimpleNamespace(admin=admin, institution=institution, department=department, semester=semester,
        section=section, course=course, offering=offering, faculty=faculty, room=room, slots=slots,
        timetable=timetable, version=version)


def test_report_uses_actual_available_slots_not_historical_workload_caps(data):
    data.offering.weekly_periods = 22
    data.offering.save()
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=data.faculty)
    report = analyze_workload_rebalance(data.version, {'mode': 'REBUILD_UNLOCKED', 'section_ids': [str(data.section.pk)]})
    row = next(item for item in report['faculty'] if item['faculty_id'] == str(data.faculty.pk))
    assert row['weekly_periods'] == 22
    assert row['effective_weekly_capacity'] == 25
    assert row['overloaded_periods'] == 0
    assert row['configured_max_weekly_periods'] == 16
    assert row['weekly_policy_overage'] == 6
    assert 'remains unchanged' in report['summary']['weekly_policy_note']
    assert row['max_daily_minutes'] == 300
    assert row['max_consecutive_minutes'] == 180
    assert row['daily_limit_enforced'] is True
    assert row['consecutive_limit_enforced'] is True


def test_read_only_analysis_suggests_only_same_course_qualified_faculty(data):
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=data.faculty)
    peer = Faculty.objects.create(name='Qualified peer', employee_code='F2', department=data.faculty.department)
    peer_offer = CourseOffering.objects.create(semester=data.offering.semester, section=data.section,
                                               course=data.offering.course, weekly_periods=1)
    CourseOfferingFaculty.objects.create(course_offering=peer_offer, faculty=peer)
    data.offering.weekly_periods = 21
    data.offering.save()
    before = list(CourseOfferingFaculty.objects.order_by('pk').values_list('pk', 'faculty_id'))
    report = analyze_workload_rebalance(data.version, {'mode': 'REBUILD_UNLOCKED', 'section_ids': [str(data.section.pk)]})
    assert all(move['to_faculty_id'] == str(peer.pk)
               for scenario in report['scenarios'] for move in scenario['changes'])
    assert list(CourseOfferingFaculty.objects.order_by('pk').values_list('pk', 'faculty_id')) == before


def test_candidate_screens_respect_practical_block_availability_and_section_off(data):
    data.offering.default_class_type = CourseOffering.ClassType.PRACTICAL
    data.offering.required_block_size = 2
    data.offering.weekly_periods = 21
    data.offering.save()
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=data.faculty)
    peer = Faculty.objects.create(name='Qualified peer', employee_code='F3', department=data.faculty.department)
    peer_offer = CourseOffering.objects.create(semester=data.offering.semester, section=data.section,
                                               course=data.offering.course, weekly_periods=1)
    CourseOfferingFaculty.objects.create(course_offering=peer_offer, faculty=peer)
    SectionWeeklyOffPolicy.objects.create(section=data.section, academic_session=data.version.timetable.academic_session,
        semester=data.version.timetable.semester, policy_type=SectionWeeklyOffPolicy.PolicyType.WEEKLY_OFF,
        weekday=0)
    FacultyAvailability.objects.create(faculty=peer, weekday=1, time_slot=data.slots[1], is_available=False)
    FacultyAvailability.objects.create(faculty=peer, weekday=1, time_slot=data.slots[2], is_available=False)
    report = analyze_workload_rebalance(data.version, {'mode': 'REBUILD_UNLOCKED', 'section_ids': [str(data.section.pk)]})
    assert all(move['available_block_occurrences'] > 0
               for scenario in report['scenarios'] for move in scenario['changes'])
    assert all(move['block_size'] == 2 for scenario in report['scenarios'] for move in scenario['changes'])


def test_locked_offering_is_not_proposed_and_team_faculty_mappings_are_retained(data):
    data.offering.weekly_periods = 20
    data.offering.save()
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=data.faculty, role='PRIMARY')
    assistant = Faculty.objects.create(name='Team assistant', employee_code='F4', department=data.faculty.department)
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=assistant, role='ASSISTANT')
    entry = ScheduleEntry.objects.create(version=data.version, section=data.section,
        course_offering=data.offering, weekday=0, start_slot=data.slots[0], room=data.room, locked=True)
    ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=data.faculty, role='PRIMARY')
    report = analyze_workload_rebalance(data.version, {'mode': 'REBUILD_UNLOCKED', 'section_ids': [str(data.section.pk)]})
    assert all(move['course_offering_id'] != str(data.offering.pk)
               for scenario in report['scenarios'] for move in scenario['changes'])
    assert CourseOfferingFaculty.objects.filter(course_offering=data.offering).count() == 2


def test_plan_analysis_is_persisted_as_draft_without_changing_mappings(data):
    CourseOfferingFaculty.objects.create(course_offering=data.offering, faculty=data.faculty)
    before = list(CourseOfferingFaculty.objects.order_by('pk').values_list('pk', 'faculty_id'))
    plan = create_rebalance_plan(data.version, {'mode': 'REBUILD_UNLOCKED', 'section_ids': [str(data.section.pk)]}, data.admin)
    assert plan.status == WorkloadRebalancePlan.Status.DRAFT
    assert len(plan.scenarios) == 3
    assert list(CourseOfferingFaculty.objects.order_by('pk').values_list('pk', 'faculty_id')) == before
    assert ScheduleEntry.objects.filter(version=data.version).count() == 0


def test_approved_team_taught_mapping_can_be_applied_and_rolled_back(data):
    source = Faculty.objects.create(name='Source lecturer', employee_code='WRK-SRC', department=data.department)
    co_teacher = Faculty.objects.create(name='Co-teacher', employee_code='WRK-CO', department=data.department)
    recipient = Faculty.objects.create(name='Qualified recipient', employee_code='WRK-TO', department=data.department)
    source_mapping = CourseOfferingFaculty.objects.create(
        course_offering=data.offering, faculty=source, role='PRIMARY', priority=1)
    co_mapping = CourseOfferingFaculty.objects.create(
        course_offering=data.offering, faculty=co_teacher, role='ASSISTANT', priority=2)
    peer_offering = CourseOffering.objects.create(
        semester=data.semester, section=data.section, course=data.course, weekly_periods=1)
    CourseOfferingFaculty.objects.create(course_offering=peer_offering, faculty=recipient)
    snapshot = list(CourseOfferingFaculty.objects.filter(course_offering=data.offering).order_by('priority', 'pk'))
    plan = WorkloadRebalancePlan.objects.create(
        timetable=data.timetable, source_version=data.version, created_by=data.admin,
        input_config={'mode': 'FILL_GAPS'},
        before_snapshot=[{'id': str(row.pk), 'course_offering_id': str(row.course_offering_id),
                          'faculty_id': str(row.faculty_id), 'role': row.role, 'priority': row.priority}
                         for row in snapshot],
        scenarios=[{'id': 'TEST_TEAM_MOVE', 'changes': [{
            'course_offering_id': str(data.offering.pk), 'from_faculty_id': str(source.pk),
            'to_faculty_id': str(recipient.pk), 'role': 'PRIMARY',
        }]}],
    )

    approve_rebalance_plan(plan.pk, 'TEST_TEAM_MOVE', data.admin)
    applied = apply_rebalance_plan(plan.pk, data.admin)
    assert applied.status == WorkloadRebalancePlan.Status.APPLIED
    assert CourseOfferingFaculty.objects.filter(course_offering=data.offering).count() == 2
    assert set(CourseOfferingFaculty.objects.filter(course_offering=data.offering)
               .values_list('faculty_id', flat=True)) == {recipient.pk, co_teacher.pk}
    assert len(applied.after_snapshot) == 2

    rolled_back = rollback_rebalance_plan(plan.pk, data.admin)
    assert rolled_back.status == WorkloadRebalancePlan.Status.ROLLED_BACK
    restored = list(CourseOfferingFaculty.objects.filter(course_offering=data.offering)
                    .order_by('priority', 'pk'))
    assert len(restored) == 2
    assert {(row.pk, row.faculty_id, row.role, row.priority) for row in restored} == {
        (source_mapping.pk, source.pk, 'PRIMARY', 1),
        (co_mapping.pk, co_teacher.pk, 'ASSISTANT', 2),
    }
