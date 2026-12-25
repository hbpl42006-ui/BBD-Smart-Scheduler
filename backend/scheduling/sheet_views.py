from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role
from scheduling.services.sheet_sync import SheetSyncError, apply_offering_faculty, publish, sync, test_email


class _SuperAdminView(APIView):
    permission_classes = [IsAuthenticated]

    def run(self, request, action):
        if not (request.user.is_superuser or request.user.role == Role.SUPER_ADMIN):
            return Response({'detail': 'Only a Super Admin can sync the timetable.'}, status=403)
        try:
            return Response(action())
        except SheetSyncError as error:
            return Response({'detail': str(error)}, status=400)


class SyncSheet(_SuperAdminView):
    def post(self, request):
        return self.run(request, lambda: sync(request.user))


class PublishSheetDraft(_SuperAdminView):
    def post(self, request, version_id):
        chosen = request.data.get('faculty_ids')  # a list limits the mail to those faculty; missing means everyone
        ids = [str(item) for item in chosen] if isinstance(chosen, list) else None
        notify = request.data.get('notify_faculty', True) is not False  # push to changed faculty unless switched off
        return self.run(request, lambda: publish(version_id, request.user, request.data.get('email_faculty') is True, ids,
                                                 request.data.get('include_empty') is True, notify))


class TestSheetEmail(_SuperAdminView):
    def post(self, request, version_id):
        return self.run(request, lambda: test_email(version_id, request.user, request.data.get('faculty_id')))


class ApplyOfferingFaculty(_SuperAdminView):
    """Without confirmed=true this only previews the change; with it, a database backup is taken first."""

    def post(self, request, version_id):
        return self.run(request, lambda: apply_offering_faculty(version_id, request.user, request.data.get('confirmed') is True))
