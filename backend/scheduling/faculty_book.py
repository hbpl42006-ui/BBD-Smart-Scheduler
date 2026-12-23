"""Every faculty member's weekly timetable as one A4-landscape PDF, one page per faculty.

It draws with the same canvas, fonts, header and grid as the section timetable book, from the
published (live) Even Semester timetable. Read-only: nothing is saved."""
from collections import defaultdict

from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import Semester
from common.models import TimeSlot
from faculty.models import Faculty
from faculty.workload import slot_duration_minutes
from scheduling.models import ScheduleEntry, TimetableVersion
from django.utils import timezone

from scheduling.signoff import all_heads, dean, heads_for_sections
from scheduling.timetable_book import (DAYS, GREY, PAGE_W, YELLOW, _Canvas, _allowed_sections, _build_pdf, _subject,
                                       draw_signoff, pdf_response, resolve_version, version_label)

TITLES = {'dr', 'mr', 'ms', 'mrs', 'prof', 'miss'}
LEFT, RIGHT, TOP = 18, 824, 470
DAY_W, HEAD_H, ROW_H, LUNCH_W = 46, 22, 38, 26


def sort_key(faculty):
    """Alphabetical by name, ignoring Dr./Mr./Ms. so the list reads A to Z."""
    words = [w for w in (faculty.name or '').replace('.', ' ').split() if w.lower() not in TITLES]
    return (' '.join(words).casefold(), (faculty.name or '').casefold())


def _hours(minutes):
    value = round(minutes / 60, 2)
    return f'{value:g}'


def _practical(entry):
    return entry.entry_type in ('PRACTICAL', 'LAB')


def _label(entry):
    prefix = 'P' if _practical(entry) else 'L'
    room = ('ONLINE' if entry.delivery_mode == 'ONLINE' else (entry.room.code if entry.room else 'Room pending'))
    return [f'{prefix}/{_subject(entry.course_offering)}', f'{entry.section.name} | {room}']


