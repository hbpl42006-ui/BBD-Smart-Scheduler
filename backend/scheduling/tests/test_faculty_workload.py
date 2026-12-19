from datetime import date, time

import pytest
from rest_framework.test import APIClient

from accounts.models import Role, User
from academics.models import AcademicSession, Course, CourseOffering, Section, Semester
from common.models import TimeSlot, TimeSlotTemplate
from faculty.workload import faculty_load_from_slots
from faculty.models import Faculty, FacultyWorkloadPolicy, FacultyWorkloadOverride
from institutions.models import Department, Institution, Program
from rooms.models import Room
from scheduling.models import ScheduleEntry, ScheduleEntryFaculty, Timetable, TimetableVersion


@pytest.fixture
def workload_data(db):
    institution = Institution.objects.create(name='Workload University', code='WU')
    department = Department.objects.create(institution=institution, name='Computing', code='WC')
    other_department = Department.objects.create(institution=institution, name='Physics', code='WP')
    program = Program.objects.create(department=department, name='B.Tech Computing', code='WBT', duration_years=4)
    other_program = Program.objects.create(department=other_department, name='B.Sc Physics', code='WBS', duration_years=3)
    session = AcademicSession.objects.create(institution=institution, name='2026-27', start_date=date(2026, 7, 1), end_date=date(2027, 6, 30))
    semester = Semester.objects.create(session=session, name='Odd Semester', number=1, type='ODD', start_date=date(2026, 7, 1), end_date=date(2026, 12, 31))
    section_a = Section.objects.create(program=program, semester=semester, year=1, name='A')
    section_b = Section.objects.create(program=program, semester=semester, year=1, name='B')
    other_section = Section.objects.create(program=other_program, semester=semester, year=1, name='A')
    course = Course.objects.create(code='WL101', name='Workload Systems', short_code='WS', credit=3)
    offering_a = CourseOffering.objects.create(semester=semester, section=section_a, course=course, weekly_periods=2, default_class_type='PRACTICAL', required_block_size=2)
    offering_b = CourseOffering.objects.create(semester=semester, section=section_b, course=course, weekly_periods=1, default_class_type='LECTURE', required_block_size=1)
    other_offering = CourseOffering.objects.create(semester=semester, section=other_section, course=course, weekly_periods=1, default_class_type='LECTURE', required_block_size=1)
    admin = User.objects.create_user('workload-admin@test.local', 'pass', role=Role.SUPER_ADMIN)
    user_a = User.objects.create_user('workload-a@test.local', 'pass', role=Role.FACULTY, first_name='Asha', last_name='Faculty')
    user_b = User.objects.create_user('workload-b@test.local', 'pass', role=Role.FACULTY, first_name='Bharat', last_name='Faculty')
    faculty_a = Faculty.objects.create(user=user_a, name='Asha Faculty', employee_code='WL-A', department=department)
    faculty_b = Faculty.objects.create(user=user_b, name='Bharat Faculty', employee_code='WL-B', department=department)
    other_user = User.objects.create_user('workload-other@test.local', 'pass', role=Role.FACULTY)
    other_faculty = Faculty.objects.create(user=other_user, name='Other Faculty', employee_code='WL-O', department=other_department)
    template = TimeSlotTemplate.objects.create(institution=institution, name='Workload slots')
    slots = [TimeSlot.objects.create(template=template, label=label, start_time=time(hour), end_time=time(hour + 1), order=index, is_break=is_break) for index, (label, hour, is_break) in enumerate([('09 to 10', 9, False), ('10 to 11', 10, False), ('1 to 2', 13, True)], start=1)]
    room = Room.objects.create(code='WL-101', building='Main', floor='1', capacity=40, room_type='CLASSROOM')
    timetable = Timetable.objects.create(institution=institution, academic_session=session, semester=semester, department=department, title='Workload test', created_by=admin)
    version = TimetableVersion.objects.create(timetable=timetable, version_no=1, status='PUBLISHED', created_by=admin)
    draft_version = TimetableVersion.objects.create(timetable=timetable, version_no=2, status='DRAFT', created_by=admin)
    practical = ScheduleEntry.objects.create(version=version, section=section_a, course_offering=offering_a, weekday=0, start_slot=slots[0], block_length=2, room=None, entry_type='PRACTICAL', delivery_mode='ONLINE')
    shared = ScheduleEntry.objects.create(version=version, section=section_b, course_offering=offering_b, weekday=0, start_slot=slots[0], block_length=1, room=room, entry_type='LECTURE', delivery_mode='OFFLINE')
    ScheduleEntry.objects.create(version=version, section=other_section, course_offering=other_offering, weekday=1, start_slot=slots[1], room=room, entry_type='LECTURE', delivery_mode='OFFLINE')
    ScheduleEntryFaculty.objects.create(schedule_entry=practical, faculty=faculty_a, role='PRIMARY')
    ScheduleEntryFaculty.objects.create(schedule_entry=shared, faculty=faculty_a, role='PRIMARY')
    ScheduleEntryFaculty.objects.create(schedule_entry=shared, faculty=faculty_b, role='CO_FACULTY')
    draft_entry = ScheduleEntry.objects.create(version=draft_version, section=section_a, course_offering=offering_a, weekday=4, start_slot=slots[1], block_length=1, room=room, entry_type='PRACTICAL', delivery_mode='OFFLINE')
    ScheduleEntryFaculty.objects.create(schedule_entry=draft_entry, faculty=faculty_a, role='PRIMARY')
    return locals()


