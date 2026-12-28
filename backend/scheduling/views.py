from django.db import transaction
from django.db.models import Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from scheduling.models import Timetable,TimetableVersion,ScheduleEntry,ScheduleEntryFaculty,TimetableSourceReservation
from scheduling.serializers import TimetableSerializer,TimetableVersionSerializer,ScheduleEntrySerializer
from scheduling.services.validation import validate_entry,validate_version
from common.permissions import RolePermission
from scheduling.services.audit import record
from accounts.models import Role,User
from notifications.services import notify
from faculty.models import Faculty
from drf_spectacular.utils import extend_schema, inline_serializer
from drf_spectacular.types import OpenApiTypes
from rest_framework import serializers
from django.utils import timezone
from common.models import TimeSlot
from accounts.models import Role
from scheduling.weekdays import WORKING_DAYS, WEEKEND_DAYS, WEEKEND_ERROR_CODE, WEEKDAY_NAMES

def _weekend_entry_conflicts(entries):
    return [{'code':WEEKEND_ERROR_CODE,'entry_id':str(row['id']),'weekday':row['weekday'],'day':WEEKDAY_NAMES[row['weekday']],'message':'Classes can only be scheduled Monday through Friday.'}
            for row in entries.filter(weekday__in=WEEKEND_DAYS).values('id','weekday')]

class TimetableList(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request): return Response(TimetableSerializer(Timetable.objects.select_related('semester','department'),many=True).data)
    def post(self,request):
        if not RolePermission().has_permission(request,self): return Response({'detail':'Permission denied'},403)
        s=TimetableSerializer(data=request.data); s.is_valid(raise_exception=True)
        with transaction.atomic():
            t=s.save(created_by=request.user); version=TimetableVersion.objects.create(timetable=t,version_no=1,created_by=request.user); record('TIMETABLE_CREATED',request.user,timetable=t,version=version,entity_type='Timetable',entity_id=t.pk,new_data={'title':t.title}); record('VERSION_CREATED',request.user,timetable=t,version=version,entity_type='TimetableVersion',entity_id=version.pk)
        return Response(TimetableSerializer(t).data,status=201)
class TimetableDetail(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,timetable_id):
        timetable=Timetable.objects.filter(pk=timetable_id).select_related('semester','department').first()
        if timetable is None: return Response({'detail':'Timetable not found.'},status=404)
        return Response(TimetableSerializer(timetable).data)
class VersionList(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,timetable_id): return Response(TimetableVersionSerializer(TimetableVersion.objects.filter(timetable_id=timetable_id),many=True).data)
    def post(self,request,timetable_id):
        if not RolePermission().has_permission(request,self): return Response({'detail':'Permission denied'},403)
        with transaction.atomic():
            timetable=Timetable.objects.filter(pk=timetable_id).first()
            if timetable is None: return Response({'detail':'Timetable not found.'},status=404)
            source_id=request.data.get('source_version')
            source=TimetableVersion.objects.filter(timetable=timetable,pk=source_id).first() if source_id else TimetableVersion.objects.filter(timetable=timetable).order_by('-version_no').first()
            if source_id and source is None: return Response({'detail':'Source timetable version not found.'},status=404)
            if source:
                weekend_conflicts=_weekend_entry_conflicts(source.entries)
                if weekend_conflicts:return Response({'code':WEEKEND_ERROR_CODE,'conflicts':weekend_conflicts,'detail':'Cannot clone a version containing Saturday or Sunday entries.'},status=400)
            next_version_no=(TimetableVersion.objects.filter(timetable=timetable).order_by('-version_no').values_list('version_no',flat=True).first() or 0)+1
            version=TimetableVersion.objects.create(timetable=timetable,version_no=next_version_no,created_by=request.user,previous_version=source)
            if source:
                for entry in source.entries.all():
                    clone=ScheduleEntry.objects.create(version=version,section=entry.section,course_offering=entry.course_offering,weekday=entry.weekday,start_slot=entry.start_slot,block_length=entry.block_length,room=entry.room,entry_type=entry.entry_type,delivery_mode=entry.delivery_mode,locked=entry.locked,note=entry.note,external_trainer=entry.external_trainer); clone.faculty_assignments.set(entry.faculty_assignments.all())
                clone_source_reservations(source,version)
            record('VERSION_CLONED' if source else 'VERSION_CREATED',request.user,timetable=timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk,metadata={'source_version':str(source.pk)} if source else {'initial_draft':True})
        return Response(TimetableVersionSerializer(version).data,status=201)
