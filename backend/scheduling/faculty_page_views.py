"""One faculty member's timetable page: the data the web page shows, and the PDF of the same page.

The page data is the dictionary the PDF is drawn from (faculty_book.build_page_model), and the PDF is the one the
email feature attaches (timetable_mail.pdf_for). A faculty user can only ever read their own record, and only the live
(published) version. Admins (Super Admin, HOD/Dean) may also pick the latest draft."""
from datetime import timedelta

from django.http import HttpResponse
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import Section
from accounts.app_access import own_faculty
from accounts.models import Role
from faculty.models import Faculty
from common.timefmt import fmt_range
from scheduling.faculty_book import DAYS, build_faculty_book
from scheduling.models import TemporarySchedulePlan
from scheduling.services import temporary_schedules as ts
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
        elif faculty_id is None and own_faculty(user) is not None:
            # "me" for an HOD, Dean, Timetable Coordinator or Super Admin who also teaches: their own record, live only.
            if source != 'live':
                return None, None, Response({'detail': 'Your own page only shows the published timetable.'}, status=403)
            person = own_faculty(user)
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
                                                    'label': version_label(version), 'is_live': version.status == 'PUBLISHED',
                                                    'published_at': version.published_at.isoformat() if version.published_at else None}})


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


class FacultyTemporaryChanges(_Base):
    """GET /api/faculty-timetable-page/me/temporary/: published training and temporary plans that change MY week.

    Same access rules as the other /me/ endpoints (resolve). For each upcoming date it uses the same overlay logic as the
    effective timetable reports (temporary_schedules.resolved_objects), and lists:
    - my regular classes that a plan replaces (cancelled), and
    - plan sessions I take myself (new).
    Draft plans and other faculty members' classes never appear."""
    MAX_DAYS = 120

    @staticmethod
    def _window(slot, length):
        window = ts.slots(slot, length) or [slot]
        return window[0].start_time, window[-1].end_time

    @classmethod
    def _when(cls, slot, length, room):
        start, end = cls._window(slot, length)
        return {'time': fmt_range(start, end), 'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'), 'room': room}

    def get(self, request):
        person, version, problem = self.resolve(request, None)
        if problem:
            return problem
        today = ts.academic_today()
        plans = list(TemporarySchedulePlan.objects.filter(base_timetable_version=version, status='PUBLISHED', end_date__gte=today))
        found = {}
        if plans:
            first = max(today, min(plan.start_date for plan in plans))
            last = min(max(plan.end_date for plan in plans), today + timedelta(days=self.MAX_DAYS))
            with ts.cached_base_entries():
                for day in ts.dates(first, last):
                    base, chosen = ts.resolved_objects(version, day)
                    kept = {entry.pk for entry in base}
                    for entry in ts.base_entries(version, day):
                        if entry.pk in kept or person.pk not in {link.faculty_id for link in entry.faculty_assignments.all()}:
                            continue
                        occupied = {slot.pk for slot in ts.slots(entry.start_slot, entry.block_length)}
                        block = next((b for b, ids in chosen if b.section_id == entry.section_id and b.override_regular_class and ids & occupied), None)
                        if block is None:
                            continue
                        room = 'ONLINE' if entry.delivery_mode == 'ONLINE' else (entry.room.code if entry.room_id else '')
                        found.setdefault(block.plan, []).append({
                            'date': day.isoformat(), 'day': DAYS[day.weekday()] if day.weekday() < len(DAYS) else day.strftime('%a'),
                            'section': entry.section.name, 'course_code': entry.course_offering.course.code,
                            'course_name': entry.course_offering.course.name, 'kind': 'cancelled', 'cancelled': True,
                            'original': self._when(entry.start_slot, entry.block_length, room), 'new': None,
                            'reason': block.title})
                    for block, _ in chosen:
                        if person.pk not in {f.pk for f in block.faculty.all()}:
                            continue
                        room = 'ONLINE' if block.delivery_mode == 'ONLINE' else (block.room.code if block.room_id else '')
                        found.setdefault(block.plan, []).append({
                            'date': day.isoformat(), 'day': DAYS[day.weekday()] if day.weekday() < len(DAYS) else day.strftime('%a'),
                            'section': block.section.name, 'course_code': block.event_type, 'course_name': block.title,
                            'kind': 'new', 'cancelled': False, 'original': None,
                            'new': self._when(block.start_slot, block.block_length, room), 'reason': block.plan.title})
        result = [{'id': str(plan.pk), 'title': plan.title, 'event_type': plan.event_type,
                   'start_date': plan.start_date.isoformat(), 'end_date': plan.end_date.isoformat(),
                   'changes': sorted(changes, key=lambda c: (c['date'], (c['original'] or c['new'])['start'], c['section']))}
                  for plan, changes in sorted(found.items(), key=lambda item: (item[0].start_date, item[0].title))]
        return Response({'today': today.isoformat(), 'version': {'id': str(version.pk), 'label': version_label(version)}, 'plans': result})
