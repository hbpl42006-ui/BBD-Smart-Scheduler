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
from scheduling.services import combined_classes
from scheduling.models import ScheduleEntry, TimetableVersion

from common.timefmt import fmt_range, fmt_time, generated_stamp, short_range
from scheduling.signoff import all_heads, dean, heads_for_sections
from scheduling.timetable_book import (DAYS, GREY, PAGE_W, YELLOW, _Canvas, _allowed_sections, _build_pdf, _subject,
                                       draw_signoff, pdf_response, resolve_version, version_label)

TITLES = {'dr', 'mr', 'ms', 'mrs', 'prof', 'miss'}
LEFT, RIGHT, TOP = 18, 824, 470
DAY_W, HEAD_H, ROW_H, LUNCH_W = 46, 22, 38, 26


DAYS_FULL = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'][:len(DAYS)]


def sort_key(faculty):
    """Alphabetical by name, ignoring Dr./Mr./Ms. so the list reads A to Z."""
    words = [w for w in (faculty.name or '').replace('.', ' ').split() if w.lower() not in TITLES]
    return (' '.join(words).casefold(), (faculty.name or '').casefold())


def _hours(minutes):
    value = round(minutes / 60, 2)
    return f'{value:g}'


def _practical(entry):
    return entry.entry_type in ('PRACTICAL', 'LAB')


def _room(entry):
    return 'ONLINE' if entry.delivery_mode == 'ONLINE' else (entry.room.code if entry.room else 'Room pending')


def _label(entry):
    prefix = 'P' if _practical(entry) else 'L'
    return [f'{prefix}/{_subject(entry.course_offering)}', f'{entry.section.name} | {_room(entry)}']


def _sections(group):
    return ', '.join(sorted({entry.section.name for entry in group}))


def _rooms(group):
    return ', '.join(sorted({_room(entry) for entry in group}))


def totals(entries, slots):
    """(theory minutes, practical minutes, set of weekdays with a class) for one faculty's classes.

    A combined class (same subject to several sections in one slot) counts once."""
    index_by_slot = {slot.pk: index for index, slot in enumerate(slots)}
    theory = practical = 0
    busy = set()
    for entry in (group[0] for group in combined_classes.group(entries)):
        index = index_by_slot.get(entry.start_slot_id)
        if index is None:
            continue
        busy.add(entry.weekday)
        minutes = sum(slot_duration_minutes(s) for s in slots[index:index + entry.block_length] if not s.is_break)
        if _practical(entry):
            practical += minutes
        else:
            theory += minutes
    return theory, practical, busy


def hex_color(rgb):
    return '#%02x%02x%02x' % tuple(round(part * 255) for part in rgb)


def build_page_model(faculty, department, semester, slots, entries, footer='', version=None):
    """Everything on one faculty timetable page, as plain data.

    The PDF is drawn from this and the web page renders this same dictionary, so the classes, hours,
    free day and signatures on screen, in the PDF and in the email attachment cannot disagree."""
    index_by_slot = {slot.pk: index for index, slot in enumerate(slots)}
    theory, practical, busy_days = totals(entries, slots)
    groups = combined_classes.group(entries)  # a combined class is one item, with all its sections
    cells = defaultdict(list)
    for group in groups:
        entry = group[0]
        index = index_by_slot.get(entry.start_slot_id)
        if index is not None:
            cells[(entry.weekday, index)].append((group, entry.block_length))

    rows = []
    for day, day_label in enumerate(DAYS):
        free = day not in busy_days
        row_cells, covered_until = [], 0
        for index, slot in enumerate(slots):
            if slot.is_break:
                row_cells.append({'slot_index': index, 'span': 1, 'kind': 'break', 'letter': 'LUNCH'[day], 'items': []})
                continue
            if index < covered_until:
                continue
            items = cells.get((day, index), [])
            span = min(max((block for _, block in items), default=1), len(slots) - index)
            covered_until = index + span
            row_cells.append({'slot_index': index, 'span': span, 'kind': 'class' if items else 'empty', 'items': [
                {'marker': _label(group[0])[0], 'detail': f'{_sections(group)} | {_rooms(group)}', 'section': _sections(group),
                 'room': _rooms(group), 'code': group[0].course_offering.course.code, 'subject': group[0].course_offering.course.name,
                 'type': 'Practical' if _practical(group[0]) else 'Theory', 'periods': group[0].block_length,
                 'combined': len(group) > 1}
                for group, _ in items]})
        rows.append({'day': day_label, 'day_full': DAYS_FULL[day], 'free': free, 'cells': row_cells})

    subjects = {}
    for group in groups:
        entry = group[0]
        course = entry.course_offering.course
        item = subjects.setdefault((course.code, _practical(entry)), {
            'code': course.code, 'name': course.name, 'kind': 'Practical' if _practical(entry) else 'Theory', 'sections': set(), 'minutes': 0})
        item['sections'].update(member.section.name for member in group)
        start = index_by_slot.get(entry.start_slot_id)
        if start is not None:
            item['minutes'] += sum(slot_duration_minutes(s) for s in slots[start:start + entry.block_length] if not s.is_break)
    table = [{'code': i['code'], 'name': i['name'], 'kind': i['kind'], 'hours': _hours(i['minutes']), 'sections': ', '.join(sorted(i['sections']))}
             for i in sorted(subjects.values(), key=lambda r: (r['kind'], r['code']))]

    heads = heads_for_sections({e.section.pk: e.section for e in entries}.values()) if entries else all_heads()
    return {
        'headings': [department.institution.name, 'School of Engineering', f'Department of {department.name}',
                     f'Faculty Timetable, {semester.name} Academic Session: {semester.session.name}'],
        'faculty': {'id': str(faculty.pk), 'name': faculty.name or '-', 'employee_code': faculty.employee_code or '-', 'department': department.name},
        'slots': [{'id': str(slot.pk), 'is_break': slot.is_break, 'short': short_range(slot.start_time, slot.end_time),
                   'full': fmt_range(slot.start_time, slot.end_time),
                   'start': slot.start_time.strftime('%H:%M'), 'end': slot.end_time.strftime('%H:%M')} for slot in slots],  # 24h, for apps that count down
        'rows': rows,
        'totals': {'total': _hours(theory + practical), 'theory': _hours(theory), 'practical': _hours(practical),
                   'free_days': [label for day, label in enumerate(DAYS) if day not in busy_days]},
        'subjects': table, 'has_classes': bool(entries),
        'signoff': {'heads': heads, 'dean': dean()},
        'footer': footer, 'version': version,
        'colors': {'yellow': hex_color(YELLOW), 'grey': hex_color(GREY)},  # the same two colors the PDF is drawn with
    }