class EntryList(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,version_id):
        # Every entry of a version is everyone's timetable. Faculty read their own week from /api/me/faculty-timetable/.
        if getattr(request.user,'role',None)==Role.FACULTY and not request.user.is_superuser:
            return Response({'detail':'You do not have permission to view all timetable entries.'},403)
        return Response(ScheduleEntrySerializer(ScheduleEntry.objects.filter(version_id=version_id).select_related('course_offering__course','section','room','start_slot'),many=True).data)
    def post(self,request,version_id):
        if not RolePermission().has_permission(request,self): return Response({'detail':'Permission denied'},403)
        version=TimetableVersion.objects.get(pk=version_id)
        if version.status!='DRAFT': return Response({'detail':'Only draft versions can be changed.'},409)
        conflicts=validate_entry(version,request.data)
        if conflicts:return Response({'valid':False,'conflicts':conflicts},400)
        data={k:v for k,v in request.data.items() if k not in ('faculty_assignments','faculty_ids')};s=ScheduleEntrySerializer(data={**data,'version':str(version.pk)});s.is_valid(raise_exception=True); entry=s.save(); self._save_faculty(entry,request.data); record('ENTRY_CREATED',request.user,timetable=version.timetable,version=version,entity_type='ScheduleEntry',entity_id=entry.pk,new_data=ScheduleEntrySerializer(entry).data); return Response(ScheduleEntrySerializer(entry).data,status=201)
    @staticmethod
    def _save_faculty(entry,data):
        assignments=data.get('faculty_assignments')
        if assignments is None and data.get('faculty_ids') is not None: assignments=[{'faculty_id':x,'role':'PRIMARY' if i==0 else 'CO_FACULTY'} for i,x in enumerate(data['faculty_ids'])]
        if assignments is not None:
            ScheduleEntryFaculty.objects.filter(schedule_entry=entry).delete()
            ScheduleEntryFaculty.objects.bulk_create([ScheduleEntryFaculty(schedule_entry=entry,faculty_id=x['faculty_id'],role=x.get('role','PRIMARY')) for x in assignments])
class EntryDetail(APIView):
    permission_classes=[IsAuthenticated]
    def patch(self,request,version_id,entry_id):
        if not RolePermission().has_permission(request,self): return Response({'detail':'Permission denied'},403)
        entry=ScheduleEntry.objects.get(pk=entry_id,version_id=version_id)
        if entry.locked:return Response({'detail':'Locked entries cannot be edited.'},409)
        if entry.version.status!='DRAFT':return Response({'detail':'Only drafts can be edited.'},409)
        data={**{'section':entry.section_id,'course_offering':entry.course_offering_id,'weekday':entry.weekday,'start_slot':entry.start_slot_id,'block_length':entry.block_length,'room':entry.room_id},**request.data}; conflicts=validate_entry(entry.version,data,entry.pk)
        if conflicts:return Response({'valid':False,'conflicts':conflicts},400)
        old=ScheduleEntrySerializer(entry).data;data={k:v for k,v in request.data.items() if k not in ('faculty_assignments','faculty_ids')};s=ScheduleEntrySerializer(entry,data=data,partial=True);s.is_valid(raise_exception=True);entry=s.save();EntryList._save_faculty(entry,request.data);record('ENTRY_UPDATED',request.user,timetable=entry.version.timetable,version=entry.version,entity_type='ScheduleEntry',entity_id=entry.pk,old_data=old,new_data=ScheduleEntrySerializer(entry).data);return Response(ScheduleEntrySerializer(entry).data)
    def delete(self,request,version_id,entry_id):
        if not RolePermission().has_permission(request,self):return Response({'detail':'Permission denied'},403)
        entry=ScheduleEntry.objects.get(pk=entry_id,version_id=version_id)
        if entry.locked or entry.version.status!='DRAFT':return Response({'detail':'Entry cannot be deleted.'},409)
        record('ENTRY_DELETED',request.user,timetable=entry.version.timetable,version=entry.version,entity_type='ScheduleEntry',entity_id=entry.pk,old_data=ScheduleEntrySerializer(entry).data);entry.delete();return Response(status=204)
class ValidateEntry(APIView):
    permission_classes=[IsAuthenticated]
    def post(self,request,version_id):
        version=TimetableVersion.objects.get(pk=version_id)
        # The builder sends the edited ScheduleEntry as `id`. Keep the older
        # explicit field as a compatibility fallback for existing clients.
        current_entry_id=request.data.get('id') or request.data.get('exclude_entry_id')
        conflicts=validate_entry(version,request.data,current_entry_id)
        return Response({'valid':not conflicts,'conflicts':conflicts})

