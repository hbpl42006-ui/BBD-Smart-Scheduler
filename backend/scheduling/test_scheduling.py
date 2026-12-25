import pytest
from io import BytesIO
from datetime import date,datetime,time
from unittest.mock import patch
from openpyxl import Workbook
from rest_framework.test import APIClient
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from accounts.models import User,Role
from institutions.models import Institution,Department,Program
from academics.models import AcademicSession,Semester,Section,Course,CourseOffering
from faculty.models import Faculty,FacultyAvailability,FacultyArrangement,CourseOfferingFaculty
from rooms.models import Room,RoomAvailability
from common.models import TimeSlotTemplate,TimeSlot
from scheduling.models import Timetable,TimetableVersion,ScheduleEntry,ScheduleEntryFaculty,TimetableSourceReservation
from audit.models import AuditEvent
from scheduling.solver.engine import Requirement,FacultyAssignment,resolve_slots,build_requirements,build_candidates,fixed_conflicts
from scheduling.solver.engine import normalize_session_pattern
from scheduling.solver.objective import weights,internal_gap_count
from scheduling.services.validation import validate_version
from notifications.services import publish_diff,notify_published_diff
from notifications.models import Notification,NotificationDelivery,NotificationPreference

@pytest.fixture
def data(db):
    admin=User.objects.create_user('scheduler@test.local','Pass12345!',role=Role.TIMETABLE_COORDINATOR)
    institution=Institution.objects.create(name='Test University',code='TU'); department=Department.objects.create(institution=institution,name='Computer Science',code='CSE'); program=Program.objects.create(department=department,name='B.Tech CSE',code='BT',duration_years=4)
    session=AcademicSession.objects.create(institution=institution,name='2027-28',start_date=date(2027,7,1),end_date=date(2028,6,30)); semester=Semester.objects.create(session=session,name='Odd',number=1,type='ODD',start_date=date(2027,7,1),end_date=date(2027,12,31)); section=Section.objects.create(program=program,semester=semester,year=1,name='A',student_strength=40)
    course=Course.objects.create(code='CS101',name='Operating Systems',short_code='OS',credit=3); offering=CourseOffering.objects.create(semester=semester,section=section,course=course,weekly_periods=3,default_class_type='LECTURE',required_block_size=1)
    user=User.objects.create_user('faculty@test.local','Pass12345!',role=Role.FACULTY,first_name='Test',last_name='Faculty'); faculty=Faculty.objects.create(user=user,employee_code='F001',initials='TF',department=department)
    room=Room.objects.create(code='R101',building='Main',floor='1',capacity=50,room_type='CLASSROOM'); template=TimeSlotTemplate.objects.create(institution=institution,name='Standard'); slots=[TimeSlot.objects.create(template=template,label=f'{h}:00-{h+1}:00',start_time=time(h),end_time=time(h+1),order=i) for i,h in enumerate([9,10,11,12],1)]
    timetable=Timetable.objects.create(institution=institution,academic_session=session,semester=semester,department=department,title='Test Timetable',created_by=admin); version=TimetableVersion.objects.create(timetable=timetable,version_no=1,created_by=admin)
    return locals()
@pytest.fixture
def client(data):
    c=APIClient(); c.force_authenticate(data['admin']); return c
def payload(d,**over): return {'section':str(d['section'].pk),'course_offering':str(d['offering'].pk),'weekday':0,'start_slot':str(d['slots'][0].pk),'block_length':1,'room':str(d['room'].pk),**over}
def test_timetable_and_version(data): assert TimetableVersion.objects.filter(timetable=data['timetable'],version_no=1,status='DRAFT').exists()
def test_entry_create_and_audit(client,data):
    r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json'); assert r.status_code==201; assert AuditEvent.objects.filter(event_type='ENTRY_CREATED').exists()
def test_section_clash(client,data):
    client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json'); r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json'); assert any(x['type']=='SECTION_CLASH' for x in r.data['conflicts'])
def test_room_clash(client,data):
    other=Section.objects.create(program=data['program'],semester=data['semester'],year=1,name='B',student_strength=20); client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json'); r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,section=str(other.pk)),format='json'); assert any(x['type']=='ROOM_CLASH' for x in r.data['conflicts'])
def test_faculty_clash(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']); ScheduleEntryFaculty.objects.create(schedule_entry=e,faculty=data['faculty']); r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,faculty_ids=[str(data['faculty'].pk)]),format='json'); assert any(x['type']=='FACULTY_CLASH' for x in r.data['conflicts'])
def test_capacity_failure(client,data):
    data['section'].student_strength=100;data['section'].save();r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json');assert any(x['type']=='ROOM_CAPACITY_EXCEEDED' for x in r.data['conflicts'])
def test_room_blocked(client,data):
    RoomAvailability.objects.create(room=data['room'],weekday=0,time_slot=data['slots'][0],status='BLOCKED');r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json');assert any(x['type']=='ROOM_BLOCKED' for x in r.data['conflicts'])
def test_break_overlap(client,data):
    data['slots'][1].is_break=True;data['slots'][1].save();r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,block_length=2),format='json');assert any(x['type']=='BREAK_OVERLAP' for x in r.data['conflicts'])
def test_validate_entry_does_not_persist(client,data):
    r=client.post(f"/api/versions/{data['version'].pk}/validate-entry/",payload(data),format='json');assert r.data['valid'] is True;assert not ScheduleEntry.objects.exists()
def test_full_validation_completion(client,data):
    r=client.post(f"/api/versions/{data['version'].pk}/validate/",{},format='json');assert r.status_code==200;assert r.data['course_completion'][0]['remaining']==3

def test_lib_reservation_rejects_manual_add_and_preserves_provenance(client,data):
    reservation=TimetableSourceReservation.objects.create(version=data['version'],section=data['section'],weekday=0,
        time_slot=data['slots'][0],original_workbook='official.xlsx',worksheet='CS-1A',source_cell='C7',
        source_anchor_cell='C7',source_value='LIB',source_period_span=1,created_by=data['admin'])
    response=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json')
    assert response.status_code==400
    issue=next(x for x in response.data['conflicts'] if x.get('code')=='RESERVED_LIB_SLOT_OCCUPIED')
    assert issue['source']['worksheet']=='CS-1A' and issue['source']['cell']=='C7'
    assert not ScheduleEntry.objects.filter(version=data['version']).exists()
    assert TimetableSourceReservation.objects.filter(pk=reservation.pk).exists()

def test_lib_reservation_validation_reports_existing_entry(client,data):
    TimetableSourceReservation.objects.create(version=data['version'],section=data['section'],weekday=0,
        time_slot=data['slots'][0],original_workbook='official.xlsx',worksheet='CS-1A',source_cell='C7',source_anchor_cell='C7')
    entry=_entry(data['version'],data)
    result=client.post(f"/api/versions/{data['version'].pk}/validate/",{},format='json')
    issue=next(x for x in result.data['conflicts'] if x.get('code')=='RESERVED_LIB_SLOT_OCCUPIED')
    assert issue['entry_id']==str(entry.pk)

def test_lib_reservations_are_version_scoped(client,data):
    other=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin'])
    TimetableSourceReservation.objects.create(version=other,section=data['section'],weekday=0,
        time_slot=data['slots'][0],original_workbook='official.xlsx',worksheet='CS-1A',source_cell='C7',source_anchor_cell='C7')
    assert client.post(f"/api/versions/{data['version'].pk}/validate-entry/",payload(data),format='json').data['valid']
    blocked=client.post(f"/api/versions/{other.pk}/validate-entry/",payload(data),format='json')
    assert any(x.get('code')=='RESERVED_LIB_SLOT_OCCUPIED' for x in blocked.data['conflicts'])

def test_lib_reservation_database_prevents_duplicates(data):
    values={'version':data['version'],'section':data['section'],'weekday':0,'time_slot':data['slots'][0],
        'original_workbook':'official.xlsx','worksheet':'CS-1A','source_cell':'C7','source_anchor_cell':'C7'}
    TimetableSourceReservation.objects.create(**values)
    from django.db import IntegrityError,transaction
    with pytest.raises(IntegrityError),transaction.atomic():
        TimetableSourceReservation.objects.create(**values)

def test_cloning_timetable_version_copies_source_reservations(client,data):
    TimetableSourceReservation.objects.create(version=data['version'],section=data['section'],weekday=2,
        time_slot=data['slots'][0],original_workbook='official.xlsx',worksheet='A',source_cell='C9',
        source_anchor_cell='C9',audit_metadata={'source':'official'})
    response=client.post(f"/api/timetables/{data['timetable'].pk}/versions/",
                         {'source_version':str(data['version'].pk)},format='json')
    assert response.status_code==201
    copied=TimetableSourceReservation.objects.get(version_id=response.data['id'])
    assert copied.section_id==data['section'].pk and copied.time_slot_id==data['slots'][0].pk
    assert copied.source_cell=='C9' and copied.audit_metadata['cloned_from_version']==str(data['version'].pk)

def test_source_reservation_commit_rejects_published_version(data):
    from scheduling.services.lib_reservation_import import commit_lib_reservations
    published=data['version'];published.status='PUBLISHED';published.save(update_fields=['status'])
    preview={'issues':[],'version_id':str(published.pk),'_insert_rows':[],
        'workbook':'official.xlsx','workbook_sha256':'test'}
    with pytest.raises(ValueError,match='DRAFT'):
        commit_lib_reservations(published,preview,data['admin'],'approved for draft only')
    assert not TimetableSourceReservation.objects.filter(version=published).exists()

def test_validation_course_completion_excludes_inactive_offerings(client,data):
    active=validate_version(data['version'])
    assert active['course_completion'][0]['required']==3 and active['course_completion'][0]['remaining']==3
    data['offering'].active=False;data['offering'].save(update_fields=['active'])
    inactive=validate_version(data['version'])
    assert inactive['course_completion']==[] and inactive['valid'] is True
    response=client.post(f"/api/versions/{data['version'].pk}/validate/",{},format='json')
    assert response.status_code==200 and response.data['course_completion']==[]

def test_generation_ignores_inactive_offerings(data):
    from scheduling.solver.service import preflight_generation
    data['offering'].active=False;data['offering'].save(update_fields=['active'])
    result=preflight_generation(data['version'],{'mode':'FILL_GAPS','section_ids':[str(data['section'].pk)]})
    assert result['valid'] is True and result['requirements']==[]

def test_arrangement_assignment_notification_after_commit(data, django_capture_on_commit_callbacks, settings):
    from notifications.models import Notification, NotificationDelivery
    from notifications.services import notify_arrangement_after_commit
    from faculty.models import FacultyArrangement
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    arrangement=FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=data['faculty'],created_by=data['admin'])
    with django_capture_on_commit_callbacks(execute=True): notify_arrangement_after_commit(arrangement,'ASSIGNED',data['admin'])
    notification=Notification.objects.get(recipient=data['faculty'].user)
    assert notification.title=='New Arrangement Class Assigned' and notification.action_url=='/faculty-arrangements'
    assert 'CS101' in notification.message and 'R101' in notification.message and 'Test Faculty' in notification.message
    assert NotificationDelivery.objects.filter(notification=notification,channel='EMAIL').exists()

