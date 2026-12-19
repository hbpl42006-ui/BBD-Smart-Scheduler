from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, User
from academics.course_offering_reconciliation import (
    apply_plan, create_plan, decide_item, offering_reconciliation_report,
    preview_plan, rollback_plan,
)
from academics.models import (
    AcademicSession, Course, CourseOffering, CourseOfferingReconciliationItem,
    Section, SectionWeeklyOffPolicy, Semester,
)
from audit.models import AuditEvent
from common.models import TimeSlot, TimeSlotTemplate
from institutions.models import Department, Institution, Program
from rooms.models import Room
from scheduling.models import ScheduleEntry, Timetable, TimetableVersion


class CourseOfferingReconciliationTests(TestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name='Test University', code='TU')
        self.department = Department.objects.create(institution=self.institution, name='CSE', code='CSE')
        self.program = Program.objects.create(department=self.department, name='BTech', code='BT', duration_years=4)
        self.session = AcademicSession.objects.create(institution=self.institution, name='2026-27', start_date='2026-01-01', end_date='2026-12-31')
        self.semester = Semester.objects.create(session=self.session, name='Odd', number=5, type='ODD', start_date='2026-01-01', end_date='2026-12-31')
        self.section = Section.objects.create(program=self.program, semester=self.semester, year=3, name='CS 3E')
        self.creator = User.objects.create_user('creator@test.local', 'pass', role=Role.SUPER_ADMIN)
        self.approver = User.objects.create_user('approver@test.local', 'pass', role=Role.ACADEMIC_ADMIN)
        self.course = Course.objects.create(code='NCS4553', name='Networks Lab', short_code='NNL', credit=1)
        self.offering = CourseOffering.objects.create(
            semester=self.semester, section=self.section, course=self.course,
            weekly_periods=3, default_class_type=CourseOffering.ClassType.LECTURE,
        )
        self.evidence = {
            'legacy_workbook': {'file': 'live/course-offerings.xlsx', 'sheet': 'Course Offerings', 'row': 319, 'activity': 'Lecture', 'periods': 3},
            'official_timetable': {'file': 'Odd Sem TT Session (2026-27).xlsx', 'sheet': 'CS3E', 'course_list': 'NCS4553 listed as lab'},
            'cleaned_workbook': {'file': 'BBD_Course_Offerings_IMPORT_READY_Rooms_Synced_Fixed.xlsx', 'sheet': 'Course Offerings', 'row': 378, 'activity': 'PRACTICAL', 'periods': 2},
        }

    def make_plan(self):
        return create_plan(title='Odd Semester evidence reconciliation', actor=self.creator, items=[{
            'offering_id': str(self.offering.pk), 'action': 'DEACTIVATE',
            'rationale': 'Lecture row appears unsupported by authoritative and cleaned sources.',
            'evidence': self.evidence,
        }])

    def test_report_separates_over_and_under_scheduling_per_version(self):
        timetable = Timetable.objects.create(institution=self.institution, academic_session=self.session,
            semester=self.semester, department=self.department, title='T', created_by=self.creator)
        room = Room.objects.create(code='R1', building='Main', floor='1', capacity=60, room_type='CLASSROOM')
        template = TimeSlotTemplate.objects.create(name='T', institution=self.institution)
        slot = TimeSlot.objects.create(template=template, label='09-10', start_time='09:00', end_time='10:00', order=1)
        for number, count, block in ((6, 2, 2), (7, 1, 1)):
            version = TimetableVersion.objects.create(timetable=timetable, version_no=number, status='DRAFT', created_by=self.creator)
            for _ in range(count):
                ScheduleEntry.objects.create(version=version, section=self.section, course_offering=self.offering,
                    weekday=0, start_slot=slot, block_length=block, room=room)
        row = offering_reconciliation_report([self.section.pk])[0]
        self.assertEqual(row['schedule_status_by_version'][str(TimetableVersion.objects.get(version_no=6).pk)], 'OVER_SCHEDULED')
        self.assertEqual(row['schedule_status_by_version'][str(TimetableVersion.objects.get(version_no=7).pk)], 'UNDER_SCHEDULED')

    def test_apply_requires_each_independent_approval_and_never_changes_entries_or_off_day(self):
        other_course = Course.objects.create(code='CS301', name='Other course', short_code='OC', credit=3)
        CourseOffering.objects.create(semester=self.semester, section=self.section, course=other_course, weekly_periods=4)
        policy = SectionWeeklyOffPolicy.objects.create(section=self.section, academic_session=self.session,
            semester=self.semester, weekday=Section.Weekday.MONDAY)
        plan = self.make_plan()
        item = plan.items.get()
        proposal = preview_plan(plan)
        self.assertFalse(proposal['ready_to_apply'])
        self.assertEqual(proposal['section_period_totals'][0]['active_periods_before'], 7)
        self.assertEqual(proposal['section_period_totals'][0]['proposed_active_periods'], 4)
        with self.assertRaises(ValidationError):
            apply_plan(plan_id=plan.pk, actor=self.approver)
        with self.assertRaises(PermissionError):
            decide_item(item=item, actor=self.creator, decision=CourseOfferingReconciliationItem.Decision.APPROVED, note='same actor')
        decide_item(item=item, actor=self.approver, decision=CourseOfferingReconciliationItem.Decision.APPROVED, note='Reviewed sources')
        self.assertTrue(preview_plan(plan)['ready_to_apply'])
        plan = apply_plan(plan_id=plan.pk, actor=self.approver)
        self.offering.refresh_from_db(); policy.refresh_from_db()
        self.assertFalse(self.offering.active)
        self.assertEqual(self.offering.weekly_periods, 3)
        self.assertEqual(policy.weekday, Section.Weekday.MONDAY)
        self.assertEqual(ScheduleEntry.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.filter(event_type='COURSE_OFFERING_RECONCILIATION_APPLIED').count(), 1)
        rollback_plan(plan_id=plan.pk, actor=self.approver)
        self.offering.refresh_from_db()
        self.assertTrue(self.offering.active)
        self.assertEqual(AuditEvent.objects.filter(event_type='COURSE_OFFERING_RECONCILIATION_ROLLED_BACK').count(), 1)

    def test_deactivation_is_blocked_if_any_version_has_schedule_entries(self):
        timetable = Timetable.objects.create(institution=self.institution, academic_session=self.session,
            semester=self.semester, department=self.department, title='T', created_by=self.creator)
        version = TimetableVersion.objects.create(timetable=timetable, version_no=6, status='DRAFT', created_by=self.creator)
        template = TimeSlotTemplate.objects.create(name='T', institution=self.institution)
        slot = TimeSlot.objects.create(template=template, label='09-10', start_time='09:00', end_time='10:00', order=1)
        room = Room.objects.create(code='R1', building='Main', floor='1', capacity=60, room_type='CLASSROOM')
        ScheduleEntry.objects.create(version=version, section=self.section, course_offering=self.offering,
            weekday=0, start_slot=slot, block_length=1, room=room)
        plan = self.make_plan()
        item = plan.items.get()
        decide_item(item=item, actor=self.approver, decision=CourseOfferingReconciliationItem.Decision.APPROVED, note='reviewed')
        preview = preview_plan(plan)
        self.assertFalse(preview['ready_to_apply'])
        self.assertIn('SCHEDULED_ENTRIES_EXIST', [entry['code'] for entry in preview['blockers']])
        with self.assertRaises(ValidationError):
            apply_plan(plan_id=plan.pk, actor=self.approver)
        self.offering.refresh_from_db()
        self.assertTrue(self.offering.active)
        self.assertEqual(ScheduleEntry.objects.count(), 1)

    def test_api_exposes_read_only_report_and_approval_preview_routes(self):
        client = APIClient()
        client.force_authenticate(self.creator)
        report = client.get('/api/course-offering-reconciliation/report/')
        self.assertEqual(report.status_code, 200)
        self.assertTrue(report.data['read_only'])
        created = client.post('/api/course-offering-reconciliation/plans/', {
            'title': 'Review', 'items': [{'offering_id': str(self.offering.pk), 'action': 'DEACTIVATE',
                'rationale': 'Evidence review', 'evidence': self.evidence}],
        }, format='json')
        self.assertEqual(created.status_code, 201)
        preview = client.post(f"/api/course-offering-reconciliation/plans/{created.data['id']}/preview/")
        self.assertEqual(preview.status_code, 200)
        self.assertFalse(preview.data['ready_to_apply'])