class SourceReservationView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,version_id):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.TIMETABLE_COORDINATOR,Role.HOD_OR_DEAN_APPROVER}):
            return Response({'detail':'You do not have permission to view source reservations.'},403)
        from scheduling.services.source_reservations import reservation_storage_available
        if not reservation_storage_available():return Response([])
        rows=TimetableSourceReservation.objects.filter(version_id=version_id).select_related('section','time_slot').order_by('section__name','weekday','time_slot__order')
        return Response([{'id':str(row.pk),'section_id':str(row.section_id),'section':row.section.name,
            'weekday':row.weekday,'time_slot_id':str(row.time_slot_id),'time_slot':row.time_slot.label,
            'annotation_type':row.annotation_type,'workbook':row.original_workbook,'worksheet':row.worksheet,
            'source_cell':row.source_cell,'source_anchor_cell':row.source_anchor_cell,
            'source_value':row.source_value,'source_period_span':row.source_period_span,
            'audit_metadata':row.audit_metadata} for row in rows])

    def post(self,request,version_id,action):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN}):
            return Response({'detail':'Academic administrator authorization is required.'},403)
        version=TimetableVersion.objects.select_related('timetable').filter(pk=version_id).first()
        if not version:return Response({'detail':'Timetable version not found.'},404)
        source=request.FILES.get('source_file')
        if source is None:return Response({'detail':'Upload the official workbook as source_file.'},400)
        from scheduling.services.lib_reservation_import import preview_lib_reservations,commit_lib_reservations
        try:
            preview=preview_lib_reservations(version,source,source.name)
            if action=='preview':
                preview.pop('_insert_rows',None)
                return Response(preview)
            if action!='commit' or str(request.data.get('confirm_commit','')).casefold() not in {'true','1','yes'}:
                return Response({'detail':'Commit requires confirm_commit=true on the dedicated commit endpoint.'},400)
            if preview['existing_entry_conflicts'] and str(request.data.get('acknowledge_existing_conflicts','')).casefold() not in {'true','1','yes'}:
                return Response({'detail':'Explicitly acknowledge existing entry conflicts; they will not be changed.','preview':{k:v for k,v in preview.items() if k!='_insert_rows'}},409)
            created=commit_lib_reservations(version,preview,request.user,str(request.data.get('approval_note','')))
            record('SOURCE_RESERVATIONS_COMMITTED',request.user,timetable=version.timetable,version=version,
                   entity_type='TimetableSourceReservation',entity_id=version.pk,
                   metadata={'annotation_type':'LIB','created_count':len(created),
                             'workbook':source.name,'workbook_sha256':preview['workbook_sha256'],
                             'approval_note':str(request.data.get('approval_note','')).strip(),
                             'existing_entry_conflict_count':len(preview['existing_entry_conflicts'])})
            return Response({'created_count':len(created),'existing_entry_conflicts':preview['existing_entry_conflicts']},status=201)
        except (ValueError, OSError) as exc:
            return Response({'detail':str(exc)},400)
class EntryLock(APIView):
    permission_classes=[IsAuthenticated]
    def post(self,request,entry_id):
        if not RolePermission().has_permission(request,self):return Response({'detail':'Permission denied'},403)
        entry=ScheduleEntry.objects.get(pk=entry_id); entry.locked=True;entry.save(update_fields=['locked']);record('ENTRY_LOCKED',request.user,timetable=entry.version.timetable,version=entry.version,entity_type='ScheduleEntry',entity_id=entry.pk);return Response(ScheduleEntrySerializer(entry).data)
class EntryUnlock(EntryLock):
    def post(self,request,entry_id):
        if not RolePermission().has_permission(request,self):return Response({'detail':'Permission denied'},403)
        entry=ScheduleEntry.objects.get(pk=entry_id);entry.locked=False;entry.save(update_fields=['locked']);record('ENTRY_UNLOCKED',request.user,timetable=entry.version.timetable,version=entry.version,entity_type='ScheduleEntry',entity_id=entry.pk);return Response(ScheduleEntrySerializer(entry).data)
class SectionTimetable(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,version_id):
        section_id=request.query_params.get('section')
        if getattr(request.user,'role',None)==Role.FACULTY and not ScheduleEntryFaculty.objects.filter(schedule_entry__version_id=version_id,schedule_entry__section_id=section_id,faculty__user=request.user).exists(): return Response({'detail':'You do not have access to this section timetable.'},status=403)
        qs=ScheduleEntry.objects.filter(version_id=version_id,section_id=section_id).select_related('start_slot','room','course_offering__course').prefetch_related('faculty_assignments__faculty__user');return Response({'version':version_id,'entries':ScheduleEntrySerializer(qs,many=True).data})
class FacultyTimetable(SectionTimetable):
    def get(self,request,version_id):
        faculty_id=request.query_params.get('faculty')
        if getattr(request.user,'role',None)==Role.FACULTY and not request.user.is_superuser:
            # Faculty see only their own timetable, whatever id is asked for.
            own=getattr(request.user,'faculty_profile',None)
            if own is None:return Response({'code':'FACULTY_PROFILE_NOT_LINKED','detail':'Your account is not linked to a faculty record.'},status=404)
            if faculty_id and str(faculty_id)!=str(own.pk):return Response({'detail':'You can only open your own timetable.'},status=403)
            faculty_id=own.pk
        qs=ScheduleEntry.objects.filter(version_id=version_id,faculty_assignments__faculty_id=faculty_id).distinct().select_related('start_slot','room','course_offering__course');return Response({'version':version_id,'entries':ScheduleEntrySerializer(qs,many=True).data})