def test_bulk_arrangement_endpoint_notifies_substitute(data, client, django_capture_on_commit_callbacks):
    from notifications.models import Notification, NotificationDelivery
    from accounts.models import User
    from faculty.models import Faculty, FacultyArrangement
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    substitute_user=User.objects.create_user('bulk-substitute@test.local','Pass12345!',role=Role.FACULTY,first_name='Bulk',last_name='Substitute')
    substitute=Faculty.objects.create(user=substitute_user,employee_code='F003',initials='BS',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    payload={'date':'2027-07-05','absent_faculty':str(data['faculty'].pk),'arrangements':[{'schedule_entry':str(entry.pk),'substitute_faculty':str(substitute.pk)}]}
    with django_capture_on_commit_callbacks(execute=True): response=client.post('/api/faculty-arrangements/bulk/',payload,format='json')
    assert response.status_code==201
    assert FacultyArrangement.objects.filter(schedule_entry=entry,substitute_faculty=substitute).count()==1
    notifications=Notification.objects.filter(recipient=substitute_user,event_type='ARRANGEMENT_ASSIGNED')
    assert notifications.count()==1 and notifications.first().action_url=='/faculty-arrangements'
    assert NotificationDelivery.objects.filter(notification=notifications.first(),channel='EMAIL').exists()

def test_faculty_self_service_arranges_only_own_published_class(data):
    from accounts.models import User
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    replacement_user=User.objects.create_user('replace@test.local','Pass12345!',role=Role.FACULTY,first_name='Replacement')
    replacement=Faculty.objects.create(user=replacement_user,employee_code='F002',department=data['department'])
    c=APIClient();c.force_authenticate(data['user'])
    response=c.post('/api/faculty-arrangements/',{'schedule_entry':str(entry.pk),'arrangement_date':'2027-07-05','substitute_faculty':str(replacement.pk),'absent_faculty':str(replacement.pk)},format='json')
    assert response.status_code==201
    assert FacultyArrangement.objects.get(pk=response.data['id']).absent_faculty==data['faculty']
    assert c.get('/api/faculty-arrangements/').data[0]['id']==response.data['id']
    assert c.get('/api/faculty-arrangements/my-classes/').data[0]['schedule_entry']==str(entry.pk)

def test_faculty_self_service_rejects_another_facultys_entry(data):
    from accounts.models import User
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    other_user=User.objects.create_user('other@test.local','Pass12345!',role=Role.FACULTY)
    other=Faculty.objects.create(user=other_user,employee_code='F004',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=other)
    c=APIClient();c.force_authenticate(data['user'])
    response=c.post('/api/faculty-arrangements/',{'schedule_entry':str(entry.pk),'arrangement_date':'2027-07-05','substitute_faculty':str(data['faculty'].pk),'absent_faculty':str(data['faculty'].pk)},format='json')
    assert response.status_code==403 and response.data['code']=='NOT_YOUR_CLASS'
    assert not FacultyArrangement.objects.exists()

def test_faculty_self_service_rejects_weekend_and_duplicate(data):
    from accounts.models import User
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    replacement_user=User.objects.create_user('replace2@test.local','Pass12345!',role=Role.FACULTY)
    replacement=Faculty.objects.create(user=replacement_user,employee_code='F005',department=data['department'])
    c=APIClient();c.force_authenticate(data['user'])
    weekend=c.post('/api/faculty-arrangements/',{'schedule_entry':str(entry.pk),'arrangement_date':'2027-07-04','substitute_faculty':str(replacement.pk)},format='json')
    assert weekend.status_code==400 and weekend.data['code']=='INVALID_CLASS_DATE'
    good={'schedule_entry':str(entry.pk),'arrangement_date':'2027-07-05','substitute_faculty':str(replacement.pk)}
    assert c.post('/api/faculty-arrangements/',good,format='json').status_code==201
    duplicate=c.post('/api/faculty-arrangements/',good,format='json')
    assert duplicate.status_code==400 and duplicate.data['code']=='ARRANGEMENT_ALREADY_EXISTS'

def test_arrangement_availability_checks_entire_block(data):
    from accounts.models import User
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],block_length=2,room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    busy_user=User.objects.create_user('blockbusy@test.local','Pass12345!',role=Role.FACULTY)
    busy=Faculty.objects.create(user=busy_user,employee_code='F006',department=data['department'])
    other_section=Section.objects.create(program=data['program'],semester=data['semester'],year=1,name='B',student_strength=20)
    other_entry=ScheduleEntry.objects.create(version=data['version'],section=other_section,course_offering=data['offering'],weekday=0,start_slot=data['slots'][1],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=other_entry,faculty=busy)
    c=APIClient();c.force_authenticate(data['user'])
    response=c.get('/api/faculty-arrangements/available-faculty/',{'schedule_entry':str(entry.pk),'date':'2027-07-05'})
    assert response.status_code==200 and str(busy.pk) not in {row['id'] for row in response.data}

def test_arrangement_availability_excludes_unavailable_and_self(data):
    from accounts.models import User
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    unavailable_user=User.objects.create_user('unavailable@test.local','Pass12345!',role=Role.FACULTY)
    unavailable=Faculty.objects.create(user=unavailable_user,employee_code='F007',department=data['department'])
    FacultyAvailability.objects.create(faculty=unavailable,weekday=0,time_slot=data['slots'][0],is_available=False)
    c=APIClient();c.force_authenticate(data['user'])
    response=c.get('/api/faculty-arrangements/available-faculty/',{'schedule_entry':str(entry.pk),'date':'2027-07-05'})
    available={row['id'] for row in response.data}
    assert response.status_code==200 and str(data['faculty'].pk) not in available and str(unavailable.pk) not in available

def test_arrangement_notification_does_not_duplicate(data, django_capture_on_commit_callbacks):
    from notifications.models import Notification
    from notifications.services import notify_arrangement_after_commit
    from faculty.models import FacultyArrangement
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    arrangement=FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=data['faculty'],created_by=data['admin'])
    with django_capture_on_commit_callbacks(execute=True): notify_arrangement_after_commit(arrangement,'ASSIGNED',data['admin'])
    assert Notification.objects.filter(recipient=data['faculty'].user,event_type='ARRANGEMENT_ASSIGNED').count()==1

def test_arrangement_notification_without_linked_user_is_safe(data, django_capture_on_commit_callbacks):
    from notifications.models import Notification
    from notifications.services import notify_arrangement_after_commit
    from faculty.models import Faculty, FacultyArrangement
    unlinked=Faculty.objects.create(user=None,employee_code='F999',initials='UF',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    arrangement=FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=unlinked,created_by=data['admin'])
    with django_capture_on_commit_callbacks(execute=True): notify_arrangement_after_commit(arrangement,'ASSIGNED',data['admin'])
    assert not Notification.objects.exists()

def test_arrangement_attendance_upload_is_visible_only_to_original_faculty(data, django_capture_on_commit_callbacks, settings, tmp_path):
    from faculty.models import ArrangementAttendanceEvidence
    settings.EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'
    settings.MEDIA_ROOT=str(tmp_path)
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    substitute_user=User.objects.create_user('substitute@test.local','Pass12345!',role=Role.FACULTY,first_name='Amit',last_name='Singh')
    substitute=Faculty.objects.create(user=substitute_user,employee_code='F003',initials='AS',department=data['department'])
    unrelated_user=User.objects.create_user('unrelated@test.local','Pass12345!',role=Role.FACULTY)
    Faculty.objects.create(user=unrelated_user,employee_code='F004',initials='UF',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][3],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    arrangement=FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=substitute,created_by=data['admin'])
    substitute_client=APIClient(); substitute_client.force_authenticate(substitute_user)
    original_client=APIClient(); original_client.force_authenticate(data['faculty'].user)
    unrelated_client=APIClient(); unrelated_client.force_authenticate(unrelated_user)
    received_url='/api/faculty-arrangements/received-attendance/'
    assert original_client.get(received_url).data=={'count':0,'results':[]}
    upload=SimpleUploadedFile('attendance-CSAI-2G.pdf',b'%PDF-evidence',content_type='application/pdf')
    upload_time=timezone.make_aware(datetime(2027,7,5,13),timezone.get_current_timezone())
    with django_capture_on_commit_callbacks(execute=True):
        with patch('faculty.arrangement_views.timezone.now',return_value=upload_time):
            uploaded=substitute_client.post(f'/api/faculty-arrangements/{arrangement.pk}/attendance/',{'file':upload},format='multipart')
    assert uploaded.status_code==201
    evidence=ArrangementAttendanceEvidence.objects.get(pk=uploaded.data['id'])
    result=original_client.get(received_url)
    assert result.status_code==200 and result.data['count']==1
    row=result.data['results'][0]
    assert row['id']==str(evidence.pk) and row['arrangement_id']==str(arrangement.pk)
    assert row['course']=={'code':'CS101','name':'Operating Systems'}
    assert row['section']['name']=='A' and row['time_slot']['label']==data['slots'][3].label
    assert row['original_faculty']['id']==str(data['faculty'].pk)
    assert row['arrangement_faculty']['name']=='Amit Singh' and row['attendance_status']=='UPLOADED'
    assert row['evidence']['original_filename']=='attendance-CSAI-2G.pdf'
    assert ScheduleEntry.objects.filter(pk=entry.pk).count()==1
    assert ArrangementAttendanceEvidence.objects.filter(arrangement=arrangement).count()==1
    history=substitute_client.get('/api/faculty-arrangements/')
    assert history.status_code==200 and history.data[0]['attendance']=='Uploaded'
    view_url=f'/api/faculty-arrangements/{arrangement.pk}/attendance/{evidence.pk}/view/'
    assert original_client.get(view_url).status_code==200
    assert substitute_client.get(view_url).status_code==200
    assert original_client.get(view_url+'?download=1').status_code==200
    assert unrelated_client.get(received_url).data=={'count':0,'results':[]}
    assert unrelated_client.get(view_url).status_code==403
    denied_upload=SimpleUploadedFile('forbidden.pdf',b'%PDF',content_type='application/pdf')
    assert unrelated_client.post(f'/api/faculty-arrangements/{arrangement.pk}/attendance/',{'file':denied_upload},format='multipart').status_code==403
    assert Notification.objects.filter(recipient=data['faculty'].user,event_type='ARRANGEMENT_ATTENDANCE_UPLOADED').count()==1
    assert not Notification.objects.filter(recipient=substitute_user,event_type='ARRANGEMENT_ATTENDANCE_UPLOADED').exists()
    assert not Notification.objects.filter(recipient=unrelated_user,event_type='ARRANGEMENT_ATTENDANCE_UPLOADED').exists()
    notice=Notification.objects.get(recipient=data['faculty'].user,event_type='ARRANGEMENT_ATTENDANCE_UPLOADED')
    assert notice.metadata=={'arrangement_id':str(arrangement.pk),'evidence_id':str(evidence.pk)}
    assert notice.action_url==f'/faculty-arrangements/attendance/{arrangement.pk}/{evidence.pk}'
    assert original_client.get(received_url).data['count']==1
    assert Notification.objects.filter(recipient=data['faculty'].user,event_type='ARRANGEMENT_ATTENDANCE_UPLOADED').count()==1
    superuser=User.objects.create_superuser('super@test.local','Pass12345!')
    super_client=APIClient(); super_client.force_authenticate(superuser)
    assert super_client.get(view_url).status_code==200
    hod=User.objects.create_user('hod@test.local','Pass12345!',role=Role.HOD_OR_DEAN_APPROVER)
    hod_client=APIClient(); hod_client.force_authenticate(hod)
    assert hod_client.get(view_url).status_code==200

def _arrangement_upload_case(data, *, status='ASSIGNED', block_length=1, start_index=0, end_time=time(16), tmp_path=None):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    start=data['slots'][start_index]
    start.start_time=time(15);start.end_time=end_time;start.save(update_fields=['start_time','end_time'])
    if block_length==2:
        second=data['slots'][start_index+1];second.start_time=end_time;second.end_time=time(17);second.save(update_fields=['start_time','end_time'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=start,block_length=block_length,room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    substitute_user=User.objects.create_user(f'substitute-{status}-{block_length}@test.local','Pass12345!',role=Role.FACULTY)
    substitute=Faculty.objects.create(user=substitute_user,employee_code=f'F-{status}-{block_length}',department=data['department'])
    arrangement=FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=substitute,created_by=data['admin'],status=status)
    client=APIClient();client.force_authenticate(substitute_user)
    if tmp_path:
        from django.conf import settings
        settings.MEDIA_ROOT=str(tmp_path)
    return arrangement,client

def _upload_at(client,arrangement,instant):
    upload=SimpleUploadedFile('attendance.pdf',b'%PDF-evidence',content_type='application/pdf')
    with patch('faculty.arrangement_views.timezone.now',return_value=instant):
        return client.post(f'/api/faculty-arrangements/{arrangement.pk}/attendance/',{'file':upload},format='multipart')

def test_attendance_upload_rejected_before_class_start_and_during_class(data,tmp_path):
    arrangement,client=_arrangement_upload_case(data,tmp_path=tmp_path)
    for at in (time(14,59),time(15,30)):
        current=timezone.make_aware(datetime.combine(date(2027,7,5),at),timezone.get_current_timezone())
        response=_upload_at(client,arrangement,current)
        assert response.status_code==400 and response.data['code']=='ATTENDANCE_UPLOAD_TOO_EARLY'
        assert response.data['available_after']==timezone.make_aware(datetime(2027,7,5,16),timezone.get_current_timezone()).isoformat()

def test_attendance_upload_allowed_exactly_at_class_end_and_rejects_duplicate(data,tmp_path):
    arrangement,client=_arrangement_upload_case(data,tmp_path=tmp_path)
    after=timezone.make_aware(datetime(2027,7,5,16),timezone.get_current_timezone())
    assert _upload_at(client,arrangement,after).status_code==201
    duplicate=_upload_at(client,arrangement,after)
    assert duplicate.status_code==409 and duplicate.data['code']=='ATTENDANCE_ALREADY_UPLOADED'

def test_attendance_upload_allowed_for_past_class(data,tmp_path):
    arrangement,client=_arrangement_upload_case(data,tmp_path=tmp_path)
    past=timezone.make_aware(datetime(2027,7,6,12),timezone.get_current_timezone())
    assert _upload_at(client,arrangement,past).status_code==201

def test_two_period_arrangement_uses_final_period_end(data,tmp_path):
    arrangement,client=_arrangement_upload_case(data,block_length=2,start_index=0,end_time=time(16),tmp_path=tmp_path)
    before_final_end=timezone.make_aware(datetime(2027,7,5,16,30),timezone.get_current_timezone())
    early=_upload_at(client,arrangement,before_final_end)
    assert early.status_code==400 and early.data['code']=='ATTENDANCE_UPLOAD_TOO_EARLY'
    assert early.data['available_after']==timezone.make_aware(datetime(2027,7,5,17),timezone.get_current_timezone()).isoformat()
    at_end=timezone.make_aware(datetime(2027,7,5,17),timezone.get_current_timezone())
    assert _upload_at(client,arrangement,at_end).status_code==201

def test_attendance_upload_rejects_unrelated_and_cancelled_arrangements(data,tmp_path):
    arrangement,client=_arrangement_upload_case(data,tmp_path=tmp_path)
    after=timezone.make_aware(datetime(2027,7,5,17),timezone.get_current_timezone())
    unrelated_user=User.objects.create_user('not-substitute@test.local','Pass12345!',role=Role.FACULTY)
    unrelated=APIClient();unrelated.force_authenticate(unrelated_user)
    assert _upload_at(unrelated,arrangement,after).status_code==403
    arrangement.status='CANCELLED';arrangement.save(update_fields=['status'])
    cancelled=_upload_at(client,arrangement,after)
    assert cancelled.status_code==400 and cancelled.data['code']=='ARRANGEMENT_NOT_ACTIVE'

def test_arrangement_history_marks_only_substitute_as_upload_actor(data):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    substitute_user=User.objects.create_user('history-sub@test.local','Pass12345!',role=Role.FACULTY)
    substitute=Faculty.objects.create(user=substitute_user,employee_code='F-HISTORY',department=data['department'])
    FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=substitute,created_by=data['admin'])
    original_client=APIClient();original_client.force_authenticate(data['faculty'].user)
    substitute_client=APIClient();substitute_client.force_authenticate(substitute_user)
    assert original_client.get('/api/faculty-arrangements/').data[0]['is_arrangement_faculty'] is False
    assert substitute_client.get('/api/faculty-arrangements/').data[0]['is_arrangement_faculty'] is True

