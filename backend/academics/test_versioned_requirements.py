from django.core.exceptions import ValidationError
from django.test import TestCase
from datetime import time

from accounts.models import Role, User
from academics.models import (AcademicSession, Course, CourseOffering, Section,
    Semester, TimetableRequirementApprovalEvent, TimetableRequirementChangeItem,
    TimetableSectionMappingReview)
from academics.versioned_requirements import (approved_section_mappings,
    create_requirement_plan, decide_requirement_item, decide_section_mapping,
    get_effective_requirements, propose_section_mapping,
    stale_approved_section_mappings)
from institutions.models import Department, Institution, Program
from faculty.models import CourseOfferingFaculty, Faculty
from scheduling.models import Timetable, TimetableVersion
from scheduling.models import ScheduleEntry
from common.models import TimeSlot, TimeSlotTemplate


class VersionedRequirementTests(TestCase):
    def setUp(self):
        self.institution = Institution.objects.create(name='Test University', code='TVR')
        self.department = Department.objects.create(institution=self.institution, name='CSE', code='CSE')
        self.program = Program.objects.create(department=self.department, name='BTech', code='BTECH-CSE', duration_years=4)
        self.session = AcademicSession.objects.create(institution=self.institution, name='2026-27', start_date='2026-01-01', end_date='2026-12-31')
        self.semester = Semester.objects.create(session=self.session, name='Odd Semester', number=1, type='ODD', start_date='2026-01-01', end_date='2026-12-31')
        self.section = Section.objects.create(program=self.program, semester=self.semester, year=2, name='CSAI 2C (LE)')
        self.creator = User.objects.create_user('planner@test.local', 'pass', role=Role.ACADEMIC_ADMIN)
        self.reviewer = User.objects.create_user('reviewer@test.local', 'pass', role=Role.SUPER_ADMIN)
        self.editor = User.objects.create_user('editor@test.local', 'pass', role=Role.TIMETABLE_COORDINATOR)
        self.course = Course.objects.create(code='NCS4353', name='Programming Lab', short_code='PL', credit=1)
        self.offering = CourseOffering.objects.create(semester=self.semester, section=self.section,
            course=self.course, weekly_periods=3, default_class_type='LECTURE', required_block_size=1)
        self.timetable = Timetable.objects.create(institution=self.institution, academic_session=self.session,
            semester=self.semester, department=self.department, title='Odd', created_by=self.creator)
        self.v4 = TimetableVersion.objects.create(timetable=self.timetable, version_no=4,
            status=TimetableVersion.Status.PUBLISHED, created_by=self.creator)
        self.v5 = TimetableVersion.objects.create(timetable=self.timetable, version_no=5,
            status=TimetableVersion.Status.DRAFT, created_by=self.creator)

    def make_plan(self):
        return create_requirement_plan(version_id=self.v5.pk, title='Official source reconciliation',
            actor=self.creator, items=[{'offering_id': str(self.offering.pk),
                'change_type': TimetableRequirementChangeItem.ChangeType.SET_WEEKLY_PERIODS,
                'proposed_weekly_periods': 2, 'justification': 'Official timetable shows two periods.',
                'source_evidence': {'workbook_sha256': 'a' * 64, 'worksheet': 'CSE(AI)2C', 'cells': ['D7', 'E7']}}])

    def test_pending_and_rejected_proposals_do_not_change_effective_requirement(self):
        plan = self.make_plan()
        rows = get_effective_requirements(self.v5.pk)['requirements']
        self.assertEqual(rows[0]['effective_weekly_periods'], 3)
        item = plan.items.get()
        decide_requirement_item(item_id=item.pk, actor=self.reviewer, action='REJECT', note='Source needs confirmation.')
        self.assertEqual(get_effective_requirements(self.v5.pk)['requirements'][0]['effective_weekly_periods'], 3)

    def test_approved_requirement_is_version_scoped_and_master_is_immutable(self):
        plan = self.make_plan()
        item = plan.items.get()
        decide_requirement_item(item_id=item.pk, actor=self.reviewer, action='APPROVE', note='Verified against source cells.')
        self.offering.refresh_from_db()
        self.assertEqual(self.offering.weekly_periods, 3)
        self.assertEqual(get_effective_requirements(self.v5.pk)['requirements'][0]['effective_weekly_periods'], 2)
        self.assertEqual(get_effective_requirements(self.v4.pk)['requirements'][0]['effective_weekly_periods'], 3)
        self.assertEqual(TimetableRequirementApprovalEvent.objects.filter(requirement_item=item, action='APPROVE').count(), 1)

    def test_solver_preflight_and_full_validation_receive_same_effective_periods(self):
        faculty = Faculty.objects.create(name='Prof A', employee_code='T-1', department=self.department)
        CourseOfferingFaculty.objects.create(course_offering=self.offering, faculty=faculty)
        plan = self.make_plan()
        decide_requirement_item(item_id=plan.items.get().pk, actor=self.reviewer,
                                action='APPROVE', note='Source verified.')
        from scheduling.solver.engine import build_requirements
        reqs, errors = build_requirements(self.v5, {'mode': 'REBUILD_UNLOCKED'})
        self.assertFalse(errors)
        self.assertEqual(sum(item.block_length for item in reqs), 2)
        from scheduling.services.validation import validate_version
        validation = validate_version(self.v5)
        completion = next(row for row in validation['course_completion'] if row['course_offering_id'] == str(self.offering.pk))
        self.assertEqual(completion['required'], 2)
        self.assertEqual(completion['global_requirement'], 3)

    def test_stale_master_snapshot_blocks_approval(self):
        plan = self.make_plan()
        item = plan.items.get()
        self.offering.weekly_periods = 4
        self.offering.save(update_fields=['weekly_periods', 'updated_at'])
        with self.assertRaises(ValidationError):
            decide_requirement_item(item_id=item.pk, actor=self.reviewer, action='APPROVE', note='review')
        self.assertEqual(item.__class__.objects.get(pk=item.pk).status, TimetableRequirementChangeItem.Status.PENDING)

    def test_approval_rejects_existing_entries_above_proposed_periods(self):
        template = TimeSlotTemplate.objects.create(institution=self.institution, name='Approval guard slots')
        for index, hour in enumerate((9, 10, 11), start=1):
            slot = TimeSlot.objects.create(template=template, label=f'{hour}:00-{hour+1}:00',
                start_time=time(hour), end_time=time(hour+1), order=index)
            ScheduleEntry.objects.create(version=self.v5, section=self.section,
                course_offering=self.offering, weekday=0, start_slot=slot, locked=index == 1)
        item = self.make_plan().items.get()
        with self.assertRaisesMessage(ValidationError, 'Approval blocked'):
            decide_requirement_item(item_id=item.pk, actor=self.reviewer, action='APPROVE', note='reviewed')
        self.assertEqual(get_effective_requirements(self.v5.pk)['requirements'][0]['effective_weekly_periods'], 3)
        self.assertEqual(self.offering.weekly_periods, 3)

    def test_creator_and_non_admin_cannot_approve(self):
        item = self.make_plan().items.get()
        with self.assertRaises(PermissionError):
            decide_requirement_item(item_id=item.pk, actor=self.creator, action='APPROVE', note='self approval')
        with self.assertRaises(PermissionError):
            decide_requirement_item(item_id=item.pk, actor=self.editor, action='APPROVE', note='not admin')

    def test_conflicting_approved_item_is_rejected_and_event_is_immutable(self):
        first = self.make_plan().items.get()
        decide_requirement_item(item_id=first.pk, actor=self.reviewer, action='APPROVE', note='approved')
        second_creator = User.objects.create_user('second-planner@test.local', 'pass', role=Role.ACADEMIC_ADMIN)
        second_plan = create_requirement_plan(version_id=self.v5.pk, title='Second plan', actor=second_creator,
            items=[{'offering_id': str(self.offering.pk), 'change_type': 'SET_WEEKLY_PERIODS',
                'proposed_weekly_periods': 1, 'justification': 'Second evidence review.',
                'source_evidence': {'workbook_sha256': 'b' * 64, 'worksheet': 'CSAI 2C', 'cell': 'D7'}}])
        second = second_plan.items.get()
        with self.assertRaises(ValidationError):
            decide_requirement_item(item_id=second.pk, actor=self.reviewer, action='APPROVE', note='conflicting')
        event = TimetableRequirementApprovalEvent.objects.filter(requirement_item=first, action='APPROVE').get()
        event.note = 'tampered'
        with self.assertRaises(ValueError):
            event.save()

    def test_mapping_approval_is_version_scoped_and_audited(self):
        mapping = propose_section_mapping(version_id=self.v5.pk, worksheet='CSE(AI)2C',
            section_id=self.section.pk, source_evidence={'source_cell': 'F7', 'reason': 'candidate only'},
            source_fingerprint='c' * 64, actor=self.creator)
        self.assertEqual(approved_section_mappings(self.v5), {})
        decide_section_mapping(review_id=mapping.pk, actor=self.reviewer, action='APPROVE',
            note='Identity verified by academic office.', source_fingerprint='c' * 64)
        self.assertEqual(approved_section_mappings(self.v5)['CSE(AI)2C'].pk, self.section.pk)
        self.assertEqual(approved_section_mappings(self.v4), {})
        self.assertEqual(stale_approved_section_mappings(self.v5, 'd' * 64), ['CSE(AI)2C'])
        self.assertTrue(TimetableRequirementApprovalEvent.objects.filter(mapping_review=mapping, action='APPROVE').exists())

    def test_rejected_mapping_can_be_reproposed_without_overwriting_audit(self):
        first = propose_section_mapping(version_id=self.v5.pk, worksheet='CS2F',
            section_id=self.section.pk, source_evidence={'source_cell': 'F7'},
            source_fingerprint='d' * 64, actor=self.creator)
        decide_section_mapping(review_id=first.pk, actor=self.reviewer, action='REJECT',
            note='Verify lateral-entry status.', source_fingerprint='d' * 64)
        second = propose_section_mapping(version_id=self.v5.pk, worksheet='CS2F',
            section_id=self.section.pk, source_evidence={'source_cell': 'F7', 'verified': True},
            source_fingerprint='e' * 64, actor=self.creator)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(TimetableSectionMappingReview.objects.filter(version=self.v5, worksheet='CS2F').count(), 2)
        self.assertEqual(TimetableRequirementApprovalEvent.objects.filter(mapping_review=first).count(), 2)

    def test_mapping_approval_rejects_changed_candidate_identity(self):
        mapping = propose_section_mapping(version_id=self.v5.pk, worksheet='CSE(AI)2C',
            section_id=self.section.pk, source_evidence={'source_cell': 'F7'},
            source_fingerprint='f' * 64, actor=self.creator)
        self.section.name = 'CSAI 2C'
        self.section.save(update_fields=['name'])
        with self.assertRaises(ValidationError):
            decide_section_mapping(review_id=mapping.pk, actor=self.reviewer, action='APPROVE',
                note='Verify identity.', source_fingerprint='f' * 64)