def _draw_page(faculty, department, semester, slots, entries, footer=''):
    canvas = _Canvas()
    institution = department.institution.name
    headings = [institution, 'School of Engineering', f'Department of {department.name}',
                f'Faculty Timetable, {semester.name} Academic Session: {semester.session.name}']
    for index, (line, size) in enumerate(zip(headings, (15, 12, 11, 11))):
        canvas.fitted(0, 572 - index * 15, PAGE_W, line, size, True)

    table_w = RIGHT - LEFT
    canvas.rect(LEFT, 490, table_w, 18, YELLOW)
    canvas.text(LEFT + 6, 495, f'Faculty: {faculty.name or "-"}', 10, True)
    canvas.text(LEFT + 330, 495, f'Employee Code: {faculty.employee_code or "-"}', 10, True)
    canvas.text(LEFT + 560, 495, f'Department: {department.name}'[:46], 9, True)

    grid_left = LEFT
    teaching = sum(1 for slot in slots if not slot.is_break) or 1
    breaks = sum(1 for slot in slots if slot.is_break)
    slot_w = (RIGHT - grid_left - DAY_W - LUNCH_W * breaks) / teaching
    xs, widths, x = [], [], grid_left + DAY_W
    for slot in slots:
        width = LUNCH_W if slot.is_break else slot_w
        xs.append(x)
        widths.append(width)
        x += width
    grid_bottom = TOP - HEAD_H - ROW_H * len(DAYS)

    canvas.rect(grid_left, TOP - HEAD_H, DAY_W, HEAD_H, YELLOW)
    canvas.fitted(grid_left, TOP - 10, DAY_W, 'Time /', 7.5, True)
    canvas.fitted(grid_left, TOP - 19, DAY_W, 'Day', 7.5, True)
    for slot, sx, width in zip(slots, xs, widths):
        canvas.rect(sx, TOP - HEAD_H, width, HEAD_H, YELLOW)
        hours = [(slot.start_time.hour - 1) % 12 + 1, (slot.end_time.hour - 1) % 12 + 1]
        label = f'{hours[0]:02d} to {hours[1]:02d}' if hours[0] == 9 else f'{hours[0]} to {hours[1]}'
        canvas.fitted(sx, TOP - 14, width, label, 8.5, True)

    index_by_slot = {slot.pk: index for index, slot in enumerate(slots)}
    cells = defaultdict(list)
    busy_days = set()
    theory = practical = 0
    for entry in entries:
        index = index_by_slot.get(entry.start_slot_id)
        if index is None:
            continue
        cells[(entry.weekday, index)].append((_label(entry), entry.block_length))
        busy_days.add(entry.weekday)
        covered = [s for s in slots[index:index + entry.block_length] if not s.is_break]
        minutes = sum(slot_duration_minutes(s) for s in covered)
        if _practical(entry):
            practical += minutes
        else:
            theory += minutes

    for day, day_label in enumerate(DAYS):
        y = TOP - HEAD_H - (day + 1) * ROW_H
        free = day not in busy_days
        canvas.rect(grid_left, y, DAY_W, ROW_H, GREY if free else (1, 1, 1))
        canvas.fitted(grid_left, y + ROW_H / 2 - 3, DAY_W, day_label, 9, True)
        covered_until = 0
        for index, slot in enumerate(slots):
            sx, width = xs[index], widths[index]
            if slot.is_break:
                canvas.rect(sx, y, width, ROW_H)
                canvas.fitted(sx, y + ROW_H / 2 - 4, width, 'LUNCH'[day], 11, True)
                continue
            if index < covered_until:
                continue
            items = cells.get((day, index), [])
            span = min(max((block for _, block in items), default=1), len(slots) - index)
            covered_until = index + span
            width = sum(widths[index:index + span])
            canvas.rect(sx, y, width, ROW_H, GREY if free else (1, 1, 1))
            for item, ((first, second), _) in enumerate(items):
                base = y + ROW_H / 2 + 2 + (len(items) - 1) * 9 - item * 18
                canvas.fitted(sx, base, width, first, 8.5, True)
                canvas.fitted(sx, base - 10, width, second, 7.5)
        if free:
            canvas.fitted(grid_left + DAY_W, y + ROW_H / 2 - 4, 120, 'FREE DAY', 10, True)

    free_days = [label for day, label in enumerate(DAYS) if day not in busy_days]
    bar = grid_bottom - 20
    canvas.rect(LEFT, bar, table_w, 18, YELLOW)
    canvas.text(LEFT + 6, bar + 5, f'Total weekly hours: {_hours(theory + practical)}   '
                f'(Theory {_hours(theory)}, Practical {_hours(practical)})', 10, True)
    canvas.text(RIGHT - 230, bar + 5, f'Free day: {", ".join(free_days) if free_days else "None"}', 10, True)

    # Subjects taught, one row per course and class type, with the sections.
    rows = {}
    for entry in entries:
        course = entry.course_offering.course
        key = (course.code, _practical(entry))
        item = rows.setdefault(key, {'code': course.code, 'name': course.name, 'kind': 'Practical' if _practical(entry) else 'Theory',
                                     'sections': set(), 'hours': 0})
        item['sections'].add(entry.section.name)
        item['hours'] += sum(slot_duration_minutes(s) for s in slots[index_by_slot.get(entry.start_slot_id, 0):][:entry.block_length]
                             if not s.is_break) if entry.start_slot_id in index_by_slot else 0
    table = sorted(rows.values(), key=lambda r: (r['kind'], r['code']))
    columns = [70, 300, 60, 60, table_w - 490]
    positions = [LEFT + sum(columns[:i]) for i in range(len(columns))]
    y = bar - 4
    row_h = min(13, (y - 52) / (len(table) + 1))  # the signatures sit below y=52
    for x0, width, title in zip(positions, columns, ['Code', 'Course Name', 'Type', 'Hours', 'Sections']):
        canvas.rect(x0, y - row_h, width, row_h, YELLOW)
        canvas.fitted(x0, y - row_h + 3, width, title, 8, True)
    y -= row_h
    size = min(8, row_h * 0.62)
    for item in table:
        y -= row_h
        values = [item['code'], item['name'], item['kind'], _hours(item['hours']), ', '.join(sorted(item['sections']))]
        for number, (x0, width, value) in enumerate(zip(positions, columns, values)):
            canvas.rect(x0, y, width, row_h)
            canvas.fitted(x0, y + row_h / 2 - size * 0.35, width, value, size, center=number in (0, 2, 3))
    if not table:
        canvas.text(LEFT + 6, y - 14, 'No classes allotted', 11, True)
    # Head of each program this faculty teaches in (both when they teach in CSE and CSE-AI), and the Dean.
    heads = heads_for_sections({e.section.pk: e.section for e in entries}.values()) if entries else all_heads()
    draw_signoff(canvas, LEFT, RIGHT, heads, dean())
    if footer:
        canvas.fitted(0, 5, PAGE_W, footer, 7)
    return canvas.commands