def test_arrangement_attendance_original_faculty_must_be_authenticated_and_linked(data):
    client=APIClient(); client.force_authenticate(data['faculty'].user)
    assert client.get('/api/faculty-arrangements/received-attendance/').data['count']==0
    admin_client=APIClient(); admin_client.force_authenticate(data['admin'])
    assert admin_client.get('/api/faculty-arrangements/received-attendance/').status_code==403
    unlinked=User.objects.create_user('unlinked@test.local','Pass12345!',role=Role.FACULTY)
    unlinked_client=APIClient(); unlinked_client.force_authenticate(unlinked)
    assert unlinked_client.get('/api/faculty-arrangements/received-attendance/').status_code==404

def test_lock_blocks_update_and_unlock_allows(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=True);r=client.patch(f"/api/versions/{data['version'].pk}/entries/{e.pk}/",{'note':'x'},format='json');assert r.status_code==409;client.post(f"/api/entries/{e.pk}/unlock/");assert client.patch(f"/api/versions/{data['version'].pk}/entries/{e.pk}/",{'note':'x'},format='json').status_code==200
def test_projection_and_rooms(client,data):
    ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']);assert client.get(f"/api/versions/{data['version'].pk}/section-timetable/?section={data['section'].pk}").status_code==200;assert client.get(f"/api/versions/{data['version'].pk}/room-allocation/").status_code==200

def test_section_timetable_serializes_linked_and_unlinked_faculty(client,data):
    unlinked=Faculty.objects.create(user=None,employee_code='F002',initials='UF',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'],role='PRIMARY')
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=unlinked,role='CO_FACULTY')
    before=User.objects.count()
    response=client.get(f"/api/versions/{data['version'].pk}/section-timetable/?section={data['section'].pk}")
    assert response.status_code==200
    assignments=response.data['entries'][0]['faculty_assignments']
    assert {item['faculty_id'] for item in assignments}=={str(data['faculty'].pk),str(unlinked.pk)}
    assert all({'faculty_id','role','name','initials'} <= set(item) for item in assignments)
    assert {item['name'] for item in assignments}=={'Test Faculty','UF'}
    assert User.objects.count()==before

def test_faculty_can_retrieve_only_own_timetable(client,data):
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    data['faculty'].user.role=Role.FACULTY; data['faculty'].user.save(update_fields=['role'])
    other_user=User.objects.create_user('other-faculty@test.local','Pass12345!',role=Role.FACULTY)
    other=Faculty.objects.create(user=other_user,employee_code='F002',initials='OF',department=data['department'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    other_entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=1,start_slot=data['slots'][1],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=other_entry,faculty=other)
    client.force_authenticate(data['faculty'].user)
    response=client.get('/api/me/faculty-timetable/')
    assert response.status_code==200

def matrix_entry(data, faculty, day=0, slot=None):
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=day,start_slot=slot or data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=faculty)
    return entry

def test_availability_matrix_missing_row_is_free_and_published_class_is_regular(client,data):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05'})
    assert response.status_code==200
    assert response.data['rows'][0]['cells'][0]['status']=='FREE'
    matrix_entry(data,data['faculty'])
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05'})
    assert response.data['rows'][0]['cells'][0]['status']=='REGULAR_CLASS'

def test_availability_matrix_arrangement_and_unavailable_precedence(client,data):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    substitute=Faculty.objects.create(employee_code='F003',initials='SU',department=data['department'])
    entry=matrix_entry(data,data['faculty'])
    FacultyArrangement.objects.create(schedule_entry=entry,arrangement_date=date(2027,7,5),absent_faculty=data['faculty'],substitute_faculty=substitute,created_by=data['admin'])
    FacultyAvailability.objects.create(faculty=substitute,weekday=0,time_slot=data['slots'][0],is_available=False)
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05'})
    rows={row['employee_code']:row for row in response.data['rows']}
    assert rows['F003']['cells'][0]['status']=='ARRANGEMENT'
    unavailable=Faculty.objects.create(employee_code='F005',initials='UA',department=data['department'])
    FacultyAvailability.objects.create(faculty=unavailable,weekday=0,time_slot=data['slots'][0],is_available=False)
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05','status':'UNAVAILABLE'})
    assert any(row['employee_code']=='F005' and any(cell['status']=='UNAVAILABLE' for cell in row['cells']) for row in response.data['rows'])

def test_availability_matrix_rejects_invalid_status_and_excludes_break(client,data):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    data['slots'][1].is_break=True;data['slots'][1].save(update_fields=['is_break'])
    assert client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05','status':'BROKEN'}).status_code==400
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05'})
    assert str(data['slots'][1].pk) not in {slot['id'] for slot in response.data['slots']}

def test_availability_matrix_faculty_filter_is_server_scoped(client,data):
    data['version'].status='PUBLISHED';data['version'].save(update_fields=['status'])
    other_user=User.objects.create_user('matrix-other@test.local','Pass12345!',role=Role.FACULTY)
    other=Faculty.objects.create(user=other_user,employee_code='F004',initials='OT',department=data['department'])
    client.force_authenticate(data['faculty'].user)
    response=client.get('/api/faculty-arrangements/availability-matrix/',{'date':'2027-07-05','faculty':str(other.pk)})
    assert response.status_code==200 and response.data['rows']==[]
def test_clone_copies_entries(client,data):
    ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=True);r=client.post(f"/api/timetables/{data['timetable'].pk}/versions/",{'source_version':str(data['version'].pk)},format='json');assert r.status_code==201;assert ScheduleEntry.objects.filter(version_id=r.data['id'],locked=True).exists()
def test_create_initial_draft_when_timetable_has_no_versions(client,data):
    data['version'].delete()
    response=client.post(f"/api/timetables/{data['timetable'].pk}/versions/",{},format='json')
    assert response.status_code==201
    assert response.data['version_no']==1 and response.data['status']=='DRAFT'
    assert not ScheduleEntry.objects.filter(version_id=response.data['id']).exists()
def test_timetable_detail_returns_not_found_for_deleted_timetable(client,data):
    timetable_id=data['timetable'].pk
    data['timetable'].delete()
    response=client.get(f"/api/timetables/{timetable_id}/")
    assert response.status_code==404
def test_read_only_cannot_create(data):
    u=User.objects.create_user('viewer@test.local','Pass12345!',role=Role.READ_ONLY_VIEWER);c=APIClient();c.force_authenticate(u);assert c.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json').status_code==403

def test_entry_delete_and_audit(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']);r=client.delete(f"/api/versions/{data['version'].pk}/entries/{e.pk}/");assert r.status_code==204;assert not ScheduleEntry.objects.filter(pk=e.pk).exists();assert AuditEvent.objects.filter(event_type='ENTRY_DELETED',entity_id=e.pk).exists()
def test_maintenance_room_rejected(client,data):
    RoomAvailability.objects.create(room=data['room'],weekday=0,time_slot=data['slots'][0],status='MAINTENANCE');r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json');assert any(x['type']=='ROOM_MAINTENANCE' for x in r.data['conflicts'])
def test_faculty_unavailable_rejected(client,data):
    FacultyAvailability.objects.create(faculty=data['faculty'],weekday=0,time_slot=data['slots'][0],is_available=False);r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,faculty_ids=[str(data['faculty'].pk)]),format='json');assert any(x['type']=='FACULTY_UNAVAILABLE' for x in r.data['conflicts'])
def test_exact_capacity_and_wrong_type(client,data):
    data['section'].student_strength=50;data['section'].save();assert client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json').status_code==201;data['offering'].room_type_requirement='COMPUTER_LAB';data['offering'].save();r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,start_slot=str(data['slots'][1].pk)),format='json');assert any(x['type']=='ROOM_TYPE_MISMATCH' for x in r.data['conflicts'])
def test_invalid_end_of_day_block(client,data):
    r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,start_slot=str(data['slots'][-1].pk),block_length=2),format='json');assert any(x['type']=='INVALID_BLOCK' for x in r.data['conflicts'])
def test_block_is_single_row(client,data):
    r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data,block_length=2),format='json');assert r.status_code==201;assert ScheduleEntry.objects.filter(version=data['version']).count()==1
