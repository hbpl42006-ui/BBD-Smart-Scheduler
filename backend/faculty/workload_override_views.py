from django.db import IntegrityError, transaction
from django.db import connection
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role
from faculty.models import Faculty, FacultyWorkloadOverrideEvent, FacultyWorkloadOverrideRequest
from faculty.workload import (
    MAX_CONSECUTIVE_TEACHING_MINUTES, MAX_DAILY_TEACHING_MINUTES,
    daily_workload_detail, version_schedule_fingerprint,
)
from scheduling.models import TimetableVersion

ADMIN_ROLES = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN, Role.TIMETABLE_COORDINATOR}


def _is_admin(user):
    return bool(user.is_superuser or user.role in ADMIN_ROLES)


def _schema_ready():
    return FacultyWorkloadOverrideRequest._meta.db_table in connection.introspection.table_names()


def _user_label(user):
    return f'{user.first_name} {user.last_name}'.strip() or user.email


def _payload(item, include_history=False):
    faculty = item.faculty
    result = {
        'id': str(item.pk), 'faculty_id': str(faculty.pk),
        'faculty_name': faculty.name or faculty.initials or faculty.employee_code,
        'employee_code': faculty.employee_code,
        'version_id': str(item.version_id), 'version_no': item.version.version_no,
        'version_status': item.version.status, 'weekday': item.weekday,
        'weekday_name': item.get_weekday_display(),
        'normal_daily_limit_minutes': item.normal_daily_limit_minutes,
        'requested_daily_limit_minutes': item.requested_daily_limit_minutes,
        'justification': item.justification, 'status': item.status,
        'requested_by': str(item.requested_by_id),
        'requested_by_name': _user_label(item.requested_by),
        'requested_at': item.requested_at.isoformat(),
        'decided_by': str(item.decided_by_id) if item.decided_by_id else None,
        'decided_at': item.decided_at.isoformat() if item.decided_at else None,
        'decision_remarks': item.decision_remarks,
        'workload': daily_workload_detail(item.version, item.faculty_id, item.weekday),
        'updated_at': item.updated_at.isoformat(),
    }
    if include_history:
        result['history'] = [{
            'id': str(event.pk), 'from_status': event.from_status,
            'to_status': event.to_status, 'actor_id': str(event.actor_id),
            'actor_name': _user_label(event.actor),
            'remarks': event.remarks, 'created_at': event.created_at.isoformat(),
        } for event in item.events.select_related('actor').all()]
    return result


def _visible_queryset(user):
    queryset = FacultyWorkloadOverrideRequest.objects.select_related(
        'faculty', 'version', 'requested_by', 'decided_by',
    )
    if _is_admin(user):
        return queryset
    return queryset.filter(faculty__user_id=user.pk)