def build_faculty_book(allowed_sections, include_empty=False, version=None, info=None):
    """Return (pdf bytes, semester, pages) for the published Even Semester, or None.

    `version` (a TimetableVersion) builds the book from that version instead, for example a draft to check."""
    if version is not None:
        semester, versions = version.timetable.semester, [version]
    else:
        semester = Semester.objects.select_related('session').filter(type='EVEN').order_by('-start_date').first()
        versions = list(TimetableVersion.objects.select_related('timetable').filter(
            status=TimetableVersion.Status.PUBLISHED, timetable__active=True, timetable__semester=semester)) if semester else []
    if not semester:
        return None
    if not versions:
        return None
    labels = [version_label(item) for item in versions]
    if info is not None:
        info['labels'] = labels
    footer = f"Source: {', '.join(labels)} | {semester.name} {semester.session.name} | Generated {timezone.localtime():%d %b %Y %H:%M}"
    departments = set(allowed_sections.values_list('program__department_id', flat=True))

    by_faculty = defaultdict(list)
    for entry in ScheduleEntry.objects.filter(version__in=versions).exclude(entry_type='LIBRARY').select_related(
            'course_offering__course', 'room', 'start_slot', 'section__program').prefetch_related('faculty_assignments'):
        for link in entry.faculty_assignments.all():  # a class with no faculty is simply on no page
            by_faculty[link.faculty_id].append(entry)

    people = [f for f in Faculty.objects.filter(active=True, department_id__in=departments).select_related(
        'department__institution') if by_faculty.get(f.pk) or include_empty]
    people.sort(key=sort_key)
    if not people:
        return None
    slots_by_template = defaultdict(list)
    for slot in TimeSlot.objects.order_by('order'):
        slots_by_template[slot.template_id].append(slot)
    default_template = next(iter(slots_by_template), None)

    pages = []
    for person in people:
        entries = sorted(by_faculty.get(person.pk, []), key=lambda e: (e.weekday, e.start_slot.order))
        template = entries[0].start_slot.template_id if entries else default_template
        pages.append(_draw_page(person, person.department, semester, slots_by_template[template], entries, footer))
    return _build_pdf(pages), semester, len(pages)


class AllFacultyTimetablesPdf(APIView):
    """Same permissions as the section timetable book. ?include_empty=1 adds faculty with no classes."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections = _allowed_sections(request.user)
        if sections is None:
            return Response({'detail': 'You do not have permission to download all faculty timetables.'}, status=403)
        try:
            version = resolve_version(request.query_params.get('source'), request.query_params.get('version'))
        except LookupError as error:
            return Response({'detail': str(error)}, status=404)
        info = {}
        built = build_faculty_book(sections, request.query_params.get('include_empty') in ('1', 'true', 'yes'), version, info)
        if not built:
            return Response({'detail': 'No published Even Semester timetable with faculty classes is available.'}, status=404)
        return pdf_response(built[0], 'Faculty_Timetables', info['labels'], version)