def _faculty_weekly_payload(faculty, version):
    timetable = version.timetable
    qs = (ScheduleEntry.objects.filter(version=version, faculty_assignments__faculty=faculty)
          .distinct().select_related('start_slot', 'room', 'section__program',
                                     'section__semester', 'course_offering__course')
          .prefetch_related('faculty_assignments__faculty__user'))
    entries = list(qs)
    from scheduling.services import combined_classes
    once = [group[0] for group in combined_classes.group(entries)]  # a combined class counts once in the summary
    entry_data = ScheduleEntrySerializer(entries, many=True).data
    for item, entry in zip(entry_data, entries):
        item.update({
            'weekday_name': entry.get_weekday_display(),
            'start_slot_label': entry.start_slot.label,
            'start_slot_order': entry.start_slot.order,
            'section_name': entry.section.name,
            'section_year': entry.section.year,
            'program_name': entry.section.program.name,
            'semester_name': entry.section.semester.name,
        })
    first_slot = entries[0].start_slot if entries else None
    slot_qs = TimeSlot.objects.filter(template_id=first_slot.template_id).order_by('order') if first_slot else TimeSlot.objects.none()
    slots = [{'id': str(slot.id), 'label': slot.label, 'order': slot.order,
              'start_time': slot.start_time.isoformat(), 'end_time': slot.end_time.isoformat(),
              'is_break': slot.is_break} for slot in slot_qs]
    faculty_name = (f'{faculty.user.first_name} {faculty.user.last_name}'.strip()
                    if faculty.user else '') or faculty.name or faculty.initials or faculty.employee_code
    total_periods = sum(entry.block_length for entry in once)
    return {
        'faculty': {'id': str(faculty.id), 'name': faculty_name,
                    'employee_code': faculty.employee_code, 'department': faculty.department.name},
        'timetable': {'id': str(timetable.id), 'title': timetable.title,
                      'academic_session': timetable.academic_session.name, 'semester': timetable.semester.name},
        'version': {'id': str(version.id), 'version_no': version.version_no, 'status': version.status},
        'time_slots': slots, 'entries': entry_data,
        'summary': {'total_periods': total_periods, 'entry_count': len(once),
                    'lecture_periods': sum(entry.block_length for entry in once if entry.entry_type == 'LECTURE'),
                    'practical_periods': sum(entry.block_length for entry in once if entry.entry_type == 'PRACTICAL'),
                    'course_count': len({str(entry.course_offering.course_id) for entry in entries}),
                    'section_count': len({str(entry.section_id) for entry in entries}),
                    'online_periods': sum(entry.block_length for entry in once if entry.delivery_mode == 'ONLINE'),
                    'offline_periods': sum(entry.block_length for entry in once if entry.delivery_mode == 'OFFLINE')},
    }

def _published_version_for_faculty(faculty):
    return (TimetableVersion.objects.filter(timetable__active=True,
            timetable__department=faculty.department, status='PUBLISHED',
            entries__faculty_assignments__faculty=faculty)
            .select_related('timetable__academic_session', 'timetable__semester', 'timetable__institution')
            .distinct().order_by('-published_at', '-version_no').first())