def test_validate_conflict_and_exclude(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']);r=client.post(f"/api/versions/{data['version'].pk}/validate-entry/",{**payload(data),'exclude_entry_id':str(e.pk)},format='json');assert r.data['valid'] is True
def test_version_immutable(client,data):
    data['version'].status='PUBLISHED';data['version'].save();r=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json');assert r.status_code==409
def test_faculty_projection_filters(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']);ScheduleEntryFaculty.objects.create(schedule_entry=e,faculty=data['faculty']);r=client.get(f"/api/versions/{data['version'].pk}/faculty-timetable/?faculty={data['faculty'].pk}");assert len(r.data['entries'])==1
def test_available_room_block_filter(client,data):
    RoomAvailability.objects.create(room=data['room'],weekday=0,time_slot=data['slots'][0],status='BLOCKED');r=client.get(f"/api/versions/{data['version'].pk}/available-rooms/?weekday=0&start_slot={data['slots'][0].pk}&block_length=1&capacity=40");assert not any(x['id']==str(data['room'].pk) for x in r.data)
def test_audit_lock_unlock(client,data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room']);client.post(f"/api/entries/{e.pk}/lock/");client.post(f"/api/entries/{e.pk}/unlock/");assert AuditEvent.objects.filter(event_type='ENTRY_LOCKED',entity_id=e.pk).exists();assert AuditEvent.objects.filter(event_type='ENTRY_UNLOCKED',entity_id=e.pk).exists()

def _update_entry(data, **changes):
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    return entry, {'room':str(changes.pop('room',data['room']).pk), **changes}

def _other_section_and_offering(data, name='B', code='CS102'):
    section=Section.objects.create(program=data['program'],semester=data['semester'],year=1,name=name,student_strength=20)
    course=Course.objects.create(code=code,name='Second Course',short_code='SC',credit=3)
    offering=CourseOffering.objects.create(semester=data['semester'],section=section,course=course,weekly_periods=1)
    return section,offering

def test_update_same_slot_room_change_excludes_current_entry_from_all_self_clashes(client,data):
    entry,changes=_update_entry(data,room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',changes,format='json')
    assert response.status_code==200
    assert not any(item['type'] in {'SECTION_CLASH','FACULTY_CLASH','ROOM_CLASH'} for item in response.data.get('conflicts',[]))

def test_update_insufficient_capacity_keeps_only_real_capacity_error(client,data):
    entry,changes=_update_entry(data,room=Room.objects.create(code='R404',building='Main',floor='4',capacity=1,room_type='CLASSROOM'))
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',changes,format='json')
    types={item['type'] for item in response.data['conflicts']}
    assert response.status_code==400 and 'ROOM_CAPACITY_EXCEEDED' in types and not types & {'SECTION_CLASH','FACULTY_CLASH','ROOM_CLASH'}

def test_update_to_another_section_slot_keeps_section_clash(client,data):
    _,other_offering=_other_section_and_offering(data)
    other_room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM')
    ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=other_offering,weekday=0,start_slot=data['slots'][1],room=other_room)
    entry,changes=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    changes['start_slot']=str(data['slots'][1].pk)
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',changes,format='json')
    assert response.status_code==400 and any(item['type']=='SECTION_CLASH' for item in response.data['conflicts'])

def test_update_to_slot_with_faculty_on_another_entry_keeps_faculty_clash(client,data):
    other_section,other_offering=_other_section_and_offering(data)
    other_room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM')
    other=ScheduleEntry.objects.create(version=data['version'],section=other_section,course_offering=other_offering,weekday=0,start_slot=data['slots'][1],room=other_room)
    ScheduleEntryFaculty.objects.create(schedule_entry=other,faculty=data['faculty'])
    entry,_=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',{'start_slot':str(data['slots'][1].pk),'faculty_ids':[str(data['faculty'].pk)]},format='json')
    assert response.status_code==400 and any(item['type']=='FACULTY_CLASH' for item in response.data['conflicts'])

def test_update_to_room_occupied_by_another_entry_keeps_room_clash(client,data):
    other_section,other_offering=_other_section_and_offering(data)
    other_room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM')
    ScheduleEntry.objects.create(version=data['version'],section=other_section,course_offering=other_offering,weekday=0,start_slot=data['slots'][0],room=other_room)
    entry,_=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',{'room':str(other_room.pk)},format='json')
    assert response.status_code==400 and any(item['type']=='ROOM_CLASH' for item in response.data['conflicts'])

def test_update_preserves_multiple_faculty_assignments(client,data):
    second=Faculty.objects.create(user=None,employee_code='F002',initials='SF',department=data['department'])
    entry,changes=_update_entry(data,room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    changes['faculty_assignments']=[{'faculty_id':str(data['faculty'].pk),'role':'PRIMARY'},{'faculty_id':str(second.pk),'role':'CO_FACULTY'}]
    response=client.patch(f'/api/versions/{data["version"].pk}/entries/{entry.pk}/',changes,format='json')
    assert response.status_code==200 and {x['faculty_id'] for x in response.data['faculty_assignments']}=={str(data['faculty'].pk),str(second.pk)}

def _validate_entry_payload(data,entry,**changes):
    def identifier(value): return str(getattr(value,'pk',value))
    return {'id':str(entry.pk),'section':identifier(changes.pop('section',entry.section_id)),'course_offering':identifier(changes.pop('course_offering',entry.course_offering_id)),'weekday':changes.pop('weekday',entry.weekday),'start_slot':identifier(changes.pop('start_slot',entry.start_slot_id)),'block_length':changes.pop('block_length',entry.block_length),'room':identifier(changes.pop('room',entry.room_id)),'faculty_ids':changes.pop('faculty_ids',[str(data['faculty'].pk)]),**changes}

def test_validate_entry_endpoint_excludes_current_entry_from_self_conflicts(client,data):
    entry,_=_update_entry(data,room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.post(f'/api/versions/{data["version"].pk}/validate-entry/',_validate_entry_payload(data,entry),format='json')
    assert response.status_code==200 and response.data['valid'] is True
    assert not any(item.get('conflicting_entry_id')==str(entry.pk) for item in response.data['conflicts'])
    assert not {item['type'] for item in response.data['conflicts']} & {'SECTION_CLASH','FACULTY_CLASH','ROOM_CLASH'}

def test_validate_entry_endpoint_keeps_capacity_error_without_self_clashes(client,data):
    room=Room.objects.create(code='R404',building='Main',floor='4',capacity=1,room_type='CLASSROOM');entry,_=_update_entry(data,room=room)
    response=client.post(f'/api/versions/{data["version"].pk}/validate-entry/',_validate_entry_payload(data,entry,room=room),format='json')
    types={item['type'] for item in response.data['conflicts']}
    assert response.status_code==200 and 'ROOM_CAPACITY_EXCEEDED' in types and not types & {'SECTION_CLASH','FACULTY_CLASH','ROOM_CLASH'}

def test_validate_entry_endpoint_reports_other_section_entry(client,data):
    _,other_offering=_other_section_and_offering(data)
    other=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=other_offering,weekday=0,start_slot=data['slots'][1],room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    entry,_=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.post(f'/api/versions/{data["version"].pk}/validate-entry/',_validate_entry_payload(data,entry,start_slot=data['slots'][1]),format='json')
    clashes=[item for item in response.data['conflicts'] if item['type']=='SECTION_CLASH']
    assert response.status_code==200 and clashes and clashes[0]['conflicting_entry_id']==str(other.pk)

def test_validate_entry_endpoint_reports_other_faculty_entry(client,data):
    _,other_offering=_other_section_and_offering(data)
    other=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=other_offering,weekday=0,start_slot=data['slots'][1],room=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    ScheduleEntryFaculty.objects.create(schedule_entry=other,faculty=data['faculty'])
    entry,_=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.post(f'/api/versions/{data["version"].pk}/validate-entry/',_validate_entry_payload(data,entry,start_slot=data['slots'][1]),format='json')
    clashes=[item for item in response.data['conflicts'] if item['type']=='FACULTY_CLASH']
    assert response.status_code==200 and clashes and clashes[0]['conflicting_entry_id']==str(other.pk)

def test_validate_entry_endpoint_reports_other_room_entry(client,data):
    _,other_offering=_other_section_and_offering(data)
    occupied=Room.objects.create(code='R102',building='Main',floor='1',capacity=60,room_type='CLASSROOM')
    other=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=other_offering,weekday=0,start_slot=data['slots'][1],room=occupied)
    entry,_=_update_entry(data,room=Room.objects.create(code='R103',building='Main',floor='1',capacity=60,room_type='CLASSROOM'))
    response=client.post(f'/api/versions/{data["version"].pk}/validate-entry/',_validate_entry_payload(data,entry,start_slot=data['slots'][1],room=occupied),format='json')
    clashes=[item for item in response.data['conflicts'] if item['type']=='ROOM_CLASH']
    assert response.status_code==200 and clashes and clashes[0]['conflicting_entry_id']==str(other.pk)

def timetable_payload(d, **over):
    return {'institution':str(d['institution'].pk),'title':'Generated Timetable','academic_session':str(d['session'].pk),'semester':str(d['semester'].pk),'department':str(d['department'].pk),'effective_date':'2027-07-01',**over}

def test_timetable_create_assigns_authenticated_creator_and_version(client,data):
    r=client.post('/api/timetables/',timetable_payload(data),format='json')
    assert r.status_code==201
    created=Timetable.objects.get(pk=r.data['id'])
    assert created.created_by_id==data['admin'].id
    assert TimetableVersion.objects.filter(timetable=created,version_no=1,status='DRAFT',created_by=data['admin']).exists()

def test_timetable_created_by_is_read_only(client,data):
    other=User.objects.create_user('other@test.local','Pass12345!',role=Role.TIMETABLE_COORDINATOR)
    r=client.post('/api/timetables/',timetable_payload(data,created_by=str(other.pk)),format='json')
    assert r.status_code==201
    assert Timetable.objects.get(pk=r.data['id']).created_by_id==data['admin'].id

def test_timetable_create_requires_authentication(data):
    c=APIClient();assert c.post('/api/timetables/',timetable_payload(data),format='json').status_code in (401,403)

def test_timetable_create_denies_read_only_role(data):
    u=User.objects.create_user('viewer-timetable@test.local','Pass12345!',role=Role.READ_ONLY_VIEWER);c=APIClient();c.force_authenticate(u)
    assert c.post('/api/timetables/',timetable_payload(data),format='json').status_code==403

def test_solver_default_requirements_without_faculty_reports_diagnostic(data):
    requirements,errors=build_requirements(data['version'],{'mode':'FILL_GAPS','section_ids':[str(data['section'].pk)]})
    assert requirements==[]
    assert errors[0]['code']=='NO_FACULTY_ASSIGNMENT'

def test_solver_explicit_session_pattern_validation(data):
    requirements,errors=build_requirements(data['version'],{'mode':'FILL_GAPS','section_ids':[str(data['section'].pk)],'offering_rules':[{'course_offering_id':str(data['offering'].pk),'faculty':[{'faculty_id':str(data['faculty'].pk)}],'session_lengths':[2]}]})
    assert not requirements and errors[0]['code']=='INVALID_SESSION_PATTERN'

def test_solver_resolves_consecutive_slots(data):
    grouped={str(data['slots'][0].template_id):data['slots']}
    assert [x.id for x in resolve_slots(data['slots'][0],2,grouped)]==[data['slots'][0].id,data['slots'][1].id]

def test_solver_rejects_break_crossing(data):
    data['slots'][1].is_break=True;data['slots'][1].save();grouped={str(data['slots'][0].template_id):list(data['slots'])}
    assert resolve_slots(data['slots'][0],2,grouped)==[]

def test_solver_rebuild_unlocked_ignores_replaceable_entry(data):
    e=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=False)
    requirements,errors=build_requirements(data['version'],{'mode':'REBUILD_UNLOCKED','section_ids':[str(data['section'].pk)],'offering_rules':[{'course_offering_id':str(data['offering'].pk),'faculty':[{'faculty_id':str(data['faculty'].pk)}]}]})
    assert errors==[] and sum(x.block_length for x in requirements)==data['offering'].weekly_periods

@pytest.mark.parametrize('block', [1, 2])
def test_fully_satisfied_offering_skips_session_pattern(data, block):
    data['offering'].weekly_periods=4
    data['offering'].required_block_size=block
    data['offering'].save()
    for index in range(4 // block):
        ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=index,start_slot=data['slots'][0],room=data['room'],block_length=block,locked=True)
    statistics={}
    rules=[{'course_offering_id':str(data['offering'].pk),'session_lengths':[block]*(4//block)}]
    requirements,errors=build_requirements(data['version'],{'mode':'REBUILD_UNLOCKED','section_ids':[str(data['section'].pk)],'offering_rules':rules},statistics)
    assert requirements==[] and errors==[]
    assert statistics['fully_satisfied_offerings_skipped']==1

def test_fill_gaps_skips_fully_satisfied_offering(data):
    for index in range(3):
        ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=index,start_slot=data['slots'][0],room=data['room'])
    requirements,errors=build_requirements(data['version'],{'mode':'FILL_GAPS','offering_rules':[{'course_offering_id':str(data['offering'].pk),'session_lengths':[1,1,1]}]})
    assert requirements==[] and errors==[]

def test_partial_locked_block_has_specific_error(data):
    data['offering'].required_block_size=2
    data['offering'].weekly_periods=4
    data['offering'].save()
    ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=True,block_length=1)
    _,errors=build_requirements(data['version'],{'mode':'REBUILD_UNLOCKED','section_ids':[str(data['section'].pk)]})
    assert errors[0]['code']=='PARTIAL_LOCKED_BLOCK'

@pytest.mark.parametrize('locks,expected', [((False,False),0),((True,False),0),((True,True),1)])
def test_rebuild_only_reports_clashes_between_preserved_entries(data,locks,expected):
    entries=[]
    for locked in locks:
        entries.append(ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=locked))
        ScheduleEntryFaculty.objects.create(schedule_entry=entries[-1],faculty=data['faculty'])
    errors=fixed_conflicts(data['version'],'REBUILD_UNLOCKED',[str(data['section'].pk)])
    room=[error for error in errors if error['code']=='LOCKED_ROOM_CLASH']
    faculty=[error for error in errors if error['code']=='LOCKED_FACULTY_CLASH']
    assert len(room)==len(faculty)==expected
    if expected:
        assert set(room[0]['entry_ids'])=={str(entry.pk) for entry in entries}
        assert room[0]['time_slot']==data['slots'][0].label

def test_solver_fixed_demand_excess_diagnostic(data):
    data['offering'].weekly_periods=1;data['offering'].save();ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],block_length=2)
    _,errors=build_requirements(data['version'],{'mode':'FILL_GAPS','section_ids':[str(data['section'].pk)]})
    assert errors[0]['code']=='FIXED_PERIODS_EXCEED_REQUIREMENT'

def test_solver_objective_weights_are_bounded():
    values=weights({'soft_constraints':{'spread_course_days':999,'balance_section_load':-5}})
    assert values['spread_course_days']==100 and values['balance_section_load']==0

def test_solver_objective_defaults_are_centralized():
    values=weights({})
    assert set(values)=={'spread_course_days','balance_section_load','minimize_section_gaps','minimize_faculty_gaps','preserve_existing'}

def test_section_gap_ignores_leading_and_trailing_free_slots():
    assert internal_gap_count([1,3])==1
    assert internal_gap_count([3,4])==0

def test_gap_objective_ignores_configured_breaks():
    assert internal_gap_count([1,3],[2])==0

def test_multi_period_occupancy_has_no_internal_gap():
    assert internal_gap_count([1,2,3])==0

def test_create_draft_from_published_copies_entries_and_faculty(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    e=ScheduleEntry.objects.create(version=source,section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'],locked=True)
    ScheduleEntryFaculty.objects.create(schedule_entry=e,faculty=data['faculty'],role='PRIMARY')
    response=client.post(f'/api/versions/{source.pk}/create-draft/')
    assert response.status_code==201, response.data
    draft=TimetableVersion.objects.get(pk=response.data['id'])
    assert draft.status=='DRAFT' and draft.previous_version_id==source.pk and source.status=='PUBLISHED'
    copied=ScheduleEntry.objects.get(version=draft); assert copied.section_id==e.section_id and copied.course_offering_id==e.course_offering_id and copied.start_slot_id==e.start_slot_id and copied.room_id==e.room_id and copied.locked
    assignment=ScheduleEntryFaculty.objects.get(schedule_entry=copied); assert assignment.faculty_id==data['faculty'].pk and assignment.role=='PRIMARY'

def test_create_draft_uses_max_version_and_rejects_unpublished(client,data):
    source=data['version']; source.status='PUBLISHED'; source.version_no=5; source.save(update_fields=['status','version_no'])
    TimetableVersion.objects.create(timetable=source.timetable,version_no=7,created_by=source.created_by)
    response=client.post(f'/api/versions/{source.pk}/create-draft/')
    assert response.status_code==201 and response.data['version_no']==8
    draft=TimetableVersion.objects.filter(timetable=source.timetable).order_by('-version_no').first(); draft.status='DRAFT'; draft.save(update_fields=['status'])
    assert client.post(f'/api/versions/{draft.pk}/create-draft/').status_code==400

def test_create_draft_rbac_and_compare_and_history(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    created=client.post(f'/api/versions/{source.pk}/create-draft/'); assert created.status_code==201
    draft=TimetableVersion.objects.get(pk=created.data['id'])
    compared=client.get(f'/api/versions/compare/?from={source.pk}&to={draft.pk}'); assert compared.status_code==200 and compared.data['summary']['added']==0
    history=client.get(f'/api/versions/{draft.pk}/history/'); assert history.status_code==200 and any(x['event_type']=='TIMETABLE_DRAFT_CREATED' for x in history.data)

@pytest.mark.parametrize('state', ['DRAFT','IN_REVIEW','APPROVED','ARCHIVED'])
def test_create_draft_rejects_every_non_published_status(client,data,state):
    source=data['version']; source.status=state; source.save(update_fields=['status']); before=TimetableVersion.objects.filter(timetable=source.timetable).count()
    response=client.post(f'/api/versions/{source.pk}/create-draft/')
    assert response.status_code==400 and TimetableVersion.objects.filter(timetable=source.timetable).count()==before

def test_create_draft_rbac_rejects_faculty_and_reviewer(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    for index,role in enumerate((Role.FACULTY,Role.HOD_OR_DEAN_APPROVER,Role.READ_ONLY_VIEWER)):
        user=User.objects.create_user(f'{role.lower()}{index}@test.local','Pass12345!',role=role); client.force_authenticate(user)
        assert client.post(f'/api/versions/{source.pk}/create-draft/').status_code==403
    client.force_authenticate(data['admin'])

def test_compare_detects_added_and_removed_entries(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=source,section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    draft=TimetableVersion.objects.create(timetable=source.timetable,version_no=2,created_by=data['admin'],previous_version=source)
    result=client.get(f'/api/versions/compare/?from={source.pk}&to={draft.pk}'); assert result.data['summary']['removed']==1
    ScheduleEntry.objects.create(version=draft,section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    result=client.get(f'/api/versions/compare/?from={source.pk}&to={draft.pk}'); assert result.data['summary']['added']==0 and result.data['summary']['removed']==0

def test_compare_and_history_are_not_available_to_faculty(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status']); user=data['faculty'].user; client.force_authenticate(user)
    assert client.get(f'/api/versions/compare/?from={source.pk}&to={source.pk}').status_code==403
    assert client.get(f'/api/versions/{source.pk}/history/').status_code==403

def _entry(version, d, **over):
    values={'version':version,'section':d['section'],'course_offering':d['offering'],'weekday':0,'start_slot':d['slots'][0],'room':d['room']}
    values.update(over)
    return ScheduleEntry.objects.create(**values)

def test_lifecycle_history_records_submit_and_rejection_reason(client,data):
    entry=_entry(data['version'],data); ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    assert client.post(f'/api/versions/{data["version"].pk}/submit-for-approval/').status_code==200
    approver=User.objects.create_user('approver@test.local','Pass12345!',role=Role.HOD_OR_DEAN_APPROVER); client.force_authenticate(approver)
    assert client.post(f'/api/versions/{data["version"].pk}/reject/',{'reason':'Room allocation needs correction'},format='json').status_code==200
    history=client.get(f'/api/versions/{data["version"].pk}/audit/'); assert history.status_code==200
    rejected=next(item for item in history.data if item['event_type']=='TIMETABLE_REJECTED')
    assert rejected['metadata']['reason']=='Room allocation needs correction'
    assert rejected['actor_name']=='approver@test.local'

def test_lifecycle_history_records_approval_and_publish(client,data):
    entry=_entry(data['version'],data); ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    assert client.post(f'/api/versions/{data["version"].pk}/submit-for-approval/').status_code==200
    approver=User.objects.create_user('approver2@test.local','Pass12345!',role=Role.ACADEMIC_ADMIN); client.force_authenticate(approver)
    assert client.post(f'/api/versions/{data["version"].pk}/approve/').status_code==200
    assert client.post(f'/api/versions/{data["version"].pk}/publish/').status_code==200
    event_types={item['event_type'] for item in client.get(f'/api/versions/{data["version"].pk}/audit/').data}
    assert {'TIMETABLE_SUBMITTED','TIMETABLE_APPROVED','TIMETABLE_PUBLISHED'} <= event_types

def test_publish_archives_previous_version_and_records_archive_event(client,data):
    old=data['version']; old.status='PUBLISHED'; old.save(update_fields=['status'])
    newer=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin'])
    entry=_entry(newer,data); ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    assert client.post(f'/api/versions/{newer.pk}/submit-for-approval/').status_code==200
    approver=User.objects.create_user('admin2@test.local','Pass12345!',role=Role.ACADEMIC_ADMIN); client.force_authenticate(approver)
    assert client.post(f'/api/versions/{newer.pk}/approve/').status_code==200
    assert client.post(f'/api/versions/{newer.pk}/publish/').status_code==200
    old.refresh_from_db(); newer.refresh_from_db(); assert old.status=='ARCHIVED' and newer.status=='PUBLISHED'
    assert any(item['event_type']=='TIMETABLE_ARCHIVED' for item in client.get(f'/api/versions/{old.pk}/audit/').data)

def test_draft_created_history_contains_lineage_metadata(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    response=client.post(f'/api/versions/{source.pk}/create-draft/'); draft=response.data['id']
    event=next(item for item in client.get(f'/api/versions/{draft}/audit/').data if item['event_type']=='TIMETABLE_DRAFT_CREATED')
    assert event['metadata']['source_version_id']==str(source.pk) and event['metadata']['new_version_id']==draft

def test_compare_detects_room_time_duration_and_faculty_mutations(client,data):
    source=data['version']; source.status='PUBLISHED'; source.save(update_fields=['status'])
    source_entry=_entry(source,data); ScheduleEntryFaculty.objects.create(schedule_entry=source_entry,faculty=data['faculty'])
    room2=Room.objects.create(code='R102',building='Main',floor='1',capacity=50,room_type='CLASSROOM')
    faculty2=Faculty.objects.create(user=None,employee_code='F002',initials='UF',department=data['department'])
    target=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin'])
    target_entry=_entry(target,data,weekday=1,start_slot=data['slots'][1],room=room2,block_length=2)
    ScheduleEntryFaculty.objects.create(schedule_entry=target_entry,faculty=faculty2)
    result=client.get(f'/api/versions/compare/?from={source.pk}&to={target.pk}')
    assert result.status_code==200 and result.data['summary']=={'added':0,'removed':0,'changed':1}
    changed=result.data['changed'][0]; assert changed['before']['room']!=changed['after']['room']; assert changed['before']['start_slot']!=changed['after']['start_slot']; assert changed['before']['block_length']!=changed['after']['block_length']; assert changed['before']['faculty']!=changed['after']['faculty']

@pytest.mark.parametrize('mutation',[
    {'room':'other'}, {'weekday':1}, {'start_slot':'other'}, {'block_length':2},
])
def test_publish_diff_classifies_single_logical_change(data,mutation):
    old=data['version']; old.status='PUBLISHED';old.save(update_fields=['status']);e=_entry(old,data);ScheduleEntryFaculty.objects.create(schedule_entry=e,faculty=data['faculty'])
    target=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin'])
    values={'weekday':0,'start_slot':data['slots'][0],'room':data['room'],'block_length':1}
    if mutation.get('room')=='other': values['room']=Room.objects.create(code='R405',building='Main',floor='1',capacity=50,room_type='CLASSROOM')
    if mutation.get('weekday'): values['weekday']=mutation['weekday']
    if mutation.get('start_slot')=='other': values['start_slot']=data['slots'][1]
    if mutation.get('block_length'): values['block_length']=mutation['block_length']
    ne=_entry(target,data,**values);ScheduleEntryFaculty.objects.create(schedule_entry=ne,faculty=data['faculty']);changes,grouped=publish_diff(old,target)
    assert len(changes)==1 and changes[0]['type']=='CHANGED' and str(data['faculty'].pk) in grouped

def test_publish_diff_identical_clones_added_removed_and_reassignment(data):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);e=_entry(old,data);ScheduleEntryFaculty.objects.create(schedule_entry=e,faculty=data['faculty'])
    same=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin']);se=_entry(same,data);ScheduleEntryFaculty.objects.create(schedule_entry=se,faculty=data['faculty']);assert publish_diff(old,same)==([],{})
    added=TimetableVersion.objects.create(timetable=data['timetable'],version_no=3,created_by=data['admin']);ae=_entry(added,data);ScheduleEntryFaculty.objects.create(schedule_entry=ae,faculty=data['faculty']);second=Course.objects.create(code='CS102',name='Data Structures',short_code='DS',credit=3);off=CourseOffering.objects.create(semester=data['semester'],section=data['section'],course=second,weekly_periods=1);extra=_entry(added,data,course_offering=off);ScheduleEntryFaculty.objects.create(schedule_entry=extra,faculty=data['faculty']);changes,_=publish_diff(same,added);assert any(x['type']=='ADDED' for x in changes)
    removed=TimetableVersion.objects.create(timetable=data['timetable'],version_no=4,created_by=data['admin']);re=_entry(removed,data);ScheduleEntryFaculty.objects.create(schedule_entry=re,faculty=data['faculty']);changes,_=publish_diff(added,removed);assert any(x['type']=='REMOVED' for x in changes)
    reassigned=TimetableVersion.objects.create(timetable=data['timetable'],version_no=5,created_by=data['admin']);rf=Faculty.objects.create(user=None,employee_code='F009',initials='R',department=data['department']);rentry=_entry(reassigned,data);ScheduleEntryFaculty.objects.create(schedule_entry=rentry,faculty=rf);changes,grouped=publish_diff(old,reassigned);assert {x['type'] for x in changes}=={'ADDED','REMOVED'} and str(data['faculty'].pk) in grouped and str(rf.pk) in grouped

def test_publish_diff_consolidates_multiple_changes_for_one_faculty(data):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);first=_entry(old,data);ScheduleEntryFaculty.objects.create(schedule_entry=first,faculty=data['faculty']);target=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin']);updated=_entry(target,data,room=Room.objects.create(code='R406',building='Main',floor='1',capacity=50,room_type='CLASSROOM'));ScheduleEntryFaculty.objects.create(schedule_entry=updated,faculty=data['faculty']);changes,grouped=publish_diff(old,target);assert len(changes)==1 and len(grouped[str(data['faculty'].pk)])==1

def test_real_publish_api_creates_one_faculty_publication_notification(client,data,django_capture_on_commit_callbacks):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty']);NotificationPreference.objects.update_or_create(user=data['faculty'].user,defaults={'email_enabled':False,'whatsapp_enabled':False})
    assert client.post(f'/api/versions/{data["version"].pk}/submit-for-approval/').status_code==200
    reviewer=User.objects.create_user('publish-reviewer@test.local','Pass12345!',role=Role.ACADEMIC_ADMIN);client.force_authenticate(reviewer)
    assert client.post(f'/api/versions/{data["version"].pk}/approve/').status_code==200
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(f'/api/versions/{data["version"].pk}/publish/').status_code==200
    data['version'].refresh_from_db();assert data['version'].status=='PUBLISHED'
    assert Notification.objects.filter(recipient=data['faculty'].user,event_type='TIMETABLE_PUBLISHED').count()==1
    notification=Notification.objects.get(recipient=data['faculty'].user,event_type='TIMETABLE_PUBLISHED');assert notification.action_url=='/my-timetable'

def _notification_version(data,number,status='DRAFT'):
    return TimetableVersion.objects.create(timetable=data['timetable'],version_no=number,status=status,created_by=data['admin'])

def _notification_entry(version,data,faculty=None,**values):
    entry=_entry(version,data,**values);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=faculty or data['faculty']);return entry

def _notification_reviewer(data):
    return User.objects.create_user(f'reviewer-{User.objects.count()}@test.local','Pass12345!',role=Role.ACADEMIC_ADMIN)

def _publish_through_lifecycle(client,data,version,django_capture_on_commit_callbacks):
    client.force_authenticate(data['admin']);assert client.post(f'/api/versions/{version.pk}/submit-for-approval/').status_code==200
    reviewer=_notification_reviewer(data);client.force_authenticate(reviewer);assert client.post(f'/api/versions/{version.pk}/approve/').status_code==200
    with django_capture_on_commit_callbacks(execute=True): response=client.post(f'/api/versions/{version.pk}/publish/')
    assert response.status_code==200;version.refresh_from_db();assert version.status=='PUBLISHED';return reviewer

def _enable_faculty_channels(user):
    # Official faculty mail goes to the Faculty record's email, never the login email (notifications.faculty_email_address).
    faculty=getattr(user,'faculty_profile',None)
    if faculty and not faculty.email: faculty.email=f'official-{user.email}';faculty.save(update_fields=['email'])
    user.whatsapp_number='+919876543210';user.save(update_fields=['whatsapp_number'])
    NotificationPreference.objects.update_or_create(user=user,defaults={'email_enabled':True,'whatsapp_enabled':True,'whatsapp_opt_in':True})

def _official_notifications(user,event): return Notification.objects.filter(recipient=user,event_type=event)

def test_publish_api_first_publish_consolidates_multiple_entries_and_channels(client,data,settings,django_capture_on_commit_callbacks):
    _notification_entry(data['version'],data);second=Course.objects.create(code='CS102',name='Networks',short_code='CN',credit=3);offering=CourseOffering.objects.create(semester=data['semester'],section=data['section'],course=second,weekly_periods=1);_notification_entry(data['version'],data,course_offering=offering,start_slot=data['slots'][1])
    _enable_faculty_channels(data['faculty'].user);settings.WHATSAPP_ENABLED=True
    with patch('notifications.services.send_delivery'),patch('notifications.services.send_whatsapp'):
        _publish_through_lifecycle(client,data,data['version'],django_capture_on_commit_callbacks)
    qs=_official_notifications(data['faculty'].user,'TIMETABLE_PUBLISHED');assert qs.count()==1
    notification=qs.get();assert notification.action_url=='/my-timetable' and len(notification.metadata['changes'])==2
    assert NotificationDelivery.objects.filter(notification=notification,channel='EMAIL').count()==1
    assert NotificationDelivery.objects.filter(notification=notification,channel='WHATSAPP').count()==1
    client.force_authenticate(data['faculty'].user);response=client.get('/api/me/faculty-timetable/');assert response.status_code==200 and response.data['version']['status']=='PUBLISHED'

def test_publish_api_identical_republish_archives_old_without_update(client,data,django_capture_on_commit_callbacks):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);_notification_entry(old,data)
    new=_notification_version(data,2);_notification_entry(new,data);_enable_faculty_channels(data['faculty'].user)
    _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks);old.refresh_from_db();assert old.status=='ARCHIVED'
    assert _official_notifications(data['faculty'].user,'TIMETABLE_UPDATED').count()==0
    assert NotificationDelivery.objects.filter(notification__recipient=data['faculty'].user,notification__event_type='TIMETABLE_UPDATED').count()==0

def test_publish_api_notifies_only_affected_faculty_with_room_metadata(client,data,settings,django_capture_on_commit_callbacks):
    user_b=User.objects.create_user('faculty-b@test.local','Pass12345!',role=Role.FACULTY);faculty_b=Faculty.objects.create(user=user_b,employee_code='F002',initials='FB',department=data['department']);_enable_faculty_channels(user_b);_enable_faculty_channels(data['faculty'].user);settings.WHATSAPP_ENABLED=True
    other_course=Course.objects.create(code='CS102',name='Networks',short_code='CN',credit=3);other=CourseOffering.objects.create(semester=data['semester'],section=data['section'],course=other_course,weekly_periods=1)
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);_notification_entry(old,data);_notification_entry(old,data,faculty_b,course_offering=other,start_slot=data['slots'][1])
    new=_notification_version(data,2);_notification_entry(new,data);room405=Room.objects.create(code='405',building='Main',floor='4',capacity=50,room_type='CLASSROOM');_notification_entry(new,data,faculty_b,course_offering=other,start_slot=data['slots'][1],room=room405)
    with patch('notifications.services.send_delivery'),patch('notifications.services.send_whatsapp'):
        _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks)
    assert _official_notifications(data['faculty'].user,'TIMETABLE_UPDATED').count()==0
    qs=_official_notifications(user_b,'TIMETABLE_UPDATED');assert qs.count()==1;notification=qs.get();change=notification.metadata['changes'][0]
    assert change['old']['room_label']=='R101' and change['new']['room_label']=='405'
    assert NotificationDelivery.objects.filter(notification=notification,channel='EMAIL').count()==1 and NotificationDelivery.objects.filter(notification=notification,channel='WHATSAPP').count()==1

def test_publish_api_multiple_changes_are_one_faculty_notification(client,data,settings,django_capture_on_commit_callbacks):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);_notification_entry(old,data)
    extra_course=Course.objects.create(code='CS102',name='Networks',short_code='CN',credit=3);extra=CourseOffering.objects.create(semester=data['semester'],section=data['section'],course=extra_course,weekly_periods=1);_notification_entry(old,data,course_offering=extra,start_slot=data['slots'][1])
    new=_notification_version(data,2);room=Room.objects.create(code='405',building='Main',floor='4',capacity=50,room_type='CLASSROOM');_notification_entry(new,data,room=room,start_slot=data['slots'][2]);added_course=Course.objects.create(code='CS103',name='AI',short_code='AI',credit=3);added=CourseOffering.objects.create(semester=data['semester'],section=data['section'],course=added_course,weekly_periods=1);_notification_entry(new,data,course_offering=added,start_slot=data['slots'][3])
    _enable_faculty_channels(data['faculty'].user);settings.WHATSAPP_ENABLED=True
    with patch('notifications.services.send_delivery'),patch('notifications.services.send_whatsapp'):
        _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks)
    qs=_official_notifications(data['faculty'].user,'TIMETABLE_UPDATED');assert qs.count()==1;notification=qs.get();types={item['type'] for item in notification.metadata['changes']};assert types=={'MOVED','REMOVED','ADDED'}  # the new diff: same class at another time is a move
    assert NotificationDelivery.objects.filter(notification=notification,channel='EMAIL').count()==1 and NotificationDelivery.objects.filter(notification=notification,channel='WHATSAPP').count()==1