class FacultyWorkloadOverrideList(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _schema_ready():
            return Response({'detail': 'Workload approval storage is not installed yet; apply the reviewed faculty migration first.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        queryset = _visible_queryset(request.user)
        for param, field in (('version_id', 'version_id'), ('faculty_id', 'faculty_id'), ('status', 'status')):
            value = request.query_params.get(param)
            if value:
                queryset = queryset.filter(**{field: value})
        return Response([_payload(item) for item in queryset[:500]])

    def post(self, request):
        if not _schema_ready():
            return Response({'detail': 'Workload approval storage is not installed yet; apply the reviewed faculty migration first.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            version = TimetableVersion.objects.select_related('timetable').get(pk=request.data.get('version_id'))
            faculty = Faculty.objects.get(pk=request.data.get('faculty_id'))
            weekday = int(request.data.get('weekday'))
            requested = int(request.data.get('requested_daily_limit_minutes'))
        except (TimetableVersion.DoesNotExist, Faculty.DoesNotExist, TypeError, ValueError):
            return Response({'detail': 'Provide valid version_id, faculty_id, weekday and requested_daily_limit_minutes.'}, status=status.HTTP_400_BAD_REQUEST)
        justification = str(request.data.get('justification') or '').strip()
        if version.status != TimetableVersion.Status.DRAFT:
            return Response({'detail': 'Overrides can only be requested for a DRAFT version.'}, status=status.HTTP_409_CONFLICT)
        if weekday not in range(5):
            return Response({'detail': 'weekday must be Monday-Friday (0-4).'}, status=status.HTTP_400_BAD_REQUEST)
        if requested <= MAX_DAILY_TEACHING_MINUTES or requested > 360:
            return Response({'detail': 'Requested limit must be between 301 and 360 minutes.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(justification) < 20:
            return Response({'detail': 'Provide an academic justification of at least 20 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        if not _is_admin(request.user) and faculty.user_id != request.user.pk:
            return Response({'detail': 'Faculty may request an exception only for their own faculty profile.'}, status=status.HTTP_403_FORBIDDEN)
        try:
            with transaction.atomic():
                item = FacultyWorkloadOverrideRequest.objects.create(
                    faculty=faculty, version=version, weekday=weekday,
                    normal_daily_limit_minutes=MAX_DAILY_TEACHING_MINUTES,
                    requested_daily_limit_minutes=requested, justification=justification,
                    requested_by=request.user, schedule_fingerprint=version_schedule_fingerprint(version),
                )
                FacultyWorkloadOverrideEvent.objects.create(
                    request=item, from_status='', to_status=item.status,
                    actor=request.user, remarks=justification,
                )
        except IntegrityError:
            return Response({'detail': 'A pending request or approved override already exists for this faculty, version and weekday.'}, status=status.HTTP_409_CONFLICT)
        return Response(_payload(item, include_history=True), status=status.HTTP_201_CREATED)


class FacultyWorkloadOverrideDetail(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, request_id):
        if not _schema_ready():
            return Response({'detail': 'Workload approval storage is not installed yet; apply the reviewed faculty migration first.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        item = get_object_or_404(_visible_queryset(request.user), pk=request_id)
        return Response(_payload(item, include_history=True))

    def post(self, request, request_id, action):
        if not _schema_ready():
            return Response({'detail': 'Workload approval storage is not installed yet; apply the reviewed faculty migration first.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if action not in {'approve', 'reject', 'revoke'}:
            return Response({'detail': 'Unsupported action.'}, status=status.HTTP_404_NOT_FOUND)
        if not _is_admin(request.user):
            return Response({'detail': 'Only authorized academic administrators may decide or revoke overrides.'}, status=status.HTTP_403_FORBIDDEN)
        remarks = str(request.data.get('remarks') or '').strip()
        if action in {'reject', 'revoke'} and len(remarks) < 10:
            return Response({'detail': 'Decision remarks of at least 10 characters are required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            with transaction.atomic():
                item = FacultyWorkloadOverrideRequest.objects.select_for_update().select_related(
                    'faculty', 'version', 'requested_by', 'decided_by',
                ).get(pk=request_id)
                if item.requested_by_id == request.user.pk:
                    return Response({'detail': 'The requester cannot decide their own workload exception.'}, status=status.HTTP_403_FORBIDDEN)
                if action == 'approve':
                    if item.status != FacultyWorkloadOverrideRequest.Status.PENDING:
                        return Response({'detail': 'Only a pending request can be approved.'}, status=status.HTTP_409_CONFLICT)
                    if item.version.status != TimetableVersion.Status.DRAFT:
                        return Response({'detail': 'The target version is no longer a draft.'}, status=status.HTTP_409_CONFLICT)
                    if version_schedule_fingerprint(item.version) != item.schedule_fingerprint:
                        return Response({'detail': 'Request is stale because timetable allocations changed; submit a fresh request.'}, status=status.HTTP_409_CONFLICT)
                    target = FacultyWorkloadOverrideRequest.Status.APPROVED
                elif action == 'reject':
                    if item.status != FacultyWorkloadOverrideRequest.Status.PENDING:
                        return Response({'detail': 'Only a pending request can be rejected.'}, status=status.HTTP_409_CONFLICT)
                    target = FacultyWorkloadOverrideRequest.Status.REJECTED
                else:
                    if item.status != FacultyWorkloadOverrideRequest.Status.APPROVED:
                        return Response({'detail': 'Only an approved request can be revoked.'}, status=status.HTTP_409_CONFLICT)
                    target = FacultyWorkloadOverrideRequest.Status.REVOKED
                old_status = item.status
                item.status = target
                item.decided_by = request.user
                item.decided_at = timezone.now()
                item.decision_remarks = remarks or 'Approved after administrative review.'
                item.save(update_fields=('status', 'decided_by', 'decided_at', 'decision_remarks', 'updated_at'))
                FacultyWorkloadOverrideEvent.objects.create(
                    request=item, from_status=old_status, to_status=target,
                    actor=request.user, remarks=item.decision_remarks,
                )
        except FacultyWorkloadOverrideRequest.DoesNotExist:
            return Response({'detail': 'Request not found.'}, status=status.HTTP_404_NOT_FOUND)
        except IntegrityError:
            return Response({'detail': 'Another approved override already exists for this scope.'}, status=status.HTTP_409_CONFLICT)
        return Response(_payload(item, include_history=True))
