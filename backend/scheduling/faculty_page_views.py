"""One faculty member's timetable page: the data the web page shows, and the PDF of the same page.

The page data is the dictionary the PDF is drawn from (faculty_book.build_page_model), and the PDF is the one the
email feature attaches (timetable_mail.pdf_for). A faculty user can only ever read their own record, and only the live
(published) version. Admins (Super Admin, HOD/Dean) may also pick the latest draft."""
from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import Section
from accounts.models import Role
from faculty.models import Faculty
from scheduling.faculty_book import build_faculty_book
from scheduling.services import timetable_mail
from scheduling.services.sheet_sync import live_version
from scheduling.timetable_book import resolve_version, version_label

ADMIN_ROLES = {Role.SUPER_ADMIN, Role.HOD_OR_DEAN_APPROVER}


class _Base(APIView):
    permission_classes = [IsAuthenticated]

    def resolve(self, request, faculty_id):
        """(faculty, version, error Response). faculty_id None means "me"."""
        user = request.user
        source = request.query_params.get('source', 'live')
        if user.role == Role.FACULTY and not user.is_superuser:
            own = getattr(user, 'faculty_profile', None)
            if own is None:
                return None, None, Response({'code': 'FACULTY_PROFILE_NOT_LINKED', 'detail': 'Your account is not linked to a faculty record. Contact the Timetable Coordinator.'}, status=404)
            if faculty_id is not None and str(faculty_id) != str(own.pk):
                return None, None, Response({'detail': 'You can only open your own timetable.'}, status=403)
            if source != 'live':
                return None, None, Response({'detail': 'Faculty can only see the published timetable.'}, status=403)
            person = own
        elif user.is_superuser or user.role in ADMIN_ROLES:
            if faculty_id is None:
                return None, None, Response({'detail': 'Choose a faculty member.'}, status=400)
            people = Faculty.objects.filter(active=True)
            if not (user.is_superuser or user.role == Role.SUPER_ADMIN):  # HOD/Dean: same scope as the Faculty Workload list
                people = people.filter(department_id__in=Faculty.objects.filter(department__faculties__user=user).values_list('department_id', flat=True))
            person = people.filter(pk=faculty_id).select_related('department__institution').first()
            if person is None:
                return None, None, Response({'detail': 'Faculty not found in your permitted scope.'}, status=404)
        else:
            return None, None, Response({'detail': 'You do not have permission to view faculty timetables.'}, status=403)
        try:
            version = resolve_version(source) if source == 'draft' else live_version()
            if source not in ('live', 'draft'):
                raise LookupError('Choose Live (published) or Latest draft.')
        except LookupError as error:
            return None, None, Response({'detail': str(error)}, status=404)
        if version is None:
            return None, None, Response({'detail': 'There is no published timetable yet.'}, status=404)
        return person, version, None

    @staticmethod
    def build(person, version):
        info = {}
        built = build_faculty_book(Section.objects.all(), include_empty=True, version=version, info=info, only=[person.pk])
        return (built[0], info['models'][person.pk]) if built else (None, None)


class FacultyTimetablePage(_Base):
    def get(self, request, faculty_id=None):
        person, version, problem = self.resolve(request, faculty_id)
        if problem:
            return problem
        _, model = self.build(person, version)
        if model is None:
            return Response({'detail': 'No timetable could be built.'}, status=404)
        return Response({'page': model, 'version': {'id': str(version.pk), 'version_no': version.version_no, 'status': version.status,
                                                    'label': version_label(version), 'is_live': version.status == 'PUBLISHED'}})


class FacultyTimetablePdf(_Base):
    def get(self, request, faculty_id=None):
        person, version, problem = self.resolve(request, faculty_id)
        if problem:
            return problem
        pdf, _ = self.build(person, version)
        if pdf is None:
            return Response({'detail': 'No timetable could be built.'}, status=404)
        response = HttpResponse(pdf, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{timetable_mail.file_name(person, version)}"'
        response['Cache-Control'] = 'no-store'
        return response