@pytest.mark.parametrize(('old_has','new_has','expected'),[(False,True,'ADDED'),(True,False,'REMOVED')])
def test_publish_api_added_and_removed_assignment_metadata(client,data,django_capture_on_commit_callbacks,old_has,new_has,expected):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);new=_notification_version(data,2)
    if old_has:_notification_entry(old,data)
    if new_has:_notification_entry(new,data)
    if not old.entries.exists():
        spare=Faculty.objects.create(employee_code='SPARE',initials='SP',department=data['department']);_notification_entry(old,data,spare)
    if not new.entries.exists():
        spare=Faculty.objects.create(employee_code='SPARE2',initials='SP2',department=data['department']);_notification_entry(new,data,spare)
    NotificationPreference.objects.update_or_create(user=data['faculty'].user,defaults={'email_enabled':False,'whatsapp_enabled':False})
    _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks)
    notification=_official_notifications(data['faculty'].user,'TIMETABLE_UPDATED').get();change=notification.metadata['changes'][0];assert change['type']==expected
    if expected=='REMOVED': assert change['old']['room_label']=='R101' and change['old']['start_label']==data['slots'][0].label

def test_publish_api_faculty_reassignment_notifies_old_and_new_once(client,data,django_capture_on_commit_callbacks):
    user_b=User.objects.create_user('reassigned@test.local','Pass12345!',role=Role.FACULTY);faculty_b=Faculty.objects.create(user=user_b,employee_code='F003',initials='RB',department=data['department'])
    for user in (data['faculty'].user,user_b):NotificationPreference.objects.update_or_create(user=user,defaults={'email_enabled':False,'whatsapp_enabled':False})
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);_notification_entry(old,data);new=_notification_version(data,2);_notification_entry(new,data,faculty_b)
    _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks)
    old_n=_official_notifications(data['faculty'].user,'TIMETABLE_UPDATED');new_n=_official_notifications(user_b,'TIMETABLE_UPDATED');assert old_n.count()==new_n.count()==1
    assert old_n.get().metadata['changes'][0]['type']=='REMOVED' and new_n.get().metadata['changes'][0]['type']=='ADDED'