class MyFacultyTimetable(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        
        faculty=getattr(request.user,'faculty_profile',None)
        if not faculty:return Response({'detail':'No Faculty profile is linked to this account.'},status=404)
        version=TimetableVersion.objects.filter(timetable__active=True,timetable__department=faculty.department,status='PUBLISHED',entries__faculty_assignments__faculty=faculty).select_related('timetable__academic_session','timetable__semester').distinct().order_by('-published_at','-version_no').first()
        if not version:return Response({'faculty':{'id':str(faculty.id),'name':faculty.initials or faculty.employee_code},'entries':[],'message':'No published timetable is available yet.'})
        timetable=version.timetable
        qs=ScheduleEntry.objects.filter(version=version,faculty_assignments__faculty=faculty).distinct().select_related('start_slot','room','section','course_offering__course').prefetch_related('faculty_assignments__faculty__user')
        user_name=f'{faculty.user.first_name} {faculty.user.last_name}'.strip() if faculty.user else ''
        sections=list(version.entries.filter(faculty_assignments__faculty=faculty).select_related('section__program','section__semester').values('section_id','section__name','section__year','section__program__name','section__semester__name','section__semester__number').distinct())
        return Response({'faculty':{'id':str(faculty.id),'name':user_name or faculty.initials or faculty.employee_code,'department':faculty.department.name},'timetable':{'id':str(timetable.id),'title':timetable.title,'academic_session':timetable.academic_session.name,'semester':timetable.semester.name},'version':{'id':str(version.id),'version_no':version.version_no,'status':version.status},'sections':[{'id':str(row['section_id']),'name':row['section__name'],'year':row['section__year'],'program_name':row['section__program__name'],'semester_name':row['section__semester__name'],'semester_number':row['section__semester__number']} for row in sections],'entries':ScheduleEntrySerializer(qs,many=True).data})

class FacultyWeeklyTimetable(APIView):
    permission_classes = [IsAuthenticated]
    def _department_scope(self, request):
        if request.user.is_superuser or request.user.role == Role.SUPER_ADMIN:
            return None
        if request.user.role == Role.HOD_OR_DEAN_APPROVER:
            return Faculty.objects.filter(department__faculties__user=request.user).values_list('department_id', flat=True).distinct()
        return ()
    def get(self, request, faculty_id=None):
        role = request.user.role
        is_self_endpoint = request.path.rstrip('/').endswith('/me')
        if is_self_endpoint:
            if role != Role.FACULTY or request.user.is_superuser:
                return Response({'detail': 'The self workload endpoint is restricted to Faculty users.'}, status=403)
            faculty = getattr(request.user, 'faculty_profile', None)
            if not faculty:
                return Response({'code': 'FACULTY_PROFILE_NOT_LINKED', 'detail': 'No Faculty profile is linked to this account.'}, status=404)
        elif role == Role.FACULTY and not request.user.is_superuser:
            return Response({'detail': 'Faculty users must use the self workload endpoint.'}, status=403)
        elif role in {Role.SUPER_ADMIN, Role.HOD_OR_DEAN_APPROVER} or request.user.is_superuser:
            scope = self._department_scope(request)
            selectable = Faculty.objects.select_related('department', 'user').filter(active=True)
            if scope is not None:
                selectable = selectable.filter(department_id__in=scope)
            if not faculty_id:
                return Response([{'id': str(f.pk), 'name': (f'{f.user.first_name} {f.user.last_name}'.strip() if f.user else '') or f.name or f.initials or f.employee_code, 'employee_code': f.employee_code, 'department': f.department.name} for f in selectable.order_by('department__name', 'name', 'employee_code')])
            faculty = selectable.filter(pk=faculty_id).first()
            if not faculty:
                return Response({'detail': 'Faculty not found in your permitted scope.'}, status=404)
        else:
            return Response({'detail': 'You do not have permission to view Faculty workloads.'}, status=403)
        version = _published_version_for_faculty(faculty)
        if not version:
            return Response({'faculty': {'id': str(faculty.id), 'name': faculty.name or faculty.initials or faculty.employee_code}, 'entries': [], 'message': 'No published timetable is available yet.'})
        return Response(_faculty_weekly_payload(faculty, version))
class RoomAllocation(SectionTimetable):
    def get(self,request,version_id):
        # Every room's classes are everyone's timetable: staff only. Faculty see their own week elsewhere.
        if getattr(request.user,'role',None)==Role.FACULTY and not request.user.is_superuser:
            return Response({'detail':'Room allocation is for staff only.'},status=403)
        qs=ScheduleEntry.objects.filter(version_id=version_id).select_related('start_slot','room','section','course_offering__course');return Response({'version':version_id,'entries':ScheduleEntrySerializer(qs,many=True).data})
class AvailableRooms(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,version_id):
        from rooms.models import Room
        from common.models import TimeSlot
        try: weekday=int(request.query_params.get('weekday'))
        except (TypeError,ValueError): return Response({'detail':'A valid weekday is required.'},status=400)
        if weekday not in WORKING_DAYS:return Response({'code':WEEKEND_ERROR_CODE,'detail':'Classes can only be scheduled Monday through Friday.'},status=400)
        start_id=request.query_params.get('start_slot'); block=int(request.query_params.get('block_length',1)); start=TimeSlot.objects.filter(pk=start_id).first(); slots=list(TimeSlot.objects.filter(template=start.template,order__gte=start.order).order_by('order')[:block]) if start else []; occupied=set()
        section_id=request.query_params.get('section'); year=request.query_params.get('year'); offering_id=request.query_params.get('course_offering')
        if section_id:
            from academics.models import Section
            section=Section.objects.select_related('program').filter(pk=section_id).first()
            if not section:return Response({'detail':'Section not found.'},status=400)
            year=section.year
        try: year=int(year) if year not in (None,'') else None
        except (TypeError,ValueError): return Response({'detail':'Year must be between 1 and 4.'},status=400)
        if year is not None and year not in (1,2,3,4):return Response({'detail':'Year must be between 1 and 4.'},status=400)
        for entry in ScheduleEntry.objects.filter(version_id=version_id,weekday=weekday).select_related('start_slot'):
            used=TimeSlot.objects.filter(template=entry.start_slot.template,order__gte=entry.start_slot.order).order_by('order').values_list('pk',flat=True)[:entry.block_length]
            if set(used)&{x.pk for x in slots}: occupied.add(entry.room_id)
        qs=Room.objects.select_related('reserved_program').filter(active=True,capacity__gte=request.query_params.get('capacity',0)).exclude(pk__in=occupied)
        from rooms.services.eligibility import room_section_error, required_course_room_code, required_mtech_room_code
        offering=None
        if offering_id and section_id:
            from academics.models import CourseOffering
            offering=CourseOffering.objects.select_related('course').filter(pk=offering_id,section_id=section_id).first()
        if year is not None:
            year_filter=Q(allowed_year__isnull=True)|Q(allowed_year=year)
            if section_id and offering:
                year_filter|=Q(eligibility_exceptions__active=True,eligibility_exceptions__allow=True,eligibility_exceptions__program_id=section.program_id,eligibility_exceptions__year=year,eligibility_exceptions__course=offering.course)
            qs=qs.filter(year_filter)
        if section_id:
            required_code=required_mtech_room_code(section)
            fixed_code=required_course_room_code(offering) if offering else None
            if required_code or fixed_code:qs=qs.filter(code=required_code or fixed_code)
            reservation_filter=Q(exclusive_reservation=False) | Q(reserved_program_id=section.program_id,reserved_year=section.year)
            if offering:
                reservation_filter|=Q(eligibility_exceptions__active=True,eligibility_exceptions__allow=True,eligibility_exceptions__program_id=section.program_id,eligibility_exceptions__year=section.year,eligibility_exceptions__course=offering.course)
            qs=qs.filter(reservation_filter)
        room_type=request.query_params.get('room_type');
        if room_type: qs=qs.filter(room_type=room_type)
        if slots: qs=qs.exclude(availabilities__weekday=weekday,availabilities__time_slot__in=slots,availabilities__status__in=['BLOCKED','MAINTENANCE'])
        return Response([{'id':str(r.id),'code':r.code,'building':r.building,'floor':r.floor,'capacity':r.capacity,'room_type':r.room_type,'allowed_year':r.allowed_year,'reserved_program':str(r.reserved_program_id) if r.reserved_program_id else None,'reserved_program_name':r.reserved_program.name if r.reserved_program_id else None,'reserved_year':r.reserved_year,'exclusive_reservation':r.exclusive_reservation} for r in qs.distinct() if not section_id or not room_section_error(r,section,offering.course if offering else None,required_course_room_code(offering) if offering else None)])
class ValidateVersion(APIView):
    permission_classes=[IsAuthenticated]
    def post(self,request,version_id): return Response(validate_version(TimetableVersion.objects.get(pk=version_id)))

def _can(request, roles):
    return request.user.is_superuser or request.user.role in roles

def _validation(version):
    result=validate_version(version)
    if not version.entries.exists():
        result['valid']=False; result['conflicts'].append({'type':'EMPTY_TIMETABLE','severity':'ERROR','message':'Timetable must contain at least one schedule entry.'})
    return result

class VersionLifecycle(APIView):
    permission_classes=[IsAuthenticated]
    action=None
    def post(self,request,version_id):
        with transaction.atomic():
            version=TimetableVersion.objects.select_for_update().select_related('timetable').get(pk=version_id)
            now=timezone.now()
            if self.action=='submit':
                if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.TIMETABLE_COORDINATOR}): return Response({'detail':'You do not have permission to submit timetables.'},403)
                if version.status!='DRAFT': return Response({'detail':'Only draft versions can be submitted.'},400)
                validation=_validation(version)
                if not validation['valid']: return Response({'detail':'Timetable has blocking conflicts.','validation':validation},400)
                version.status='IN_REVIEW';version.submitted_by=request.user;version.submitted_at=now;version.save(update_fields=['status','submitted_by','submitted_at','updated_at']);record('TIMETABLE_SUBMITTED',request.user,timetable=version.timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk)
                reviewers=User.objects.filter(role__in=[Role.HOD_OR_DEAN_APPROVER,Role.ACADEMIC_ADMIN,Role.SUPER_ADMIN],is_active=True).exclude(pk=request.user.pk);notify(event_type='TIMETABLE_AWAITING_REVIEW',recipients=reviewers,title='Timetable awaiting review',message=f'Timetable v{version.version_no} is awaiting your review.',action_url=f'/timetables/{version.timetable_id}/versions',metadata={'version_id':str(version.pk)},actor=request.user)
            elif self.action in ('approve','reject'):
                if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.HOD_OR_DEAN_APPROVER}): return Response({'detail':'You do not have approval permission.'},403)
                if version.status!='IN_REVIEW': return Response({'detail':'Only versions in review can be reviewed.'},400)
                if self.action=='approve':
                    validation=_validation(version)
                    if not validation['valid']: return Response({'detail':'Timetable has blocking conflicts.','validation':validation},400)
                    version.status='APPROVED';version.approved_by=request.user;version.approved_at=now;version.save(update_fields=['status','approved_by','approved_at','updated_at']);record('TIMETABLE_APPROVED',request.user,timetable=version.timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk)
                    coordinators=User.objects.filter(role=Role.TIMETABLE_COORDINATOR,is_active=True);notify(event_type='TIMETABLE_APPROVED',recipients=coordinators,title='BBD Smart Scheduler - Timetable Approved',message=f'Timetable v{version.version_no} has been approved.',action_url=f'/timetables/{version.timetable_id}/versions',metadata={'version_id':str(version.pk)},actor=request.user)
                else:
                    reason=str(request.data.get('reason','')).strip()
                    if not reason:return Response({'detail':'A rejection reason is required.'},400)
                    version.status='DRAFT';version.rejected_by=request.user;version.rejected_at=now;version.rejection_reason=reason;version.save(update_fields=['status','rejected_by','rejected_at','rejection_reason','updated_at']);record('TIMETABLE_REJECTED',request.user,timetable=version.timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk,metadata={'reason':reason})
                    coordinators=User.objects.filter(role=Role.TIMETABLE_COORDINATOR,is_active=True);notify(event_type='TIMETABLE_REJECTED',recipients=coordinators,title='BBD Smart Scheduler - Timetable Rejected',message=f'Timetable v{version.version_no} was rejected. Reason: {reason}',action_url=f'/timetables/{version.timetable_id}/versions',metadata={'version_id':str(version.pk),'reason':reason},actor=request.user)
            elif self.action=='publish':
                if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN}): return Response({'detail':'You do not have publishing permission.'},403)
                if version.status!='APPROVED': return Response({'detail':'Only approved versions can be published.'},400)
                validation=_validation(version)
                if not validation['valid']: return Response({'detail':'Timetable has blocking conflicts.','validation':validation},400)
                from push import change_notices
                previous_live=change_notices.previous_live(version)
                previous_published=list(TimetableVersion.objects.filter(timetable=version.timetable,status='PUBLISHED').exclude(pk=version.pk))
                for archived in previous_published:
                    archived.status='ARCHIVED'; archived.save(update_fields=['status','updated_at'])
                    record('TIMETABLE_ARCHIVED',request.user,timetable=version.timetable,version=archived,entity_type='TimetableVersion',entity_id=archived.pk,metadata={'superseded_by_version_id':str(version.pk),'superseded_by_version_number':version.version_no})
                version.status='PUBLISHED';version.published_by=request.user;version.published_at=now;version.save(update_fields=['status','published_by','published_at','updated_at']);record('TIMETABLE_PUBLISHED',request.user,timetable=version.timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk)
                from scheduling.services import faculty_mail
                mail_all=faculty_mail.automatic()
                notify_faculty=request.data.get('notify_faculty',True) is not False  # the push; email follows FACULTY_PUBLISH_EMAIL as before
                if previous_live: change_notices.create(version,previous_live,actor=request.user,push=notify_faculty,email=not mail_all)
                else: transaction.on_commit(lambda new=version,actor=request.user,personal=not mail_all: change_notices.announce_first_publish(new,actor,email=personal))
                if mail_all: faculty_mail.queue(version,request.user)
            else:return Response({'detail':'Unsupported lifecycle action.'},400)
        return Response(TimetableVersionSerializer(version).data)