FAC_SIGNOFF_GAP = 54        # about 19 mm under the subjects table
FAC_SIGNOFF_MIN_NAME_Y = 97  # the block's last line is at least 30 mm above the page edge
FAC_MIN_ROW_H = 10           # below this the table would be unreadable, so the signatures go to the next page


def _draw_page(model, extra=None):
    """One faculty page. `extra` (a list) receives a continuation page when the signatures do not fit under the table."""
    canvas = _Canvas()
    for index, (line, size) in enumerate(zip(model['headings'], (15, 12, 11, 11))):
        canvas.fitted(0, 572 - index * 15, PAGE_W, line, size, True)

    who = model['faculty']
    table_w = RIGHT - LEFT
    canvas.rect(LEFT, 490, table_w, 18, YELLOW)
    canvas.text(LEFT + 6, 495, f'Faculty: {who["name"]}', 10, True)
    canvas.text(LEFT + 330, 495, f'Employee Code: {who["employee_code"]}', 10, True)
    canvas.text(LEFT + 560, 495, f'Department: {who["department"]}'[:46], 9, True)

    slots = model['slots']
    grid_left = LEFT
    teaching = sum(1 for slot in slots if not slot['is_break']) or 1
    breaks = sum(1 for slot in slots if slot['is_break'])
    slot_w = (RIGHT - grid_left - DAY_W - LUNCH_W * breaks) / teaching
    xs, widths, x = [], [], grid_left + DAY_W
    for slot in slots:
        width = LUNCH_W if slot['is_break'] else slot_w
        xs.append(x)
        widths.append(width)
        x += width
    grid_bottom = TOP - HEAD_H - ROW_H * len(DAYS)

    canvas.rect(grid_left, TOP - HEAD_H, DAY_W, HEAD_H, YELLOW)
    canvas.fitted(grid_left, TOP - 10, DAY_W, 'Time /', 7.5, True)
    canvas.fitted(grid_left, TOP - 19, DAY_W, 'Day', 7.5, True)
    for slot, sx, width in zip(slots, xs, widths):
        canvas.rect(sx, TOP - HEAD_H, width, HEAD_H, YELLOW)
        canvas.fitted(sx, TOP - 14, width, slot['short'], 8.5, True)

    for day, row in enumerate(model['rows']):
        y = TOP - HEAD_H - (day + 1) * ROW_H
        free = row['free']
        canvas.rect(grid_left, y, DAY_W, ROW_H, GREY if free else (1, 1, 1))
        canvas.fitted(grid_left, y + ROW_H / 2 - 3, DAY_W, row['day'], 9, True)
        for cell in row['cells']:
            index = cell['slot_index']
            sx = xs[index]
            if cell['kind'] == 'break':
                canvas.rect(sx, y, widths[index], ROW_H)
                canvas.fitted(sx, y + ROW_H / 2 - 4, widths[index], cell['letter'], 11, True)
                continue
            width = sum(widths[index:index + cell['span']])
            canvas.rect(sx, y, width, ROW_H, GREY if free else (1, 1, 1))
            items = cell['items']
            for item, entry in enumerate(items):
                base = y + ROW_H / 2 + 2 + (len(items) - 1) * 9 - item * 18
                canvas.fitted(sx, base, width, entry['marker'], 8.5, True)
                canvas.fitted(sx, base - 10, width, entry['detail'], 7.5)
        if free:
            canvas.fitted(grid_left + DAY_W, y + ROW_H / 2 - 4, 120, 'FREE DAY', 10, True)

    totals_ = model['totals']
    bar = grid_bottom - 20
    canvas.rect(LEFT, bar, table_w, 18, YELLOW)
    canvas.text(LEFT + 6, bar + 5, f'Total weekly hours: {totals_["total"]}   '
                f'(Theory {totals_["theory"]}, Practical {totals_["practical"]})', 10, True)
    canvas.text(RIGHT - 230, bar + 5, f'Free day: {", ".join(totals_["free_days"]) if totals_["free_days"] else "None"}', 10, True)

    table = model['subjects']
    columns = [70, 300, 60, 60, table_w - 490]
    positions = [LEFT + sum(columns[:i]) for i in range(len(columns))]
    y = bar - 4
    row_h = min(13, (y - FAC_SIGNOFF_MIN_NAME_Y - 24) / (len(table) + 1))  # leave room for the signatures
    next_page = row_h < FAC_MIN_ROW_H and extra is not None
    if next_page:  # long table: it gets the whole page, the signatures move together to the next one
        row_h = min(13, max(FAC_MIN_ROW_H, (y - 30) / (len(table) + 1)))
    for x0, width, title in zip(positions, columns, ['Code', 'Course Name', 'Type', 'Hours', 'Sections']):
        canvas.rect(x0, y - row_h, width, row_h, YELLOW)
        canvas.fitted(x0, y - row_h + 3, width, title, 8, True)
    y -= row_h
    size = min(8, row_h * 0.62)
    for item in table:
        y -= row_h
        values = [item['code'], item['name'], item['kind'], item['hours'], item['sections']]
        for number, (x0, width, value) in enumerate(zip(positions, columns, values)):
            canvas.rect(x0, y, width, row_h)
            canvas.fitted(x0, y + row_h / 2 - size * 0.35, width, value, size, center=number in (0, 2, 3))
    if not table:
        canvas.text(LEFT + 6, y - 14, 'No classes allotted', 11, True)
    if model['footer']:
        canvas.fitted(0, 5, PAGE_W, model['footer'], 7)
    if next_page:
        follow = _Canvas()
        follow.fitted(0, 572, PAGE_W, f'Faculty Timetable: {who["name"]} (continued)', 12, True)
        draw_signoff(follow, LEFT, RIGHT, model['signoff']['heads'], model['signoff']['dean'], table_end=520,
                     gap=FAC_SIGNOFF_GAP, min_name_y=FAC_SIGNOFF_MIN_NAME_Y)
        if model['footer']:
            follow.fitted(0, 5, PAGE_W, model['footer'], 7)
        extra.append(follow.commands)
    else:
        draw_signoff(canvas, LEFT, RIGHT, model['signoff']['heads'], model['signoff']['dean'], table_end=y,
                     gap=FAC_SIGNOFF_GAP, min_name_y=FAC_SIGNOFF_MIN_NAME_Y)
    return canvas.commands


