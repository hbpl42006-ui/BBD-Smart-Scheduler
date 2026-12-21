from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role
from faculty.models import Faculty
from institutions.models import Department
from . import services
from .models import Broadcast

ALLOWED_ROLES = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN}


def _summary(item):
    return {'id': str(item.id), 'subject': item.subject, 'status': item.status, 'scope': item.scope,
            'total_count': item.total_count, 'sent_count': item.sent_count, 'failed_count': item.failed_count,
            'pending_count': max(item.total_count - item.sent_count - item.failed_count, 0),
            'skipped_count': len(item.skipped), 'created_at': item.created_at, 'finished_at': item.finished_at,
            'created_by': item.created_by.email if item.created_by else ''}


class AdminOnly(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        user = request.user
        if not (user.is_superuser or user.role in ALLOWED_ROLES):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Only an admin can send mail to faculty.')

    @staticmethod
    def parse(data):
        scope = data.get('scope') or 'all'
        ids = lambda key: [str(v) for v in (data.get(key) or [])]
        return scope, ids('department_ids'), ids('faculty_ids')


class BroadcastOptions(AdminOnly):
    def get(self, request):
        from django.conf import settings
        return Response({
            'departments': [{'id': str(d.id), 'name': d.name} for d in Department.objects.order_by('name')],
            'faculty': [{'id': str(f.id), 'name': f.name or f.employee_code or '-', 'employee_code': f.employee_code or '',
                         'department': f.department.name, 'has_email': bool(services._address(f.email))}
                        for f in Faculty.objects.filter(active=True).select_related('department').order_by('name')],
            'subject_prefix': (settings.BROADCAST_SUBJECT_PREFIX or '').strip(),
            'test_mode': bool(settings.BROADCAST_TEST_ADDRESS)})


class BroadcastPreview(AdminOnly):
    def post(self, request):
        scope, departments, people = self.parse(request.data)
        try:
            recipients, skipped = services.select(scope, departments, people)
        except ValueError as error:
            return Response({'detail': str(error)}, status=400)
        return Response({'recipient_count': len(recipients), 'skipped': skipped,
                         'recipients': [{'name': p.name, 'email': a} for p, a in recipients]})


class BroadcastList(AdminOnly):
    def get(self, request):
        return Response([_summary(b) for b in Broadcast.objects.select_related('created_by')[:100]])

    def post(self, request):
        subject, body = str(request.data.get('subject') or '').strip(), str(request.data.get('body') or '').strip()
        if not subject or not body:
            return Response({'detail': 'Write a subject and a message.'}, status=400)
        if request.data.get('confirmed') is not True:
            return Response({'detail': 'Nothing is sent until you confirm. Use Preview, then confirm the send.'}, status=400)
        scope, departments, people = self.parse(request.data)
        try:
            broadcast = services.create(subject, body, scope, request.user, departments, people)
        except ValueError as error:
            return Response({'detail': str(error)}, status=400)
        if not broadcast.total_count:
            broadcast.status = Broadcast.Status.FAILED
            broadcast.save(update_fields=['status'])
            return Response({'detail': 'No faculty with a valid email address was selected.'}, status=400)
        services.start(broadcast.pk)
        broadcast.refresh_from_db()
        return Response(_summary(broadcast), status=201)


class BroadcastDetail(AdminOnly):
    def get(self, request, pk):
        item = Broadcast.objects.select_related('created_by').filter(pk=pk).first()
        if not item:
            return Response({'detail': 'Not found.'}, status=404)
        return Response({**_summary(item), 'body': item.body, 'skipped': item.skipped, 'recipients': [
            {'id': r.id, 'name': r.faculty.name if r.faculty else '', 'email': r.email, 'status': r.status,
             'error': r.error, 'sent_at': r.sent_at} for r in item.recipients.select_related('faculty')]})


class BroadcastRetryFailed(AdminOnly):
    def post(self, request, pk):
        item = Broadcast.objects.filter(pk=pk).first()
        if not item:
            return Response({'detail': 'Not found.'}, status=404)
        if not item.recipients.filter(status__in=['failed', 'pending']).exists():
            return Response({'detail': 'There is nothing to retry.'}, status=400)
        if not services.retry_failed(item):
            return Response({'detail': 'This broadcast is still sending.'}, status=409)
        item.refresh_from_db()
        return Response(_summary(item))