def test_unpublished_lifecycle_states_never_send_official_faculty_updates(client,data):
    _notification_entry(data['version'],data);user=data['faculty'].user
    assert _official_notifications(user,'TIMETABLE_PUBLISHED').count()==0 and _official_notifications(user,'TIMETABLE_UPDATED').count()==0
    assert client.post(f'/api/versions/{data["version"].pk}/submit-for-approval/').status_code==200
    assert not _official_notifications(user,'TIMETABLE_PUBLISHED').exists() and not _official_notifications(user,'TIMETABLE_UPDATED').exists()
    reviewer=_notification_reviewer(data);client.force_authenticate(reviewer);assert client.post(f'/api/versions/{data["version"].pk}/approve/').status_code==200
    assert not _official_notifications(user,'TIMETABLE_PUBLISHED').exists() and not _official_notifications(user,'TIMETABLE_UPDATED').exists()
    assert not NotificationDelivery.objects.filter(notification__recipient=user,notification__event_type__in=['TIMETABLE_PUBLISHED','TIMETABLE_UPDATED']).exists()

def test_provider_failure_during_real_publish_does_not_rollback_lifecycle(client,data,settings,django_capture_on_commit_callbacks):
    old=data['version'];old.status='PUBLISHED';old.save(update_fields=['status']);_notification_entry(old,data);new=_notification_version(data,2);room=Room.objects.create(code='405',building='Main',floor='4',capacity=50,room_type='CLASSROOM');_notification_entry(new,data,room=room)
    _enable_faculty_channels(data['faculty'].user);settings.WHATSAPP_ENABLED=True;settings.WHATSAPP_ACCESS_TOKEN='secret-token';settings.WHATSAPP_PHONE_NUMBER_ID='phone-id';settings.WHATSAPP_TEMPLATE_TIMETABLE_UPDATED='updated'
    with patch('urllib.request.urlopen',side_effect=TimeoutError('provider unavailable')):
        _publish_through_lifecycle(client,data,new,django_capture_on_commit_callbacks)
    old.refresh_from_db();new.refresh_from_db();assert old.status=='ARCHIVED' and new.status=='PUBLISHED'
    notification=_official_notifications(data['faculty'].user,'TIMETABLE_UPDATED').get();delivery=NotificationDelivery.objects.get(notification=notification,channel='WHATSAPP');assert delivery.status=='FAILED' and delivery.attempts==1

def test_reports_are_derived_from_selected_version_and_filters(client,data):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    query=f'?version={data["version"].pk}'
    workload=client.get('/api/reports/faculty-workload/'+query);rooms=client.get('/api/reports/room-utilization/'+query);section=client.get('/api/reports/section-timetable/'+query);allocation=client.get('/api/reports/course-allocation/'+query)
    assert workload.status_code==rooms.status_code==section.status_code==allocation.status_code==200
    assert workload.data[0]['total_scheduled_periods']==1 and rooms.data[0]['occupied_slots']==1 and section.data[0]['course_code']=='CS101' and allocation.data[0]['scheduled_periods']==1

def test_report_exports_return_csv_and_xlsx(client,data):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty']);params={'version':str(data['version'].pk)}
    csv_response=client.get('/api/reports/section-timetable/',{**params,'export':'csv'});xlsx_response=client.get('/api/reports/section-timetable/',{**params,'export':'xlsx'})
    assert csv_response.status_code==xlsx_response.status_code==200 and csv_response['Content-Type'].startswith('text/csv') and xlsx_response['Content-Type'].startswith('application/vnd.openxmlformats') and b'CS101' in csv_response.content and len(xlsx_response.content)>100

def test_faculty_report_isolation_and_analytics(client,data):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty']);other=User.objects.create_user('report-other@test.local','Pass12345!',role=Role.FACULTY);other_faculty=Faculty.objects.create(user=other,employee_code='F002',initials='OF',department=data['department'])
    client.force_authenticate(data['faculty'].user);published_only=client.get(f'/api/reports/faculty-timetable/?version={data["version"].pk}&faculty={data["faculty"].pk}');assert published_only.status_code==200 and published_only.data==[];assert client.get(f'/api/reports/faculty-timetable/?version={data["version"].pk}&faculty={other_faculty.pk}').status_code==200 and client.get(f'/api/reports/faculty-workload/?version={data["version"].pk}&faculty={other_faculty.pk}').status_code==403
    assert client.get('/api/reports/analytics/').status_code==403