class VersionAudit(APIView):
    permission_classes=[IsAuthenticated]
    @extend_schema(responses=inline_serializer(name='VersionHistoryEvent',fields={'id':serializers.UUIDField(),'event_type':serializers.CharField(),'actor_id':serializers.UUIDField(allow_null=True),'actor_name':serializers.CharField(allow_null=True),'actor_email':serializers.CharField(allow_null=True),'metadata':serializers.DictField(),'created_at':serializers.DateTimeField()}))
    def get(self,request,version_id):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.TIMETABLE_COORDINATOR,Role.HOD_OR_DEAN_APPROVER}): return Response({'detail':'You do not have permission to view lifecycle history.'},403)
        from audit.models import AuditEvent
        events=AuditEvent.objects.filter(version_id=version_id).select_related('actor')
        return Response([{'id':str(event.id),'event_type':event.event_type,'actor_id':str(event.actor_id) if event.actor_id else None,'actor_name':(f'{event.actor.first_name} {event.actor.last_name}'.strip() or event.actor.email) if event.actor else None,'actor_email':event.actor.email if event.actor else None,'metadata':event.metadata,'created_at':event.created_at} for event in events])

class CreateDraft(APIView):
    permission_classes=[IsAuthenticated]
    @extend_schema(request=None,responses=TimetableVersionSerializer)
    def post(self,request,version_id):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.TIMETABLE_COORDINATOR}): return Response({'detail':'You do not have permission to create timetable drafts.'},403)
        with transaction.atomic():
            source=TimetableVersion.objects.select_for_update().select_related('timetable').get(pk=version_id)
            if source.status!='PUBLISHED': return Response({'detail':'Only published versions can be used to create a new draft.'},400)
            weekend_conflicts=_weekend_entry_conflicts(source.entries)
            if weekend_conflicts:return Response({'code':WEEKEND_ERROR_CODE,'conflicts':weekend_conflicts,'detail':'Cannot create a draft from a version containing Saturday or Sunday entries.'},status=400)
            latest=TimetableVersion.objects.select_for_update().filter(timetable=source.timetable).order_by('-version_no').first()
            version=TimetableVersion.objects.create(timetable=source.timetable,version_no=(latest.version_no+1 if latest else 1),created_by=request.user,previous_version=source,notes=f'Created from version {source.version_no}')
            for entry in source.entries.all():
                clone=ScheduleEntry.objects.create(version=version,section=entry.section,course_offering=entry.course_offering,weekday=entry.weekday,start_slot=entry.start_slot,block_length=entry.block_length,room=entry.room,entry_type=entry.entry_type,delivery_mode=entry.delivery_mode,locked=entry.locked,note=entry.note,external_trainer=entry.external_trainer)
                ScheduleEntryFaculty.objects.bulk_create([ScheduleEntryFaculty(schedule_entry=clone,faculty=a.faculty,role=a.role) for a in entry.faculty_assignments.all()])
            clone_source_reservations(source,version)
            record('TIMETABLE_DRAFT_CREATED',request.user,timetable=source.timetable,version=version,entity_type='TimetableVersion',entity_id=version.pk,metadata={'source_version_id':str(source.pk),'new_version_id':str(version.pk),'source_version_number':source.version_no,'new_version_number':version.version_no})
        return Response(TimetableVersionSerializer(version).data,status=201)