def build_faculty_book(allowed_sections, include_empty=False, version=None, info=None, only=None):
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
    footer = f"Source: {', '.join(labels)} | {semester.name} {semester.session.name} | Generated {generated_stamp()}"
    departments = set(allowed_sections.values_list('program__department_id', flat=True))

    by_faculty = defaultdict(list)
    entry_query = ScheduleEntry.objects.filter(version__in=versions).exclude(entry_type='LIBRARY')
    if only is not None:  # a mail to one person does not need everyone's classes
        entry_query = entry_query.filter(faculty_assignments__faculty_id__in=list(only)).distinct()
    for entry in entry_query.select_related(
            'course_offering__course', 'room', 'start_slot', 'section__program').prefetch_related('faculty_assignments'):
        for link in entry.faculty_assignments.all():  # a class with no faculty is simply on no page
            by_faculty[link.faculty_id].append(entry)

    wanted = Faculty.objects.filter(active=True, department_id__in=departments)
    if only is not None:
        # One named person (own page, own PDF, own mail): callers already chose them, so an inactive record still gets a page.
        wanted = Faculty.objects.filter(department_id__in=departments, pk__in=list(only))
    people = [f for f in wanted.select_related('department__institution') if by_faculty.get(f.pk) or include_empty]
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
        model = build_page_model(person, person.department, semester, slots_by_template[template], entries, footer, version_label(versions[0]))
        if info is not None:
            info.setdefault('summary', {})[person.pk] = totals(entries, slots_by_template[template])
            info.setdefault('models', {})[person.pk] = model
        extra = []
        pages.append(_draw_page(model, extra))
        pages.extend(extra)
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