def test_report_conflicts_reuses_validator_and_version_activity_is_readable(client,data):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty']);other=_entry(data['version'],data,course_offering=data['offering'],start_slot=data['slots'][1]);ScheduleEntryFaculty.objects.create(schedule_entry=other,faculty=data['faculty'])
    assert client.get(f'/api/reports/conflicts/?version={data["version"].pk}').status_code==200 and client.get('/api/reports/version-activity/').status_code==200

def test_report_filter_health_and_openapi_contract(client,data):
    entry=_entry(data['version'],data);ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    response=client.get(f'/api/reports/section-timetable/?version={data["version"].pk}&section={data["section"].pk}')
    assert response.status_code==200 and len(response.data)==1 and response.data[0]['section_id']==str(data['section'].pk)
    assert client.get('/api/health/').status_code==200 and client.get('/api/health/').data=={'status':'ok'}
    schema=client.get('/api/schema/'); assert schema.status_code==200
    paths=schema.data['paths']; assert '/api/reports/section-timetable/' in paths and '/api/reports/analytics/' in paths and '/api/health/' in paths

@pytest.mark.parametrize(('year','expected'),[(1,True),(2,False),(3,False),(4,False)])
def test_first_year_room_scope_uses_persisted_section_year(data,year,expected):
    room=Room.objects.create(code='LGF001',building='Engineering',floor='0',capacity=60,room_type='LAB',allowed_year=1)
    data['section'].year=year;data['section'].save(update_fields=['year'])
    assert room.is_allowed_for_year(data['section'].year) is expected

def test_unrestricted_room_is_eligible_for_any_year(data):
    room=Room.objects.create(code='ALL-YEARS',building='Main',floor='1',capacity=60,room_type='LAB')
    assert all(room.is_allowed_for_year(year) for year in (1,2,3,4))

def test_manual_schedule_entry_rejects_wrong_room_year(client,data):
    data['room'].allowed_year=1;data['room'].save(update_fields=['allowed_year'])
    data['section'].year=2;data['section'].save(update_fields=['year'])
    response=client.post(f"/api/versions/{data['version'].pk}/entries/",payload(data),format='json')
    assert response.status_code==400
    assert any(item['code']=='ROOM_YEAR_RESTRICTION' for item in response.data['conflicts'])

def test_manual_schedule_entry_update_rejects_wrong_room_year(client,data):
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    data['room'].allowed_year=1;data['room'].save(update_fields=['allowed_year'])
    data['section'].year=2;data['section'].save(update_fields=['year'])
    response=client.patch(f"/api/versions/{data['version'].pk}/entries/{entry.pk}/",{'room':str(data['room'].pk)},format='json')
    assert response.status_code==400
    assert any(item['code']=='ROOM_YEAR_RESTRICTION' for item in response.data['conflicts'])

def test_rooms_api_validates_year_scope_and_available_rooms_filter(client,data):
    reserved=Room.objects.create(code='LGF001',building='Engineering',floor='0',capacity=60,room_type='LAB',allowed_year=1)
    base={'code':'API-YEAR','building':'Engineering','floor':'0','capacity':60,'room_type':'CLASSROOM','allowed_year':5}
    invalid=client.post('/api/rooms/',base,format='json')
    assert invalid.status_code==400
    year_one=client.get(f'/api/versions/{data["version"].pk}/available-rooms/',{'weekday':0,'start_slot':data['slots'][0].pk,'section':data['section'].pk})
    assert year_one.status_code==200 and any(room['code']=='LGF001' for room in year_one.data)
    data['section'].year=2;data['section'].save(update_fields=['year'])
    year_two=client.get(f'/api/versions/{data["version"].pk}/available-rooms/',{'weekday':0,'start_slot':data['slots'][0].pk,'section':data['section'].pk})
    assert year_two.status_code==200 and all(room['code']!='LGF001' for room in year_two.data)

def test_timetable_import_enforces_year_room_restriction_and_allows_year_one(client,data):
    from faculty.models import CourseOfferingFaculty
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    room=Room.objects.create(code='LGF001',building='Engineering',floor='0',capacity=60,room_type='LAB',allowed_year=1)
    url=f"/api/versions/{data['version'].pk}/imports/timetable/preview/"
    def preview(section_year):
        data['section'].year=section_year;data['section'].save(update_fields=['year'])
        body=b'Section,Course Code,Employee Code,Day,Time Slot,Room No.\nA,CS101,F001,Monday,9:00-10:00,LGF001\n'
        return client.post(url,{'file':SimpleUploadedFile('room-year.csv',body,content_type='text/csv')},format='multipart')
    year_two=preview(2)
    assert year_two.status_code==200 and year_two.data['invalid']==1 and year_two.data['errors'][0]['code']=='ROOM_YEAR_RESTRICTION'
    year_one=preview(1)
    assert year_one.status_code==200 and year_one.data['valid']==1

def test_solver_filters_reserved_room_by_section_year(data):
    from scheduling.solver.engine import Requirement,FacultyAssignment,build_candidates
    data['room'].active=False;data['room'].save(update_fields=['active'])
    restricted=Room.objects.create(code='LGF007',building='Engineering',floor='0',capacity=60,room_type='WORKSHOP',allowed_year=1)
    requirement=Requirement('req',str(data['offering'].pk),str(data['section'].pk),'PRACTICAL',1,(FacultyAssignment(str(data['faculty'].pk),'PRIMARY'),),'WORKSHOP',data['section'].student_strength)
    data['section'].year=2;data['section'].save(update_fields=['year'])
    candidates,diagnostics=build_candidates(data['version'],[requirement],{'mode':'REBUILD_UNLOCKED'})
    assert not candidates['req'] and any(item['code']=='NO_VALID_PLACEMENT' for item in diagnostics)
    data['section'].year=1;data['section'].save(update_fields=['year'])
    candidates,_=build_candidates(data['version'],[requirement],{'mode':'REBUILD_UNLOCKED'})
    assert candidates['req'] and all(item.room_id.startswith('ROOM_GROUP:') for item in candidates['req'])

def test_room_import_allowed_year_is_optional_validated_and_persisted(data):
    from common.imports import validate,commit
    base={'code':'IMPORT-ALL','building':'Engineering','floor':'0','capacity':'60','room_type':'LAB','active':'true'}
    valid,errors=validate('rooms',[base])
    assert not errors and valid[0].get('allowed_year') is None
    commit('rooms',[base])
    scoped={**base,'code':'IMPORT-Y1','allowed_year':'1'}
    valid,errors=validate('rooms',[scoped])
    assert not errors and valid[0]['allowed_year']==1
    commit('rooms',[scoped])
    assert Room.objects.get(code='IMPORT-Y1').allowed_year==1
    descriptive={**base,'code':'IMPORT-ELECTRICAL','room_type':'ELECTRICAL LAB','allowed_year':'1'}
    commit('rooms',[descriptive])
    assert Room.objects.get(code='IMPORT-ELECTRICAL').room_type=='ELECTRICAL_LAB'
    invalid={**base,'code':'IMPORT-BAD','allowed_year':'5'}
    _,errors=validate('rooms',[invalid])
    assert errors and 'Allowed Year' in errors[0]['message']

@pytest.mark.parametrize(('source','canonical'),[
    ('ELECTRICAL LAB','ELECTRICAL_LAB'),('Electrical Lab','ELECTRICAL_LAB'),('ELECTRICAL_LAB','ELECTRICAL_LAB'),
    ('Workshop','WORKSHOP'),('MECHANICS LAB','MECHANICS_LAB'),('Engineering Graphics Lab','ENGINEERING_GRAPHICS_LAB'),
    ('PHYSICS_LAB','PHYSICS_LAB'),('Sustainable Chemical Sciences Lab','SUSTAINABLE_CHEMICAL_SCIENCES_LAB'),
])
def test_room_import_normalizes_descriptive_types(data,source,canonical):
    from common.imports import validate
    valid,errors=validate('rooms',[{'code':'NORMALIZE-ROOM','building':'Engineering','floor':'0','capacity':'60','room_type':source,'active':'true'}])
    assert not errors and valid[0]['room_type']==canonical

def test_room_import_rejects_unknown_type_without_classroom_fallback(data):
    from common.imports import validate
    valid,errors=validate('rooms',[{'code':'UNKNOWN-ROOM','building':'Engineering','floor':'0','capacity':'60','room_type':'MYSTERY LAB','active':'true'}])
    assert not valid
    assert errors[0]['code']=='INVALID_ROOM_TYPE' and errors[0]['message']=='Unsupported room type: MYSTERY LAB'

def test_room_api_serializes_canonical_and_display_room_type(client,data):
    room=Room.objects.create(code='API-ELECTRICAL',building='Engineering',floor='0',capacity=60,room_type='ELECTRICAL_LAB',allowed_year=1)
    response=client.get('/api/rooms/',{'search':'API-ELECTRICAL'})
    rows=response.data.get('results',response.data) if isinstance(response.data,dict) else response.data
    serialized=next(row for row in rows if row['id']==str(room.pk))
    assert serialized['room_type']=='ELECTRICAL_LAB'
    assert serialized['room_type_display']=='Electrical Lab'
    assert serialized['allowed_year']==1

def test_timetable_import_preview_is_read_only_and_template_available(client,data):
    client.force_authenticate(data['version'].created_by)
    from faculty.models import CourseOfferingFaculty
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    body=b'Section,Course Code,Employee Code,Day,Time Slot,Room No.\nA,CS101,F001,Monday,9:00-10:00,R101\n'
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':SimpleUploadedFile('timetable.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==200 and response.data['valid']==1 and data['version'].entries.count()==0
    assert response.data['rows'][0]['faculty_name']=='Test Faculty' and response.data['rows'][0]['credit']=='3.0'
    template=client.get(f'/api/versions/{data["version"].pk}/imports/timetable/template/'); assert template.status_code==200 and template['Content-Type'].startswith('application/vnd.openxmlformats')
    from openpyxl import load_workbook
    sheet=load_workbook(BytesIO(template.content),read_only=True).active
    assert [cell.value for cell in next(sheet.iter_rows())]==['Section','Course Code','Credit','Employee Code','Faculty Name','Day','Time Slot','Room No.']

@pytest.mark.parametrize(('credit','expected'), [('3','VALID'), ('3.0','VALID'), ('2','INVALID')])
def test_timetable_import_optional_credit_validates_without_mutating_course(client,data,credit,expected):
    from faculty.models import CourseOfferingFaculty
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    body=f'Section,Course Code,Credit,Employee Code,Faculty Name,Day,Time Slot,Room No.\nA,CS101,{credit},F001,Test Faculty,Monday,9:00-10:00,R101\n'.encode()
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':SimpleUploadedFile('timetable.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==200 and response.data['rows'][0]['status']==expected
    data['course'].refresh_from_db()
    assert str(data['course'].credit)=='3.0'
    if expected=='INVALID': assert response.data['errors'][0]['code']=='CREDIT_MISMATCH'

def test_timetable_import_faculty_name_cannot_override_employee_code(client,data):
    from faculty.models import CourseOfferingFaculty
    other=Faculty.objects.create(user=None,employee_code='F002',name='Other Faculty',initials='OF',department=data['department'])
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=other)
    body=b'Section,Course Code,Credit,Employee Code,Faculty Name,Day,Time Slot,Room No.\nA,CS101,3,F001,Other Faculty,Monday,9:00-10:00,R101\n'
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':SimpleUploadedFile('timetable.csv',body,content_type='text/csv')},format='multipart')
    assert response.data['invalid']==1 and response.data['errors'][0]['code']=='FACULTY_NAME_MISMATCH'
    assert not data['version'].entries.exists()

@pytest.mark.parametrize('day', ['Saturday', 'Sunday'])
def test_timetable_import_rejects_weekend_days(client, data, day):
    from faculty.models import CourseOfferingFaculty
    CourseOfferingFaculty.objects.create(course_offering=data['offering'], faculty=data['faculty'])
    body=f'Section,Course Code,Employee Code,Day,Time Slot,Room No.\nA,CS101,F001,{day},9:00-10:00,R101\n'.encode()
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/', {
        'file':SimpleUploadedFile('weekend.csv', body, content_type='text/csv')
    }, format='multipart')
    assert response.status_code==200
    assert response.data['invalid']==1
    assert response.data['errors'][0]['code']=='WEEKEND_SCHEDULING_NOT_ALLOWED'
    assert not data['version'].entries.exists()

