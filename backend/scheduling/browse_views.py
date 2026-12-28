"""Read only Browse for the mobile app: the published timetable by faculty, section and room, and the workload list.

Only HOD, Dean, Timetable Coordinator and Super Admin may use it (accounts.app_access.can_browse). What each person
sees is limited to the sections of accounts.app_access.browse_sections, which is the same rule the web uses for the
"all section timetables" PDF. Faculty users, other roles and HOD or Dean accounts without departments get 403.

GET only. There is no way to publish, sync, edit or delete anything from here.

    GET /api/browse/options/                          faculty, sections and rooms this user may open
    GET /api/browse/timetable/?kind=faculty&id=<uuid>  one week, grouped by day (kind: faculty, section or room)
    GET /api/browse/workload/                          weekly hours of every faculty member in scope
"""
import re
from collections import defaultdict

from django.core.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.app_access import SCOPE_MISSING_MESSAGE, browse_sections, can_browse
from accounts.models import Role
from common.models import TimeSlot
from faculty.models import Faculty
from faculty.workload import format_hours
from scheduling.services import combined_classes
from scheduling.models import ScheduleEntry
from scheduling.services.sheet_sync import live_version
from scheduling.timetable_book import version_label
from scheduling.weekdays import WEEKDAY_NAMES, WORKING_DAYS

KINDS = ('faculty', 'section', 'room')
NOT_ALLOWED = 'Browse is only for HOD, Dean, Timetable Coordinator and Super Admin.'
OUTSIDE = 'This is outside the departments you can see.'


def _scope(request):
    """(sections, error Response)."""
    if not can_browse(request.user):
        return None, Response({'detail': NOT_ALLOWED}, status=403)
    sections = browse_sections(request.user)
    if sections is None:
        return None, Response({'detail': SCOPE_MISSING_MESSAGE, 'code': 'BROWSE_SCOPE_MISSING'}, status=403)
    return sections, None


def _all_departments(user, sections):
    return user.is_superuser or user.role == Role.SUPER_ADMIN or not user.managed_departments.exists()


def _faculty_people(user, sections):
    """Active faculty whose department is in scope (everyone for Super Admin and an all department Coordinator)."""
    people = Faculty.objects.filter(active=True).select_related('user', 'department')
    if not _all_departments(user, sections):
        people = people.filter(department_id__in=sections.values_list('program__department_id', flat=True))
    return people


def faculty_name(person):
    linked = f'{person.user.first_name} {person.user.last_name}'.strip() if person.user else ''
    return linked or person.name or person.initials or person.employee_code or 'Faculty'


def room_key(code):
    """506 and Lab506 are one physical room (same for 514, 515, 516): compare without the Lab prefix."""
    text = ''.join(c for c in str(code or '').upper() if c.isalnum())
    match = re.fullmatch(r'LAB(\d+)', text)
    return match.group(1) if match else text


def _entries(version, sections):
    return (ScheduleEntry.objects.filter(version=version, section__in=sections, weekday__in=WORKING_DAYS)
            .exclude(entry_type=ScheduleEntry.EntryType.LIBRARY)
            .exclude(course_offering__course__code__iexact='LIB')
            .select_related('section__program__department', 'course_offering__course', 'start_slot', 'room')
            .prefetch_related('faculty_assignments__faculty__user'))


def _version_block(version):
    return {'id': str(version.pk), 'label': version_label(version), 'version_no': version.version_no,
            'published_at': version.published_at.isoformat() if version.published_at else None}


def _no_version():
    return Response({'detail': 'There is no published timetable yet.', 'code': 'NO_PUBLISHED_TIMETABLE'}, status=404)


class BrowseOptions(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections, problem = _scope(request)
        if problem:
            return problem
        version = live_version()
        people = _faculty_people(request.user, sections).order_by('name', 'employee_code')
        section_rows = sections.select_related('program__department').order_by('program__code', 'year', 'name')
        rooms = {}
        if version:
            for code in (_entries(version, sections).exclude(room__isnull=True)
                         .exclude(delivery_mode=ScheduleEntry.DeliveryMode.ONLINE).values_list('room__code', flat=True)):
                rooms.setdefault(room_key(code), set()).add(code)
        return Response({
            'version': _version_block(version) if version else None,
            'all_departments': _all_departments(request.user, sections),
            'faculty': [{'id': str(p.pk), 'name': faculty_name(p), 'employee_code': p.employee_code or '',
                         'department': p.department.name} for p in people],
            'sections': [{'id': str(s.pk), 'name': s.name, 'year': s.year, 'program': s.program.code,
                          'department': s.program.department.name} for s in section_rows],
            'rooms': [{'id': key, 'name': ' / '.join(sorted(codes, key=len))} for key, codes in sorted(rooms.items())],
        })


def _slot_windows(entries):
    """{template_id: [slots in order]} so a block's end time is the end of its last slot."""
    templates = {entry.start_slot.template_id for entry in entries}
    found = defaultdict(list)
    for slot in TimeSlot.objects.filter(template_id__in=templates).order_by('order'):
        found[slot.template_id].append(slot)
    return found


def _window(entry, slots_by_template):
    slots = slots_by_template[entry.start_slot.template_id]
    start = next((i for i, slot in enumerate(slots) if slot.pk == entry.start_slot_id), None)
    if start is None:
        return entry.start_slot.start_time, entry.start_slot.end_time, [entry.start_slot]
    block = slots[start:start + max(entry.block_length, 1)]
    return block[0].start_time, block[-1].end_time, block


def _room_text(entry):
    if entry.delivery_mode == ScheduleEntry.DeliveryMode.ONLINE:
        return 'ONLINE'
    return entry.room.code if entry.room_id else 'Room pending'


def _week(entries):
    """Five days of classes. Rows of the same course, type and time (combined sections) are one class."""
    slots_by_template = _slot_windows(entries)
    days = {day: {} for day in WORKING_DAYS}
    for entry in entries:
        start, end, _ = _window(entry, slots_by_template)
        practical = entry.entry_type == ScheduleEntry.EntryType.PRACTICAL
        course = entry.course_offering.course
        key = (start, end, course.code, practical)
        item = days[entry.weekday].setdefault(key, {
            'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'), 'periods': entry.block_length,
            'code': course.code, 'subject': course.name, 'type': 'Practical' if practical else 'Theory',
            'sections': [], 'rooms': [], 'faculty': [],
        })
        if entry.section.name not in item['sections']:
            item['sections'].append(entry.section.name)
        room = _room_text(entry)
        if room not in item['rooms']:
            item['rooms'].append(room)
        for link in entry.faculty_assignments.all():
            name = faculty_name(link.faculty)
            if name not in item['faculty']:
                item['faculty'].append(name)
        if entry.external_trainer and entry.external_trainer not in item['faculty']:
            item['faculty'].append(entry.external_trainer)
    return [{'day': WEEKDAY_NAMES[day][:3], 'day_full': WEEKDAY_NAMES[day],
             'classes': sorted(days[day].values(), key=lambda item: (item['start'], item['code']))} for day in WORKING_DAYS]


