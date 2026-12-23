"""Screen API for "Email individual timetables": preview, send, test mail to myself, progress and retry."""
from django.conf import settings
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role
from faculty.models import Faculty
from scheduling.models import FacultyTimetableMail as Log, TimetableVersion
from scheduling.services import timetable_mail as mail
from scheduling.services.sheet_sync import live_version

ALLOWED_ROLES = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN}  # the roles that can publish and send mail to faculty today


class _View(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not (request.user.is_superuser or request.user.role in ALLOWED_ROLES):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Only an admin can email timetables to faculty.')

    @staticmethod
    def version(request):
        """Faculty are only ever sent a published timetable, never a draft."""
        wanted = request.data.get('version') or request.query_params.get('version')
        if wanted:
            found = TimetableVersion.objects.select_related('timetable__semester__session').filter(pk=wanted).first()
            if found is None:
                return None, Response({'detail': 'That timetable version does not exist.'}, status=404)
            if found.status != TimetableVersion.Status.PUBLISHED:
                return None, Response({'detail': 'Only a published timetable can be emailed to faculty. Drafts are for your own test mail.'}, status=400)
            return found, None
        found = live_version()
        if found is None:
            return None, Response({'detail': 'There is no published timetable to email.'}, status=404)
        return found, None

    @staticmethod
    def ids(request):
        chosen = request.data.get('faculty_ids')
        return [str(item) for item in chosen] if isinstance(chosen, list) else None  # None means all faculty

    @staticmethod
    def row(item):
        return {'id': str(item.pk), 'faculty': item.faculty_name, 'email': item.email, 'status': item.status,
                'reason': item.reason, 'error': item.error, 'attempts': item.attempts, 'sent_at': item.sent_at}


class TimetableMailOptions(_View):
    def get(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        people = [{'id': str(p.pk), 'name': p.name, 'has_email': bool((p.email or '').strip())}
                  for p in Faculty.objects.filter(active=True).order_by('name')]
        semester = version.timetable.semester
        return Response({**mail.test_mode(), 'configured': mail.configured(), 'faculty': people,
                         'version': {'id': str(version.pk), 'version_no': version.version_no, 'label': f'Live v{version.version_no}',
                                     'semester': f'{semester.name} {semester.session.name}'},
                         'per_minute': settings.TIMETABLE_MAIL_PER_MINUTE})


class TimetableMailPreview(_View):
    def post(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        ids = self.ids(request)
        to_send, skipped = mail.plan(version, ids, request.data.get('include_empty') is True)
        resend_all = request.data.get('resend_all') is True
        already = 0 if resend_all else Log.objects.filter(version=version, status='sent', faculty_id__in=[p.pk for p, _, _ in to_send]).count()
        return Response({'will_send': len(to_send) - already, 'already_sent': already, 'version': f'Live v{version.version_no}',
                         'skipped': [{'name': s['faculty'].name, 'employee_code': s['faculty'].employee_code or '', 'reason': s['reason']} for s in skipped],
                         **mail.test_mode()})


class TimetableMailSend(_View):
    def post(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        if not mail.configured():
            return Response({'detail': 'Email is not set up on this server.'}, status=400)
        ids = self.ids(request)
        if ids is not None and not ids:
            return Response({'detail': 'Select at least one faculty, or choose All faculty.'}, status=400)
        count = mail.prepare(version, ids, request.data.get('include_empty') is True, request.data.get('resend_all') is True)
        started = mail.start(version.pk) if count else False
        return Response({'queued': count, 'started': started, 'counts': mail.summary_counts(version)})


class TimetableMailTest(_View):
    def post(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        person = Faculty.objects.filter(pk=request.data.get('faculty_id'), active=True).first()
        if person is None:
            return Response({'detail': 'Choose a faculty member for the test mail.'}, status=400)
        if not request.user.email:
            return Response({'detail': 'Your account has no email address.'}, status=400)
        try:
            mail.send_test(version, person, request.user.email)
        except Exception as error:
            return Response({'detail': f'The test email could not be sent: {error}'}, status=400)
        return Response({'sent_to': settings.EMAIL_TEST_RECIPIENT or request.user.email, 'faculty': person.name})


class TimetableMailStatus(_View):
    def get(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        rows = Log.objects.filter(version=version)
        return Response({'version': f'Live v{version.version_no}', 'counts': mail.summary_counts(version),
                         'total': rows.exclude(status='skipped').count(), 'rows': [self.row(r) for r in rows]})


class TimetableMailRetryFailed(_View):
    def post(self, request):
        version, problem = self.version(request)
        if problem:
            return problem
        return Response({'started': mail.retry_failed(version), 'counts': mail.summary_counts(version)})
