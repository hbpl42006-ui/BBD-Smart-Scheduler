"""/api/me/devices/: a signed-in user registers or removes the phone that should receive push notifications.
/api/me/notification-settings/: class reminder choices, and a test reminder (faculty only).
/api/versions/<id>/change-preview/ and /change-notices/: who a Publish notifies, and how it went (staff only).
/api/push/test/: a TEST push to my own phone, or (Super Admin) to one faculty member's phone."""
from datetime import datetime

from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.app_access import own_faculty
from accounts.models import Role
from faculty.models import Faculty
from scheduling.models import TimetableVersion

from . import change_notices, reminders, services
from .models import DeviceToken, NotificationSettings


def _faculty_only(request):
    """Phones and reminders are for people who teach: app users linked to a Faculty record."""
    if request.user.role == Role.FACULTY or own_faculty(request.user) is not None:
        return None
    return Response({'detail': 'Class reminders are only for accounts linked to a faculty record.'}, status=403)


def _token(request):
    value = str(request.data.get('token') or request.query_params.get('token') or '').strip()
    return value if 20 <= len(value) <= 512 else ''


class MyDevices(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rows = DeviceToken.objects.filter(user=request.user, active=True)
        return Response([{'id': str(d.pk), 'platform': d.platform, 'device_name': d.device_name, 'app_version': d.app_version,
                          'token_end': d.token[-6:], 'last_seen_at': d.last_seen_at.isoformat()} for d in rows])

    def post(self, request):
        """Register (or refresh) this phone. A token seen before on another account moves to this account."""
        token = _token(request)
        if not token:
            return Response({'token': 'A valid push token is required.'}, status=400)
        platform = request.data.get('platform', DeviceToken.Platform.ANDROID)
        if platform not in DeviceToken.Platform.values:
            return Response({'platform': 'Use android or ios.'}, status=400)
        fields = {'user': request.user, 'platform': platform, 'active': True, 'last_seen_at': timezone.now(),
                  'app_version': str(request.data.get('app_version', ''))[:32], 'device_name': str(request.data.get('device_name', ''))[:120]}
        device, created = DeviceToken.objects.update_or_create(token=token, defaults=fields)
        return Response({'id': str(device.pk), 'registered': True}, status=201 if created else 200)

    def delete(self, request):
        """Remove this phone (sign out). Only the caller's own token can be removed."""
        deleted, _ = DeviceToken.objects.filter(user=request.user, token=_token(request)).delete()
        return Response(status=204) if deleted else Response({'detail': 'This device is not registered to you.'}, status=404)


class UnregisterDevice(MyDevices):
    """POST alias of DELETE for clients that cannot send a body with DELETE."""
    def post(self, request):
        return self.delete(request)


class NotificationSettingsView(APIView):
    """GET/PATCH /api/me/notification-settings/: class reminder choices of the signed-in faculty member."""
    permission_classes = [IsAuthenticated]
    FIELDS = ('class_reminders_enabled', 'lead_minutes', 'morning_digest_enabled', 'digest_time', 'quiet_days')

    @staticmethod
    def payload(prefs):
        return {'class_reminders_enabled': prefs.class_reminders_enabled, 'lead_minutes': prefs.lead_minutes,
                'lead_choices': list(NotificationSettings.LEAD_CHOICES), 'morning_digest_enabled': prefs.morning_digest_enabled,
                'digest_time': prefs.digest_time.strftime('%H:%M') if hasattr(prefs.digest_time, 'strftime') else str(prefs.digest_time)[:5],
                'quiet_days': sorted(prefs.quiet_days or []), 'time_zone': reminders.zone().key}

    def get(self, request):
        if (denied := _faculty_only(request)):
            return denied
        return Response(self.payload(reminders.settings_for(request.user)))

    def patch(self, request):
        if (denied := _faculty_only(request)):
            return denied
        prefs = reminders.settings_for(request.user)
        data, errors = request.data, {}
        unknown = set(data) - set(self.FIELDS)
        if unknown:
            errors['detail'] = f'Unknown setting: {", ".join(sorted(unknown))}.'
        for name in ('class_reminders_enabled', 'morning_digest_enabled'):
            if name in data:
                if not isinstance(data[name], bool):
                    errors[name] = 'Use true or false.'
                else:
                    setattr(prefs, name, data[name])
        if 'lead_minutes' in data:
            if data['lead_minutes'] not in NotificationSettings.LEAD_CHOICES or isinstance(data['lead_minutes'], bool):
                errors['lead_minutes'] = f'Choose one of {", ".join(map(str, NotificationSettings.LEAD_CHOICES))} minutes.'
            else:
                prefs.lead_minutes = data['lead_minutes']
        if 'digest_time' in data:
            try:
                prefs.digest_time = datetime.strptime(str(data['digest_time']), '%H:%M').time()
            except ValueError:
                errors['digest_time'] = 'Use HH:MM, for example 07:30.'
        if 'quiet_days' in data:
            days = data['quiet_days']
            if not isinstance(days, list) or any(isinstance(d, bool) or d not in range(7) for d in days):
                errors['quiet_days'] = 'A list of weekdays, 0 (Monday) to 6 (Sunday).'
            else:
                prefs.quiet_days = sorted(set(days))
        if errors:
            return Response(errors, status=400)
        prefs.save()
        return Response(self.payload(prefs))


class TestReminder(APIView):
    """POST /api/me/notification-settings/test/: push a sample reminder (my next class) to my own phones now."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if (denied := _faculty_only(request)):
            return denied
        faculty = getattr(request.user, 'faculty_profile', None)
        if faculty is None:
            return Response({'code': 'FACULTY_PROFILE_NOT_LINKED', 'detail': 'Your account is not linked to a faculty record.'}, status=404)
        if reminders.throttled(request.user, timezone.now()):
            return Response({'detail': 'Too many test reminders. Try again in a minute.'}, status=429)
        alert = reminders.sample(faculty)
        title, body, data = alert.message(faculty.name)
        data['test'] = 'true'
        summary = services.send_now([request.user.pk], kind='class_reminder', title='', body=body, data=data, channel='reminder')
        return Response({'title': title, 'body': body, 'data': data, 'configured': services.configured(), **summary})


def _version_for(request, version_id):
    if not change_notices.can_view(request.user):
        return None, Response({'detail': 'Only staff can see who a Publish notifies.'}, status=403)
    version = TimetableVersion.objects.filter(pk=version_id).select_related('timetable').first()
    if version is None:
        return None, Response({'detail': 'Timetable version not found.'}, status=404)
    return version, None


class ChangePreview(APIView):
    """GET: before Publish, which faculty would get a change notice, with their changes."""
    permission_classes = [IsAuthenticated]

    def get(self, request, version_id):
        version, problem = _version_for(request, version_id)
        if problem:
            return problem
        if version.status == 'PUBLISHED':
            return Response({'detail': 'This version is already published. See its change notices instead.'}, status=400)
        return Response(change_notices.preview(version))


class ChangeNoticeSummary(APIView):
    """GET: after Publish, how the push and email went (sent, failed, no app, pending)."""
    permission_classes = [IsAuthenticated]

    def get(self, request, version_id):
        version, problem = _version_for(request, version_id)
        if problem:
            return problem
        return Response(change_notices.summary(version))


TEST_TITLE = 'TEST: Your timetable changed'


def _sender_name(user):
    return f'{user.first_name} {user.last_name}'.strip() or 'an admin'


class PushTest(APIView):
    """POST {}: a TEST push to my own phone. POST {"faculty_id"}: Super Admin only, to that faculty member's phone."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not change_notices.can_view(request.user):
            return Response({'detail': 'Only staff can send a test notification.'}, status=403)
        faculty_id = request.data.get('faculty_id')
        target = request.user
        if faculty_id:
            if not (request.user.is_superuser or request.user.role == Role.SUPER_ADMIN):
                return Response({'detail': 'Only a Super Admin can send a test to a faculty member.'}, status=403)
            person = Faculty.objects.select_related('user').filter(pk=faculty_id).first()
            if person is None or person.user is None or not DeviceToken.objects.filter(user=person.user, active=True).exists():
                return Response({'detail': 'This faculty member has no phone registered for notifications.'}, status=400)
            target = person.user
        if not services.configured():
            return Response({'detail': 'Push not configured on this server.', 'configured': False}, status=400)
        if not DeviceToken.objects.filter(user=target, active=True).exists():
            return Response({'detail': 'No phone is registered for your account. Sign in to the app on your phone first.'}, status=400)
        body = f'TEST notification sent by {_sender_name(request.user)}. Nothing in the timetable changed.'
        result = services.send_test(target, title=TEST_TITLE, body=body, data={'type': 'timetable_changes_test'})
        return Response({'title': TEST_TITLE, 'body': body, **result})


class PushTestFaculty(APIView):
    """GET: faculty members with an active phone, for the Super Admin's "Send test to a faculty" list."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not (request.user.is_superuser or request.user.role == Role.SUPER_ADMIN):
            return Response({'detail': 'Only a Super Admin can send a test to a faculty member.'}, status=403)
        users = DeviceToken.objects.filter(active=True).values_list('user_id', flat=True)
        people = Faculty.objects.filter(user_id__in=users, user__is_active=True).select_related('user').order_by('name')
        return Response([{'id': str(person.pk), 'name': person.name or person.employee_code, 'employee_code': person.employee_code} for person in people])