class BrowseTimetable(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections, problem = _scope(request)
        if problem:
            return problem
        kind = request.query_params.get('kind', '')
        target = str(request.query_params.get('id', '')).strip()
        if kind not in KINDS or not target:
            return Response({'detail': 'Choose faculty, section or room, and one of them.'}, status=400)
        version = live_version()
        if not version:
            return _no_version()
        entries = _entries(version, sections)
        if kind == 'faculty':
            try:
                person = _faculty_people(request.user, sections).filter(pk=target).first()
            except (ValueError, ValidationError):  # not a valid id
                person = None
            if person is None:
                return Response({'detail': OUTSIDE}, status=403)
            # Every class of this person in the published timetable. Their department is in scope, so all of it is.
            entries = (ScheduleEntry.objects.filter(version=version, weekday__in=WORKING_DAYS, faculty_assignments__faculty=person)
                       .exclude(entry_type=ScheduleEntry.EntryType.LIBRARY)
                       .select_related('section__program__department', 'course_offering__course', 'start_slot', 'room')
                       .prefetch_related('faculty_assignments__faculty__user').distinct())
            title, subtitle = faculty_name(person), ' | '.join(x for x in (person.employee_code, person.department.name) if x)
        elif kind == 'section':
            try:
                section = sections.select_related('program__department').filter(pk=target).first()
            except (ValueError, ValidationError):
                section = None
            if section is None:
                return Response({'detail': OUTSIDE}, status=403)
            entries = entries.filter(section=section)
            title, subtitle = section.name, f'{section.program.code} | Year {section.year} | {section.program.department.name}'
        else:
            matching = [entry for entry in entries.exclude(room__isnull=True).exclude(delivery_mode=ScheduleEntry.DeliveryMode.ONLINE)
                        if room_key(entry.room.code) == room_key(target)]
            if not matching:
                return Response({'detail': OUTSIDE}, status=403)
            entries = matching
            codes = sorted({entry.room.code for entry in matching}, key=len)
            title, subtitle = ' / '.join(codes), 'Classes from the departments you can see'
        rows = list(entries)
        return Response({'kind': kind, 'id': target, 'title': title, 'subtitle': subtitle,
                         'version': _version_block(version), 'days': _week(rows)})


class BrowseWorkload(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections, problem = _scope(request)
        if problem:
            return problem
        version = live_version()
        people = list(_faculty_people(request.user, sections))
        totals = {p.pk: {'theory': 0, 'practical': 0, 'periods': 0, 'sections': set()} for p in people}
        if version:
            entries = list(ScheduleEntry.objects.filter(version=version, weekday__in=WORKING_DAYS, faculty_assignments__faculty__in=people)
                           .exclude(entry_type=ScheduleEntry.EntryType.LIBRARY)
                           .select_related('start_slot', 'section', 'course_offering').prefetch_related('faculty_assignments').distinct())
            slots_by_template = _slot_windows(entries)
            counted = set()  # a combined class (same subject, several sections, one slot) counts once per person
            for entry in entries:
                _, _, block = _window(entry, slots_by_template)
                minutes = sum((s.end_time.hour * 60 + s.end_time.minute) - (s.start_time.hour * 60 + s.start_time.minute)
                              for s in block if not s.is_break)
                for link in entry.faculty_assignments.all():
                    row = totals.get(link.faculty_id)
                    if row is None:
                        continue
                    row['sections'].add(entry.section.name)
                    marker = (link.faculty_id, combined_classes.key(entry))
                    if marker in counted:
                        continue
                    counted.add(marker)
                    row['practical' if entry.entry_type == ScheduleEntry.EntryType.PRACTICAL else 'theory'] += minutes
                    row['periods'] += entry.block_length
        rows = [{'id': str(p.pk), 'name': faculty_name(p), 'employee_code': p.employee_code or '', 'department': p.department.name,
                 'theory_hours': format_hours(totals[p.pk]['theory']), 'practical_hours': format_hours(totals[p.pk]['practical']),
                 'total_hours': format_hours(totals[p.pk]['theory'] + totals[p.pk]['practical']),
                 'periods': totals[p.pk]['periods'], 'sections': sorted(totals[p.pk]['sections'])} for p in people]
        rows.sort(key=lambda row: (-row['total_hours'], row['name']))
        return Response({'version': _version_block(version) if version else None, 'faculty': rows})