def clone_source_reservations(source, target):
    from scheduling.services.source_reservations import reservation_storage_available
    if not reservation_storage_available():return
    rows=TimetableSourceReservation.objects.filter(version=source)
    TimetableSourceReservation.objects.bulk_create([TimetableSourceReservation(
        version=target,section=row.section,weekday=row.weekday,time_slot=row.time_slot,
        annotation_type=row.annotation_type,original_workbook=row.original_workbook,
        worksheet=row.worksheet,source_cell=row.source_cell,source_anchor_cell=row.source_anchor_cell,
        source_value=row.source_value,source_period_span=row.source_period_span,
        audit_metadata={**row.audit_metadata,'cloned_from_version':str(source.pk)},created_by=row.created_by)
        for row in rows])

class VersionCompare(APIView):
    permission_classes=[IsAuthenticated]
    @extend_schema(responses=inline_serializer(name='VersionComparison',fields={'from_version':serializers.DictField(),'to_version':serializers.DictField(),'summary':serializers.DictField(),'added':serializers.ListField(child=serializers.DictField()),'removed':serializers.ListField(child=serializers.DictField()),'changed':serializers.ListField(child=serializers.DictField())}))
    def get(self,request):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.TIMETABLE_COORDINATOR,Role.HOD_OR_DEAN_APPROVER}): return Response({'detail':'You do not have permission to compare timetable versions.'},403)
        left=TimetableVersion.objects.filter(pk=request.query_params.get('from')).first();right=TimetableVersion.objects.filter(pk=request.query_params.get('to')).first()
        if not left or not right:return Response({'detail':'Both versions are required.'},400)
        def rows(version):
            return {(str(e.section_id),str(e.course_offering_id)):{'section':e.section.name,'course':e.course_offering.course.code,'weekday':e.weekday,'start_slot':str(e.start_slot_id),'room':str(e.room_id) if e.room_id else None,'faculty':sorted(str(x) for x in e.faculty_assignments.values_list('faculty_id',flat=True)),'block_length':e.block_length,'entry_type':e.entry_type} for e in version.entries.select_related('section','course_offering__course')}
        a,b=rows(left),rows(right);added=[b[k] for k in b.keys()-a.keys()];removed=[a[k] for k in a.keys()-b.keys()];changed=[{'before':a[k],'after':b[k]} for k in a.keys()&b.keys() if a[k]!=b[k]]
        return Response({'from_version':{'id':str(left.pk),'version_no':left.version_no,'status':left.status},'to_version':{'id':str(right.pk),'version_no':right.version_no,'status':right.status},'summary':{'added':len(added),'removed':len(removed),'changed':len(changed)},'added':added,'removed':removed,'changed':changed})

