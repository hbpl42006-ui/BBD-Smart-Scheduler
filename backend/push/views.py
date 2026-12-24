"""/api/me/devices/: a faculty member registers or removes the phone that should receive push notifications."""
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role

from .models import DeviceToken


def _faculty_only(request):
    if request.user.role != Role.FACULTY:
        return Response({'detail': 'Push notifications are only for faculty accounts.'}, status=403)
    return None


def _token(request):
    value = str(request.data.get('token') or request.query_params.get('token') or '').strip()
    return value if 20 <= len(value) <= 512 else ''


class MyDevices(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if (denied := _faculty_only(request)):
            return denied
        rows = DeviceToken.objects.filter(user=request.user, active=True)
        return Response([{'id': str(d.pk), 'platform': d.platform, 'device_name': d.device_name, 'app_version': d.app_version,
                          'token_end': d.token[-6:], 'last_seen_at': d.last_seen_at.isoformat()} for d in rows])

    def post(self, request):
        """Register (or refresh) this phone. A token seen before on another account moves to this account."""
        if (denied := _faculty_only(request)):
            return denied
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
        if (denied := _faculty_only(request)):
            return denied
        deleted, _ = DeviceToken.objects.filter(user=request.user, token=_token(request)).delete()
        return Response(status=204) if deleted else Response({'detail': 'This device is not registered to you.'}, status=404)


class UnregisterDevice(MyDevices):
    """POST alias of DELETE for clients that cannot send a body with DELETE."""
    def post(self, request):
        return self.delete(request)