@pytest.mark.django_db
def test_my_timetable_endpoint_remains_separate_and_published(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    response = client.get('/api/me/faculty-timetable/')
    assert response.status_code == 200
    assert response.data['version']['status'] == 'PUBLISHED'
    assert {row['name'] for row in response.data['sections']} == {'A', 'B'}


@pytest.mark.django_db
def test_faculty_self_workload_combines_sections_multi_faculty_and_counts_blocks(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    response = client.get('/api/faculty-workload/me/')
    assert response.status_code == 200
    assert {entry['section_name'] for entry in response.data['entries']} == {'A', 'B'}
    assert response.data['summary']['total_periods'] == 3
    assert response.data['summary']['practical_periods'] == 2
    assert response.data['summary']['online_periods'] == 2
    assert response.data['summary']['offline_periods'] == 1
    practical_entry = next(entry for entry in response.data['entries'] if entry['entry_type'] == 'PRACTICAL')
    assert practical_entry['block_length'] == 2
    assert practical_entry['delivery_mode'] == 'ONLINE' and practical_entry['room'] is None
    lecture_entry = next(entry for entry in response.data['entries'] if entry['entry_type'] == 'LECTURE')
    assert lecture_entry['block_length'] == 1
    assert len([entry for entry in response.data['entries'] if entry['section_name'] == 'B']) == 1
    offline = next(entry for entry in response.data['entries'] if entry['section_name'] == 'B')
    assert offline['delivery_mode'] == 'OFFLINE'
    assert offline['room_code'] == 'WL-101'
    client.force_authenticate(workload_data['user_b'])
    shared_workload = client.get('/api/faculty-workload/me/')
    assert len(shared_workload.data['entries']) == 1
    assert shared_workload.data['entries'][0]['section_name'] == 'B'


@pytest.mark.django_db
def test_faculty_cannot_view_another_workload_and_unlinked_user_gets_code(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    assert client.get(f"/api/faculty-workload/{workload_data['faculty_b'].pk}/").status_code == 403
    assert client.get('/api/faculty-workload/').status_code == 403
    self_response = client.get(f"/api/faculty-workload/me/?faculty={workload_data['faculty_b'].pk}")
    assert self_response.status_code == 200
    assert self_response.data['faculty']['id'] == str(workload_data['faculty_a'].pk)
    unlinked = User.objects.create_user('unlinked-workload@test.local', 'pass', role=Role.FACULTY)
    client.force_authenticate(unlinked)
    response = client.get('/api/faculty-workload/me/')
    assert response.status_code == 404
    assert response.data['code'] == 'FACULTY_PROFILE_NOT_LINKED'


@pytest.mark.django_db
def test_super_admin_and_hod_department_scope(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['admin'])
    assert client.get(f"/api/faculty-workload/{workload_data['other_faculty'].pk}/").status_code == 200
    hod = User.objects.create_user('workload-hod@test.local', 'pass', role=Role.HOD_OR_DEAN_APPROVER)
    Faculty.objects.create(user=hod, employee_code='WL-HOD', department=workload_data['department'])
    client.force_authenticate(hod)
    listing = client.get('/api/faculty-workload/')
    assert listing.status_code == 200
    assert {row['id'] for row in listing.data} == {str(workload_data['faculty_a'].pk), str(workload_data['faculty_b'].pk), str(Faculty.objects.get(user=hod).pk)}
    assert client.get(f"/api/faculty-workload/{workload_data['other_faculty'].pk}/").status_code == 404


@pytest.mark.django_db
def test_workload_returns_multiple_same_slot_entries_without_overwriting(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    response = client.get('/api/faculty-workload/me/')
    same_slot = [entry for entry in response.data['entries'] if entry['weekday'] == 0 and str(entry['start_slot']) == str(workload_data['slots'][0].pk)]
    assert response.status_code == 200
    assert len(same_slot) == 2


@pytest.mark.django_db
def test_workload_policy_is_read_only_and_effective_limits_are_reported(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['admin'])
    response = client.get('/api/faculty-workload-policy/')
    assert response.status_code == 200
    assert response.data['limits_enforced'] is True
    assert response.data['max_daily_minutes'] == 300
    assert response.data['max_consecutive_minutes'] == 180
    row = next(item for item in response.data['faculty'] if item['id'] == str(workload_data['faculty_a'].pk))
    assert row['published_weekly_periods'] == 3
    assert row['available_days'] == 5
    response = client.post('/api/faculty-workload-policy/overrides/', {
        'faculty_id': str(workload_data['faculty_a'].pk), 'max_daily_minutes': 240,
        'max_consecutive_minutes': 60, 'enabled': True,
    }, format='json')
    assert response.status_code == 410
    assert not FacultyWorkloadOverride.objects.filter(faculty=workload_data['faculty_a']).exists()


@pytest.mark.django_db
def test_workload_policy_write_api_is_retired(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['admin'])
    response = client.put('/api/faculty-workload-policy/', {
        'max_daily_minutes': 360, 'max_consecutive_minutes': 180,
    }, format='json')
    assert response.status_code == 410


@pytest.mark.django_db
def test_validator_rejects_daily_and_consecutive_overload(workload_data):
    from datetime import time
    from academics.models import CourseOffering
    from scheduling.services.validation import validate_version
    template = workload_data['slots'][0].template
    section = workload_data['section_a']
    faculty = workload_data['faculty_a']
    offering = CourseOffering.objects.create(semester=workload_data['semester'], section=section,
        course=workload_data['course'], weekly_periods=7, default_class_type='LECTURE')
    slots = []
    for index, hour in enumerate(range(9, 16)):
        slots.append(TimeSlot.objects.create(template=template, label=f'{hour}:00-{hour+1}:00',
            start_time=time(hour), end_time=time(hour+1), order=index+10, is_break=False))
    version = workload_data['draft_version']
    for slot in slots:
        entry = ScheduleEntry.objects.create(version=version, section=section, course_offering=offering,
            weekday=0, start_slot=slot, block_length=1, room=workload_data['room'],
            entry_type='LECTURE', delivery_mode='OFFLINE')
        ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=faculty, role='PRIMARY')
    result = validate_version(workload_data['version'])
    draft_result = validate_version(version)
    assert {item.get('code', item.get('type')) for item in draft_result['conflicts']} & {
        'DAILY_WORKLOAD_OVERRIDE_REQUIRED', 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED'
    } == {'DAILY_WORKLOAD_OVERRIDE_REQUIRED', 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED'}
    assert not any(item.get('code', item.get('type')) == 'FACULTY_CLASH' for item in draft_result['conflicts'])


@pytest.mark.django_db
def test_published_workload_report_includes_policy_load_metrics(workload_data):
    client = APIClient()
    client.force_authenticate(workload_data['admin'])
    response = client.get(f"/api/reports/faculty-workload/?version={workload_data['version'].pk}")
    assert response.status_code == 200
    row = next(item for item in response.data if item['faculty_id'] == str(workload_data['faculty_a'].pk))
    assert row['max_daily_hours'] == 5
    assert row['max_consecutive_hours'] == 3
    assert row['highest_daily_load_hours'] == 2
    assert row['highest_consecutive_load_hours'] == 2
    assert row['daily_limit_exceeded'] is False
    assert row['consecutive_limit_exceeded'] is False


def test_workload_clock_minutes_combine_lecture_practical_and_team_teaching():
    from types import SimpleNamespace
    from datetime import time
    slots = [SimpleNamespace(pk=str(i), start_time=time(hour), end_time=time(hour+1), order=i,
        is_break=False, template_id='T') for i,hour in enumerate([9,10,11,13,14])]
    from faculty.workload import workload_violations
    assert faculty_load_from_slots(slots[:3] + slots[3:5])['daily_minutes'] == 300
    assert faculty_load_from_slots(slots)['daily_minutes'] == 300
    six_hour_day=slots + [SimpleNamespace(pk='x',start_time=time(15),end_time=time(16),order=9,is_break=False,template_id='T')]
    assert faculty_load_from_slots(six_hour_day)['daily_minutes'] == 360
    assert workload_violations(six_hour_day)[1][0]['code'] == 'DAILY_WORKLOAD_LIMIT_EXCEEDED'
    assert faculty_load_from_slots(slots[:3])['longest_consecutive_minutes'] == 180
    assert workload_violations(slots[:3])[1] == []


def test_daily_limit_counts_lecture_and_practical_hours_together():
    from types import SimpleNamespace
    from datetime import time
    from faculty.workload import workload_violations
    five_hours=[SimpleNamespace(pk=f'same-day-{i}',start_time=time(hour),end_time=time(hour+1),
        order=i,is_break=False,template_id='T',activity_type=('LECTURE' if i<3 else 'PRACTICAL'))
        for i,hour in enumerate((9,10,11,13,14))]
    metrics,violations=workload_violations(five_hours)
    assert metrics['daily_minutes']==300 and violations==[]  # 3L + 2P
    one_lecture_two_practical=[SimpleNamespace(pk=f'first-day-{i}',start_time=time(hour),end_time=time(hour+1),
        order=i,is_break=False,template_id='T',activity_type=('LECTURE' if i==0 else 'PRACTICAL'))
        for i,hour in enumerate((9,13,14))]
    metrics,violations=workload_violations(one_lecture_two_practical)
    assert metrics['daily_minutes']==180 and violations==[]
    second_day=[SimpleNamespace(pk=f'second-day-{i}',start_time=time(hour),end_time=time(hour+1),
        order=i,is_break=False,template_id='T',activity_type='PRACTICAL')
        for i,hour in enumerate((13,14))]
    assert workload_violations(second_day)[1]==[]


def test_clock_workload_gaps_break_continuity_and_duration_is_actual():
    from types import SimpleNamespace
    from datetime import time
    from faculty.workload import MAX_CONSECUTIVE_TEACHING_MINUTES
    slots = [SimpleNamespace(pk='a',start_time=time(9),end_time=time(10,30),order=1,is_break=False,template_id='T'),
             SimpleNamespace(pk='b',start_time=time(10,30),end_time=time(12),order=2,is_break=False,template_id='T'),
             SimpleNamespace(pk='c',start_time=time(13),end_time=time(14),order=3,is_break=False,template_id='T')]
    result=faculty_load_from_slots(slots)
    assert result == {'daily_minutes':240,'longest_consecutive_minutes':180}
    assert result['longest_consecutive_minutes'] <= MAX_CONSECUTIVE_TEACHING_MINUTES


def test_explicit_non_teaching_break_resets_consecutive_clock():
    from types import SimpleNamespace
    from datetime import time
    from faculty.workload import workload_violations
    slots=[SimpleNamespace(pk='a',start_time=time(9),end_time=time(10),order=1,is_break=False,template_id='T'),
           SimpleNamespace(pk='b',start_time=time(10),end_time=time(11),order=2,is_break=False,template_id='T'),
           SimpleNamespace(pk='lunch',start_time=time(11),end_time=time(12),order=3,is_break=True,template_id='T'),
           SimpleNamespace(pk='c',start_time=time(12),end_time=time(13),order=4,is_break=False,template_id='T'),
           SimpleNamespace(pk='d',start_time=time(13),end_time=time(14),order=5,is_break=False,template_id='T')]
    metrics,violations=workload_violations(slots)
    assert metrics['daily_minutes']==240
    assert metrics['longest_consecutive_minutes']==120
    assert violations==[]


@pytest.mark.django_db
def test_import_commit_rechecks_combined_faculty_daily_limit(workload_data):
    from datetime import time
    from scheduling.services.timetable_import import commit, TimetableImportError
    template=workload_data['slots'][0].template
    offering=workload_data['offering_a']
    faculty=workload_data['faculty_a']
    grouped={}
    for index,hour in enumerate(range(9,15),start=20):
        slot=TimeSlot.objects.create(template=template,label=f'{hour}:00-{hour+1}:00',
            start_time=time(hour),end_time=time(hour+1),order=index,is_break=False)
        identity=(workload_data['section_a'].pk,offering.pk,0,slot.pk,workload_data['room'].pk,1,'LECTURE','ONLINE')
        grouped[identity]=[(index,faculty,'PRIMARY')]
    before=ScheduleEntry.objects.filter(version=workload_data['draft_version']).count()
    with pytest.raises(TimetableImportError) as error:
        commit(workload_data['draft_version'],grouped)
    assert error.value.code=='DAILY_WORKLOAD_OVERRIDE_REQUIRED'
    assert ScheduleEntry.objects.filter(version=workload_data['draft_version']).count()==before


@pytest.mark.django_db
def test_override_request_approval_is_version_day_scoped_and_audited(workload_data):
    from faculty.models import FacultyWorkloadOverrideRequest
    from faculty.workload import workload_limits_by_version
    client = APIClient()
    draft = workload_data['draft_version']
    faculty = workload_data['faculty_a']
    client.force_authenticate(workload_data['user_a'])
    request = client.post('/api/faculty-workload-overrides/', {
        'version_id': str(draft.pk), 'faculty_id': str(faculty.pk), 'weekday': 0,
        'requested_daily_limit_minutes': 360,
        'justification': 'Approved academic timetable requires this faculty assignment on Monday.',
    }, format='json')
    assert request.status_code == 201
    request_id = request.data['id']
    limits = workload_limits_by_version([faculty.pk], draft)
    assert limits[str(faculty.pk)][0] == 300
    assert ('%s' % faculty.pk, 0) not in limits

    client.force_authenticate(workload_data['admin'])
    approved = client.post(f'/api/faculty-workload-overrides/{request_id}/approve/', {'remarks': 'Reviewed and authorized.'}, format='json')
    assert approved.status_code == 200
    limits = workload_limits_by_version([faculty.pk], draft)
    assert limits[(str(faculty.pk), 0)] == (360, 180)
    assert limits[str(faculty.pk)] == (300, 180)
    assert workload_limits_by_version([faculty.pk], workload_data['version'])[str(faculty.pk)] == (300, 180)
    assert sorted(event['to_status'] for event in approved.data['history']) == ['APPROVED', 'PENDING']
    assert FacultyWorkloadOverrideRequest.objects.get(pk=request_id).status == 'APPROVED'

    revoked = client.post(f'/api/faculty-workload-overrides/{request_id}/revoke/', {'remarks': 'Coverage plan changed and exception is no longer required.'}, format='json')
    assert revoked.status_code == 200
    assert workload_limits_by_version([faculty.pk], draft).get((str(faculty.pk), 0)) is None
    assert [event['to_status'] for event in revoked.data['history']] == ['PENDING', 'APPROVED', 'REVOKED']


@pytest.mark.django_db
def test_pending_rejected_stale_and_self_approval_never_grant_capacity(workload_data):
    from faculty.workload import workload_limits_by_version
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    payload = {'version_id': str(workload_data['draft_version'].pk), 'faculty_id': str(workload_data['faculty_a'].pk),
               'weekday': 2, 'requested_daily_limit_minutes': 360,
               'justification': 'A reviewed academic timetable need for Wednesday coverage.'}
    pending = client.post('/api/faculty-workload-overrides/', payload, format='json')
    assert pending.status_code == 201
    client.force_authenticate(workload_data['admin'])
    self_request = client.post('/api/faculty-workload-overrides/', {**payload, 'weekday': 3}, format='json')
    assert self_request.status_code == 201
    assert client.post(f"/api/faculty-workload-overrides/{self_request.data['id']}/approve/", {}, format='json').status_code == 403
    assert workload_limits_by_version([workload_data['faculty_a'].pk], workload_data['draft_version']).get((str(workload_data['faculty_a'].pk), 2)) is None

    stale_id = pending.data['id']
    changed = ScheduleEntry.objects.get(version=workload_data['draft_version'])
    changed.locked = not changed.locked
    changed.save(update_fields=['locked'])
    stale = client.post(f'/api/faculty-workload-overrides/{stale_id}/approve/', {}, format='json')
    assert stale.status_code == 409 and 'stale' in stale.data['detail'].lower()
    rejected = client.post(f'/api/faculty-workload-overrides/{stale_id}/reject/', {'remarks': 'This request is not supported by the current academic coverage plan.'}, format='json')
    assert rejected.status_code == 200
    assert workload_limits_by_version([workload_data['faculty_a'].pk], workload_data['draft_version']).get((str(workload_data['faculty_a'].pk), 2)) is None


@pytest.mark.django_db
def test_approved_daily_limit_does_not_relax_continuous_limit(workload_data):
    from faculty.workload import MAX_CONSECUTIVE_TEACHING_MINUTES, workload_limits_by_version, workload_violations
    from types import SimpleNamespace
    from datetime import time
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    response = client.post('/api/faculty-workload-overrides/', {
        'version_id': str(workload_data['draft_version'].pk), 'faculty_id': str(workload_data['faculty_a'].pk),
        'weekday': 0, 'requested_daily_limit_minutes': 360,
        'justification': 'Approved academic schedule coverage is required for this date.',
    }, format='json')
    client.force_authenticate(workload_data['admin'])
    assert client.post(f"/api/faculty-workload-overrides/{response.data['id']}/approve/", {}, format='json').status_code == 200
    assert workload_limits_by_version([workload_data['faculty_a'].pk], workload_data['draft_version'])[(str(workload_data['faculty_a'].pk), 0)][1] == MAX_CONSECUTIVE_TEACHING_MINUTES
    four_contiguous = [SimpleNamespace(pk=str(i), start_time=time(hour), end_time=time(hour + 1), order=i,
        is_break=False, template_id='T') for i, hour in enumerate(range(9, 13))]
    assert workload_violations(four_contiguous)[1][0]['code'] == 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED'


@pytest.mark.django_db
def test_approved_360_day_validates_combined_lecture_practical_minutes_but_keeps_180_cap(workload_data):
    from datetime import time
    from academics.models import Course, CourseOffering
    from faculty.workload import workload_limits_by_version
    from scheduling.services.validation import validate_version
    from scheduling.services.timetable_import import _faculty_workload_errors
    client = APIClient()
    version = workload_data['draft_version']
    faculty = workload_data['faculty_a']
    client.force_authenticate(workload_data['user_a'])
    response = client.post('/api/faculty-workload-overrides/', {
        'version_id': str(version.pk), 'faculty_id': str(faculty.pk), 'weekday': 0,
        'requested_daily_limit_minutes': 360,
        'justification': 'Academic timetable coverage requires six separated teaching periods.',
    }, format='json')
    assert response.status_code == 201

    template = TimeSlotTemplate.objects.create(institution=workload_data['institution'], name='Override six-hour day')
    slots = []
    clock_rows = [(9, 10, False), (10, 11, False), (11, 12, False), (12, 13, True),
                  (13, 14, False), (14, 15, False), (15, 16, False)]
    for order, (start, end, is_break) in enumerate(clock_rows, start=1):
        slots.append(TimeSlot.objects.create(template=template, label=f'{start}:00-{end}:00',
            start_time=time(start), end_time=time(end), order=order, is_break=is_break))
    course = Course.objects.create(code='WL-OVR', name='Override validation', credit=3)
    offering = CourseOffering.objects.create(semester=workload_data['semester'],
        section=workload_data['section_a'], course=course, weekly_periods=6, default_class_type='LECTURE')
    grouped = {}
    for index, slot in enumerate(slots):
        if slot.is_break:
            continue
        identity = (workload_data['section_a'].pk, offering.pk, 0, slot.pk, None, 1, 'LECTURE', 'ONLINE')
        grouped[identity] = [(index + 1, faculty, 'PRIMARY')]
    assert _faculty_workload_errors(grouped, version)

    client.force_authenticate(workload_data['admin'])
    approved = client.post(f"/api/faculty-workload-overrides/{response.data['id']}/approve/", {}, format='json')
    assert approved.status_code == 200
    assert workload_limits_by_version([faculty.pk], version)[(str(faculty.pk), 0)] == (360, 180)
    assert _faculty_workload_errors(grouped, version) == {}

    for identity, rows in grouped.items():
        section_id, offering_id, weekday, slot_id, _room, length, activity, delivery = identity
        entry = ScheduleEntry.objects.create(version=version, section_id=section_id,
            course_offering_id=offering_id, weekday=weekday, start_slot_id=slot_id,
            block_length=length, room=None, entry_type=activity, delivery_mode=delivery)
        ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=rows[0][1], role=rows[0][2])
    validation = validate_version(version)
    daily_codes = {item.get('code') for item in validation['conflicts']}
    assert 'DAILY_WORKLOAD_OVERRIDE_REQUIRED' not in daily_codes
    assert 'DAILY_WORKLOAD_LIMIT_EXCEEDED' not in daily_codes
    assert 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED' not in daily_codes
    assert any(item['code'] == 'APPROVED_DAILY_WORKLOAD_OVERRIDE_USED' and item['weekday'] == 0
               for item in validation['warnings'])


@pytest.mark.django_db
def test_cp_sat_uses_approved_version_day_cap_and_keeps_continuous_hard_limit(workload_data):
    from datetime import time
    from academics.models import Course, CourseOffering
    from faculty.workload import workload_limits_by_version
    from scheduling.solver.engine import Candidate, FacultyAssignment, Requirement
    from scheduling.solver.service import _build_occurrence_model
    from ortools.sat.python import cp_model

    version = workload_data['draft_version']
    faculty = workload_data['faculty_a']
    client = APIClient()
    client.force_authenticate(workload_data['user_a'])
    request = client.post('/api/faculty-workload-overrides/', {
        'version_id': str(version.pk), 'faculty_id': str(faculty.pk), 'weekday': 0,
        'requested_daily_limit_minutes': 360,
        'justification': 'Academic timetable needs six hours split around the lunch break.',
    }, format='json')
    client.force_authenticate(workload_data['admin'])
    assert client.post(f"/api/faculty-workload-overrides/{request.data['id']}/approve/", {}, format='json').status_code == 200
    limits = workload_limits_by_version([faculty.pk], version)

    template = TimeSlotTemplate.objects.create(institution=workload_data['institution'], name='CP-SAT override slots')
    clock_rows = [(9, 10, False), (10, 11, False), (11, 12, False), (12, 13, True),
                  (13, 14, False), (14, 15, False), (15, 16, False)]
    slots = [TimeSlot.objects.create(template=template, label=f'{start}-{end}', start_time=time(start),
        end_time=time(end), order=index, is_break=is_break)
        for index, (start, end, is_break) in enumerate(clock_rows, start=1)]
    course = Course.objects.create(code='WL-CP', name='CP-SAT cap check', credit=1)
    offering = CourseOffering.objects.create(semester=workload_data['semester'], section=workload_data['section_a'],
        course=course, weekly_periods=6, default_class_type='LECTURE')
    assignment = (FacultyAssignment(str(faculty.pk), 'PRIMARY'),)
    requirements = [Requirement(f'cp-{index}', str(offering.pk), str(workload_data['section_a'].pk),
        'LECTURE', 1, assignment, '', 0) for index in range(6)]
    group_id = 'six-hours'
    usable = [slot for slot in slots if not slot.is_break]
    candidates = [Candidate(group_id, str(offering.pk), str(workload_data['section_a'].pk), 0,
        str(slot.pk), (str(slot.pk),), 1, str(workload_data['room'].pk), assignment, 'LECTURE', 'OFFLINE')
        for slot in usable]
    groups = [{'requirement_id': group_id, 'occurrence_count': 6, 'requirements': requirements,
        'candidates': candidates, 'section_id': str(workload_data['section_a'].pk), 'block_length': 1,
        'faculty': assignment}]

    normal_model, *_ = _build_occurrence_model(groups, {str(workload_data['room'].pk): 1},
        workload_limits={str(faculty.pk): (300, 180)}, slot_rows=slots)
    assert cp_model.CpSolver().Solve(normal_model) == cp_model.INFEASIBLE
    approved_model, *_ = _build_occurrence_model(groups, {str(workload_data['room'].pk): 1},
        workload_limits=limits, slot_rows=slots)
    assert len(approved_model._workload_soft_variables) == 1
    assert cp_model.CpSolver().Solve(approved_model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)

    contiguous_template = TimeSlotTemplate.objects.create(institution=workload_data['institution'], name='Continuous cap slots')
    continuous_slots = [TimeSlot.objects.create(template=contiguous_template, label=f'{start}-{start+1}',
        start_time=time(start), end_time=time(start+1), order=index, is_break=False)
        for index, start in enumerate(range(9, 15), start=1)]
    continuous_candidates = [Candidate(group_id, str(offering.pk), str(workload_data['section_a'].pk), 0,
        str(slot.pk), (str(slot.pk),), 1, str(workload_data['room'].pk), assignment, 'LECTURE', 'OFFLINE')
        for slot in continuous_slots]
    groups[0] = {**groups[0], 'candidates': continuous_candidates}
    continuous_model, *_ = _build_occurrence_model(groups, {str(workload_data['room'].pk): 1},
        workload_limits=limits, slot_rows=continuous_slots)
    assert cp_model.CpSolver().Solve(continuous_model) == cp_model.INFEASIBLE


def test_four_continuous_clock_hours_violate_consecutive_cap():
    from types import SimpleNamespace
    from datetime import time
    from faculty.workload import workload_violations
    slots=[SimpleNamespace(pk=str(hour),start_time=time(hour),end_time=time(hour+1),order=hour,is_break=False,template_id='T') for hour in range(9,13)]
    result=faculty_load_from_slots(slots)
    assert result['daily_minutes'] == 240
    assert result['longest_consecutive_minutes'] == 240
    assert workload_violations(slots)[1][0]['code'] == 'CONSECUTIVE_WORKLOAD_LIMIT_EXCEEDED'


def test_library_entry_does_not_count_toward_faculty_workload(workload_data):
    from faculty.workload import daily_workload_detail

    entry = ScheduleEntry.objects.create(
        version=workload_data['draft_version'], section=workload_data['section_a'],
        course_offering=workload_data['offering_a'], weekday=1,
        start_slot=workload_data['slots'][0], room=workload_data['room'], entry_type='LIBRARY',
    )
    ScheduleEntryFaculty.objects.create(
        schedule_entry=entry, faculty=workload_data['faculty_a'], role='PRIMARY')
    assert daily_workload_detail(workload_data['draft_version'], workload_data['faculty_a'].pk, 1) == {
        'lecture_minutes': 0,
        'practical_minutes': 0,
        'other_teaching_minutes': 0,
        'total_daily_minutes': 0,
        'maximum_uninterrupted_minutes': 0,
    }


def test_library_entry_does_not_count_in_published_weekly_workload(workload_data):
    from faculty.workload_views import _policy_payload

    entry = ScheduleEntry.objects.create(
        version=workload_data['version'], section=workload_data['section_a'],
        course_offering=workload_data['offering_a'], weekday=2,
        start_slot=workload_data['slots'][0], room=workload_data['room'], entry_type='LIBRARY',
    )
    ScheduleEntryFaculty.objects.create(
        schedule_entry=entry, faculty=workload_data['faculty_a'], role='PRIMARY')
    row = next(item for item in _policy_payload()['faculty']
               if item['id'] == str(workload_data['faculty_a'].pk))
    assert row['published_weekly_periods'] == 3