class ApprovalQueue(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.HOD_OR_DEAN_APPROVER}): return Response({'detail':'You do not have approval permission.'},403)
        versions=TimetableVersion.objects.filter(status='IN_REVIEW').select_related('timetable__department','timetable__academic_session','timetable__semester','submitted_by')
        return Response([{'id':str(v.pk),'timetable':str(v.timetable_id),'title':v.timetable.title,'version_no':v.version_no,'status':v.status,'department':v.timetable.department.name,'academic_session':v.timetable.academic_session.name,'semester':v.timetable.semester.name,'submitted_by':f'{v.submitted_by.first_name} {v.submitted_by.last_name}'.strip() or v.submitted_by.email if v.submitted_by else '—','submitted_at':v.submitted_at,'entry_count':v.entries.count()} for v in versions])

class VersionReview(APIView):
    permission_classes=[IsAuthenticated]
    def get(self,request,version_id):
        if not _can(request,{Role.SUPER_ADMIN,Role.ACADEMIC_ADMIN,Role.HOD_OR_DEAN_APPROVER}): return Response({'detail':'You do not have approval permission.'},403)
        v=TimetableVersion.objects.select_related('timetable','submitted_by').get(pk=version_id)
        name=f'{v.submitted_by.first_name} {v.submitted_by.last_name}'.strip() if v.submitted_by else None
        return Response({'id':str(v.pk),'timetable':v.timetable.title,'timetable_id':str(v.timetable_id),'source_version':str(v.pk),'version_no':v.version_no,'status':v.status,'created_at':v.created_at,'submitted_at':v.submitted_at,'submitted_by':name,'entry_count':v.entries.count()})