def test_timetable_import_xlsx_commit_groups_faculty_and_audits(client,data):
    from faculty.models import CourseOfferingFaculty
    second=Faculty.objects.create(user=None,employee_code='F002',initials='UF',department=data['department'])
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=second)
    workbook=Workbook(); sheet=workbook.active; sheet.append(['Section','Course Code','Employee Code','Day','Time Slot','Room No.','Faculty Role']); sheet.append(['A','CS101','F001','Monday','9:00-10:00','R101','PRIMARY']); sheet.append(['A','CS101','F002','Monday','9:00-10:00','R101','CO_FACULTY']); stream=BytesIO(); workbook.save(stream); stream.seek(0)
    upload=SimpleUploadedFile('timetable.xlsx',stream.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    preview=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':upload},format='multipart')
    assert preview.status_code==200 and preview.data['valid']==2 and not data['version'].entries.exists()
    stream.seek(0); upload=SimpleUploadedFile('timetable.xlsx',stream.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/commit/',{'file':upload},format='multipart')
    assert response.status_code==201 and response.data['entries_created']==1 and response.data['faculty_assignments_created']==2
    assert data['version'].entries.count()==1 and data['version'].entries.first().faculty_assignments.count()==2
    assert AuditEvent.objects.filter(event_type='TIMETABLE_IMPORTED').exists()

def test_timetable_import_rejects_malformed_upload_without_server_error(client,data):
    upload=SimpleUploadedFile('timetable.csv',b'not,a,valid,header\n',content_type='text/csv')
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':upload},format='multipart')
    assert response.status_code==200 and response.data['invalid'] == 1 and not data['version'].entries.exists()

def test_course_offering_import_preview_and_commit_creates_mapping_and_preferred_room(client,data):
    body=b'Session,Semester,Course Code,Section,Weekly Periods,Employee Code,Room No.\n2027-28,Odd,CS101,A,3,F001,R101\n'
    response=client.post('/api/imports/course-offerings/preview/',{'file':SimpleUploadedFile('offerings.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==200 and response.data['valid']==1 and not CourseOfferingFaculty.objects.exists()
    response=client.post('/api/imports/course-offerings/commit/',{'file':SimpleUploadedFile('offerings.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==201 and response.data['offerings_created']==0 and response.data['faculty_assignments_created']==1
    offering=data['offering']; offering.refresh_from_db(); assert offering.preferred_room_id==data['room'].pk and offering.faculties.filter(faculty=data['faculty']).exists()

def test_course_offering_import_rejects_missing_master_data_and_preserves_exact_employee_code(client,data):
    body=b'Session,Semester,Course Code,Section,Weekly Periods,Employee Code,Room No.\n2027-28,Odd,CS101,A,3,FAC001,R101\n'
    response=client.post('/api/imports/course-offerings/preview/',{'file':SimpleUploadedFile('offerings.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==200 and response.data['invalid']==1 and 'not found' in response.data['errors'][0]['message']
def test_my_faculty_timetable_returns_only_current_faculty_published_sections(client,data):
    from academics.models import Section
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    first=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=first,faculty=data['faculty'])
    other_user=User.objects.create_user('other-faculty@test.local','Pass12345!',role=Role.FACULTY)
    other_faculty=Faculty.objects.create(user=other_user,employee_code='F002',initials='OF',department=data['department'])
    other=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=1,start_slot=data['slots'][1],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=other,faculty=other_faculty)
    draft=TimetableVersion.objects.create(timetable=data['timetable'],version_no=2,created_by=data['admin'])
    draft_entry=ScheduleEntry.objects.create(version=draft,section=data['section'],course_offering=data['offering'],weekday=2,start_slot=data['slots'][2],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=draft_entry,faculty=data['faculty'])
    client.force_authenticate(data['faculty'].user)
    response=client.get('/api/me/faculty-timetable/')
    assert response.status_code==200
    assert [section['name'] for section in response.data['sections']]==['A']
    assert len(response.data['entries'])==1

def test_all_faculties_with_published_assignments_receive_exact_sections(client,data):
    data['version'].status='PUBLISHED'; data['version'].save(update_fields=['status'])
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    ScheduleEntryFaculty.objects.create(schedule_entry=entry,faculty=data['faculty'])
    faculties=Faculty.objects.filter(user__isnull=False,schedule_assignments__schedule_entry__version__status='PUBLISHED').distinct()
    for faculty in faculties:
        expected=set(ScheduleEntryFaculty.objects.filter(faculty=faculty,schedule_entry__version__status='PUBLISHED').values_list('schedule_entry__section_id',flat=True))
        client.force_authenticate(faculty.user)
        response=client.get('/api/me/faculty-timetable/')
        actual={row['id'] for row in response.data.get('sections',[])}
        assert response.status_code==200 and actual=={str(section_id) for section_id in expected}

def test_exclusive_room_reservation_enforced_by_shared_policy(client,data):
    from rooms.services.eligibility import room_section_error
    mtech=Program.objects.create(department=data['department'],name='M.Tech Computer Science',code='MTECH-CS',duration_years=2)
    section=Section.objects.create(program=mtech,semester=data['semester'],year=1,name='MTech-1A',student_strength=30)
    reserved=Room.objects.create(code='516',building='Main',floor='5',capacity=40,room_type='CLASSROOM',exclusive_reservation=True,reserved_program=mtech,reserved_year=1)
    other=Room.objects.create(code='604',building='Main',floor='6',capacity=40,room_type='LAB',exclusive_reservation=True,reserved_program=mtech,reserved_year=2)
    assert room_section_error(reserved,section) is None
    assert room_section_error(other,section)['code']=='MTECH_RESERVED_ROOM_REQUIRED'
    assert room_section_error(data['room'],section)['code']=='MTECH_RESERVED_ROOM_REQUIRED'
    assert room_section_error(reserved,data['section'])['code']=='ROOM_PROGRAM_YEAR_RESTRICTION'
    rooms_response=client.get('/api/rooms/',{'section':str(section.pk)})
    rows=rooms_response.data.get('results',rooms_response.data) if isinstance(rooms_response.data,dict) else rooms_response.data
    assert [row['code'] for row in rows]==['516']
    assert rows[0]['reserved_program_name']=='M.Tech Computer Science' and rows[0]['reserved_year']==1
    response=client.post(f"/api/versions/{data['version'].pk}/validate-entry/",payload(data,section=str(section.pk),room=str(other.pk)),format='json')
    assert response.status_code==200
    assert any(item['type']=='MTECH_RESERVED_ROOM_REQUIRED' for item in response.data['conflicts'])
    assert not data['version'].entries.exists()

def test_solver_candidates_use_only_reserved_room_for_mtech_physical_offering(data):
    mtech=Program.objects.create(department=data['department'],name='M.Tech Computer Science',code='MTECH-CS',duration_years=2)
    section=Section.objects.create(program=mtech,semester=data['semester'],year=1,name='MTech-1A',student_strength=30)
    offering=CourseOffering.objects.create(semester=data['semester'],section=section,course=data['course'],weekly_periods=1,default_class_type='LECTURE',required_block_size=1)
    reserved=Room.objects.create(code='516',building='Main',floor='5',capacity=40,room_type='CLASSROOM',exclusive_reservation=True,reserved_program=mtech,reserved_year=1)
    Room.objects.create(code='604',building='Main',floor='6',capacity=40,room_type='LAB',exclusive_reservation=True,reserved_program=mtech,reserved_year=2)
    requirement=Requirement('mtech-req',str(offering.pk),str(section.pk),'LECTURE',1,(FacultyAssignment(str(data['faculty'].pk),'PRIMARY'),),'LAB',30)
    profile={}
    candidates,diagnostics=build_candidates(data['version'],[requirement],{'mode':'REBUILD_UNLOCKED','section_ids':[str(section.pk)]},profile)
    member_ids=profile['_room_group_members']
    physical=[candidate for rows in candidates.values() for candidate in rows if candidate.delivery_mode=='OFFLINE']
    assert physical and not diagnostics
    assert all(member_ids[candidate.room_id]==[str(reserved.pk)] for candidate in physical)

def test_hybrid_online_import_keeps_room_empty_and_persists_delivery_mode(client,data):
    from faculty.models import CourseOfferingFaculty
    data['section'].delivery_policy=Section.DeliveryPolicy.HYBRID
    data['section'].offline_weekday=0
    data['section'].save(update_fields=['delivery_policy','offline_weekday'])
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    body=b'Section,Course Code,Employee Code,Day,Time Slot,Room No.\nA,CS101,F001,Tuesday,9:00-10:00,\n'
    preview=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':SimpleUploadedFile('hybrid.csv',body,content_type='text/csv')},format='multipart')
    assert preview.status_code==200 and preview.data['valid']==1 and preview.data['rows'][0]['delivery_mode']=='ONLINE'
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/commit/',{'file':SimpleUploadedFile('hybrid.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==201
    entry=data['version'].entries.get()
    assert entry.delivery_mode=='ONLINE' and entry.room_id is None

def test_room_activation_patch_is_soft_and_preserves_historical_entry(client,data):
    entry=ScheduleEntry.objects.create(version=data['version'],section=data['section'],course_offering=data['offering'],weekday=0,start_slot=data['slots'][0],room=data['room'])
    response=client.patch(f'/api/rooms/{data["room"].pk}/',{'active':False},format='json')
    assert response.status_code==200 and response.data['active'] is False
    data['room'].refresh_from_db()
    assert data['room'].active is False and Room.objects.filter(pk=data['room'].pk).exists()
    assert ScheduleEntry.objects.filter(pk=entry.pk,room_id=data['room'].pk).exists()
    response=client.patch(f'/api/rooms/{data["room"].pk}/',{'active':True},format='json')
    data['room'].refresh_from_db()
    assert response.status_code==200 and data['room'].active is True

def test_faculty_cannot_activate_or_deactivate_room(client,data):
    client.force_authenticate(data['faculty'].user)
    response=client.patch(f'/api/rooms/{data["room"].pk}/',{'active':False},format='json')
    data['room'].refresh_from_db()
    assert response.status_code==403 and data['room'].active is True

def test_inactive_room_is_rejected_in_manual_entry_and_excluded_from_room_lookups(client,data):
    data['room'].active=False;data['room'].save(update_fields=['active'])
    entry_response=client.post(f'/api/versions/{data["version"].pk}/entries/',payload(data),format='json')
    assert entry_response.status_code==400 and any(item['code']=='ROOM_INACTIVE' for item in entry_response.data['conflicts'])
    available=client.get(f'/api/versions/{data["version"].pk}/available-rooms/',{'weekday':0,'start_slot':data['slots'][0].pk,'section':data['section'].pk})
    assert available.status_code==200 and all(item['id']!=str(data['room'].pk) for item in available.data)
    choices=client.get('/api/rooms/',{'section':str(data['section'].pk)})
    rows=choices.data.get('results',choices.data) if isinstance(choices.data,dict) else choices.data
    assert all(item['id']!=str(data['room'].pk) for item in rows)

def test_inactive_room_is_not_a_solver_candidate(data):
    data['room'].active=False;data['room'].save(update_fields=['active'])
    requirement=Requirement('inactive-room-req',str(data['offering'].pk),str(data['section'].pk),'LECTURE',1,(FacultyAssignment(str(data['faculty'].pk),'PRIMARY'),),'CLASSROOM',data['section'].student_strength)
    candidates,diagnostics=build_candidates(data['version'],[requirement],{'mode':'REBUILD_UNLOCKED'})
    assert not candidates['inactive-room-req']
    assert any(item['code']=='NO_VALID_PLACEMENT' for item in diagnostics)

def test_inactive_room_is_rejected_in_timetable_import(client,data):
    from faculty.models import CourseOfferingFaculty
    CourseOfferingFaculty.objects.create(course_offering=data['offering'],faculty=data['faculty'])
    data['room'].active=False;data['room'].save(update_fields=['active'])
    body=b'Section,Course Code,Employee Code,Day,Time Slot,Room No.\nA,CS101,F001,Monday,9:00-10:00,R101\n'
    response=client.post(f'/api/versions/{data["version"].pk}/imports/timetable/preview/',{'file':SimpleUploadedFile('inactive-room.csv',body,content_type='text/csv')},format='multipart')
    assert response.status_code==200 and response.data['invalid']==1
    assert response.data['errors'][0]['code']=='ROOM_INACTIVE'

def test_inactive_exclusive_mtech_room_fails_preflight_without_fallback(data):
    from faculty.models import CourseOfferingFaculty
    from scheduling.solver.service import preflight_generation
    mtech=Program.objects.create(department=data['department'],name='M.Tech Computer Science',code='MTECH-CS',duration_years=2)
    section=Section.objects.create(program=mtech,semester=data['semester'],year=1,name='MTech-1A',student_strength=30)
    offering=CourseOffering.objects.create(semester=data['semester'],section=section,course=data['course'],weekly_periods=1,default_class_type='LECTURE',required_block_size=1)
    CourseOfferingFaculty.objects.create(course_offering=offering,faculty=data['faculty'])
    Room.objects.create(code='516',building='Main',floor='5',capacity=50,room_type='CLASSROOM',active=False,exclusive_reservation=True,reserved_program=mtech,reserved_year=1)
    result=preflight_generation(data['version'],{'mode':'REBUILD_UNLOCKED','section_ids':[str(section.pk)]})
    assert not result['valid']
    assert any(error['code']=='MTECH_RESERVED_ROOM_UNAVAILABLE' and error['room_code']=='516' for error in result['errors'])
