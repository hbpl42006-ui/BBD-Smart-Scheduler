"""All published section timetables as one A4-landscape PDF, one page per section."""
import zlib
from collections import defaultdict

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from academics.models import CourseOffering, Section, Semester
from accounts.models import Role
from common.models import TimeSlot
from scheduling.models import ScheduleEntry, TimetableSourceReservation, TimetableVersion
from common.timefmt import fmt_time, short_range
from scheduling.signoff import section_signoff
from scheduling.section_timetables import _coordinator, _managed_sections, _valid_manager_scope

PAGE_W, PAGE_H = 842, 595
YELLOW = (1.0, 0.8, 0.0)
WHITE = (1, 1, 1)
GREY = (0.94, 0.94, 0.94)
DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri']
YEAR_NAMES = {1: 'First', 2: 'Second', 3: 'Third', 4: 'Fourth'}
ROMAN = {1: 'I', 2: 'II', 3: 'III', 4: 'IV', 5: 'V', 6: 'VI', 7: 'VII', 8: 'VIII'}

# Adobe AFM advance widths for characters 32..126.
_REGULAR = [250, 333, 408, 500, 500, 833, 778, 180, 333, 333, 500, 564, 250, 333, 250, 278] + [500] * 10 + [
    278, 278, 564, 564, 564, 444, 921, 722, 667, 667, 722, 611, 556, 722, 722, 333, 389, 722, 611, 889, 722, 722,
    556, 722, 667, 556, 611, 722, 722, 944, 722, 722, 611, 333, 278, 333, 469, 500, 333, 444, 500, 444, 500, 444,
    333, 500, 500, 278, 278, 500, 278, 778, 500, 500, 500, 500, 333, 389, 278, 500, 500, 722, 500, 500, 444, 480,
    200, 480, 541]
_BOLD = [250, 333, 555, 500, 500, 1000, 833, 278, 333, 333, 500, 570, 250, 333, 250, 278] + [500] * 10 + [
    333, 333, 570, 570, 570, 500, 930, 722, 667, 722, 722, 667, 611, 778, 778, 389, 500, 778, 667, 944, 722, 778,
    611, 778, 722, 556, 667, 722, 722, 1000, 722, 722, 667, 333, 278, 333, 581, 500, 333, 500, 556, 444, 556, 444,
    333, 500, 556, 278, 333, 556, 278, 833, 556, 500, 556, 556, 444, 389, 333, 556, 500, 722, 500, 500, 444, 394,
    220, 394, 520]


GRID_SIZE = 11     # timetable grid cells, like the sheet
TABLE_SIZE = 10    # course table under the grid


def _width(value, size, bold):
    table = _BOLD if bold else _REGULAR
    return sum(table[ord(c) - 32] if 32 <= ord(c) <= 126 else 500 for c in value) * size / 1000


class _Canvas:
    def __init__(self):
        self.commands = ['0 0 0 RG 0.6 w']

    def rect(self, x, y, w, h, fill=WHITE):
        r, g, b = fill
        self.commands.append(f'{r} {g} {b} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re B')

    def text(self, x, y, value, size=8, bold=False, rotate=False):
        value = str(value).encode('cp1252', 'replace').decode('cp1252')
        value = value.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
        matrix = f'0 1 -1 0 {x:.2f} {y:.2f}' if rotate else f'1 0 0 1 {x:.2f} {y:.2f}'
        self.commands.append(f"0 0 0 rg BT /{'F2' if bold else 'F1'} {size:.2f} Tf {matrix} Tm ({value}) Tj ET")

    def cell_text(self, x, y, w, h, labels, size=None):
        """Grid cell text at GRID_SIZE. A label too wide for the cell breaks at a '/' onto a second
        line instead of shrinking. Only a cell that cannot fit even then is shrunk."""
        size = size or GRID_SIZE
        lines = []
        for label in labels:
            if _width(label, size, False) <= w - 4 or '/' not in label:
                lines.append(label)
                continue
            parts = label.split('/')
            options = [('/'.join(parts[:i]) + '/', '/'.join(parts[i:])) for i in range(1, len(parts))]
            lines.extend(min(options, key=lambda pair: max(_width(pair[0], size, False), _width(pair[1], size, False))))
        pitch = size * 1.1
        if len(lines) * pitch > h - 2:
            size = (h - 2) / (len(lines) * 1.1)
            pitch = size * 1.1
        top = y + h / 2 + (len(lines) - 1) * pitch / 2 - size * 0.35
        for number, line in enumerate(lines):
            self.fitted(x, top - number * pitch, w, line, size)

    def fitted(self, x, y, w, value, size=8, bold=False, center=True):
        """Draw inside width w, shrinking the font instead of cutting text off."""
        value = str(value or '')
        needed = _width(value, size, bold)
        if needed > w - 4:
            size *= (w - 4) / needed
        offset = (w - _width(value, size, bold)) / 2 if center else 3
        self.text(x + offset, y, value, size, bold)


SIGNOFF_MIN_NAME_Y = 83   # the block's last line stays at least 25 mm above the page edge (title at 71 pt)
SIGNOFF_GAP = 40          # about 14 mm between the table and the signatures
SIGNOFF_RESERVE = SIGNOFF_MIN_NAME_Y + 24  # space tables must leave free above the lowest possible block


def draw_signoff(canvas, left, right, heads, dean, table_end=None, gap=SIGNOFF_GAP, min_name_y=SIGNOFF_MIN_NAME_Y):
    """Head(s) of the program on the left, the Dean on the right, just under the table (not pinned to the page
    bottom). The name and designation always stay together. Nothing in the middle."""
    name_y = min_name_y if table_end is None else max(min_name_y, table_end - gap)
    for number, person in enumerate(heads):
        x = left + number * 250
        canvas.fitted(x, name_y, 240, person['name'], 10, True, center=False)
        canvas.fitted(x, name_y - 12, 240, person['title'], 10, True, center=False)
    canvas.fitted(right - 240, name_y, 240, dean['name'], 10, True)
    canvas.fitted(right - 240, name_y - 12, 240, dean['title'], 10, True)


def _subject(offering):
    return offering.timetable_label or offering.course.short_code or offering.course.code


def _cell_label(entry):
    faculty = [a.faculty for a in entry.faculty_assignments.all()]
    external = entry.external_trainer
    initials = '+'.join([f.initials for f in faculty if f.initials] + ([external.split()[0]] if external else []))
    prefix = 'P' if entry.entry_type in ('PRACTICAL', 'LAB') else 'L'
    room = entry.room.code if entry.room and entry.delivery_mode != 'ONLINE' else ''
    label = f'{prefix}/{_subject(entry.course_offering)}/{initials}'
    return f'{label}/{room}' if room else label


def _taught_by(entries, offering_id):
    """(Faculty records, external trainer names) on the class rows of one offering, in first-seen order."""
    people, external = {}, []
    for entry in entries:
        if entry.course_offering_id != offering_id:
            continue
        for link in entry.faculty_assignments.all():
            people.setdefault(link.faculty_id, link.faculty)
        if entry.external_trainer and entry.external_trainer not in external:
            external.append(entry.external_trainer)
    return list(people.values()), external


def _semester_number(section):
    offset = 1 if section.semester.type == 'ODD' else 0
    return section.year * 2 - offset


def _draw_page(section, slots, entries, reservations, offerings, trainings=(), footer=''):
    canvas = _Canvas()
    program = section.program
    degree = 'M.Tech' if program.code.upper().startswith('MTECH') else 'B.Tech'
    branch = program.code.split('-', 1)[-1]

    headings = [
        program.department.institution.name,
        'School of Engineering',
        f'Department of {program.department.name}',
        f'{degree} {YEAR_NAMES.get(section.year, section.year)} Year, {section.semester.name} '
        f'Academic Session: {section.semester.session.name}',
    ]
    for index, (line, size) in enumerate(zip(headings, (15, 12, 11, 11))):
        canvas.fitted(0, 572 - index * 15, PAGE_W, line, size, True)

    left, right, top = 18, 824, 515
    side_w, day_w, head_h, row_h, lunch_w = 34, 46, 22, 31, 26
    grid_left = left + side_w
    teaching = sum(1 for slot in slots if not slot.is_break) or 1
    breaks = sum(1 for slot in slots if slot.is_break)
    slot_w = (right - grid_left - day_w - lunch_w * breaks) / teaching
    xs, widths = [], []
    x = grid_left + day_w
    for slot in slots:
        width = lunch_w if slot.is_break else slot_w
        xs.append(x)
        widths.append(width)
        x += width
    grid_bottom = top - head_h - row_h * len(DAYS)

    canvas.rect(left, grid_bottom, side_w, top - grid_bottom)
    for offset, line in ((14, f'{degree} {branch} – {ROMAN.get(_semester_number(section), "")} Sem'),
                         (27, f'Section: {section.name}')):
        length = _width(line, 10, True)
        canvas.text(left + offset, grid_bottom + (top - grid_bottom - length) / 2, line, 10, True, rotate=True)

    canvas.rect(grid_left, top - head_h, day_w, head_h, YELLOW)
    canvas.fitted(grid_left, top - 10, day_w, 'Time /', 7.5, True)
    canvas.fitted(grid_left, top - 19, day_w, 'Day', 7.5, True)
    for slot, x, width in zip(slots, xs, widths):
        canvas.rect(x, top - head_h, width, head_h, YELLOW)
        canvas.fitted(x, top - 14, width, short_range(slot.start_time, slot.end_time), 8.5, True)

    index_by_slot = {slot.pk: index for index, slot in enumerate(slots)}
    cells = defaultdict(list)
    for entry in entries:
        if entry.start_slot_id in index_by_slot:
            cells[(entry.weekday, index_by_slot[entry.start_slot_id])].append(
                (_cell_label(entry), entry.block_length))
    for reservation in reservations:
        if reservation.time_slot_id in index_by_slot:
            cells[(reservation.weekday, index_by_slot[reservation.time_slot_id])].append(('LIB', 1))

    # Training replaces whatever is in its periods: {(weekday, slot index)} is left for the merged boxes.
    taken = {(day, index) for days, first, length, _ in trainings for day in days
             for index in range(first, first + length)}
    for key in list(cells):
        cells[key] = [(label, block) for label, block in cells[key]
                      if not any((key[0], key[1] + step) in taken for step in range(block))]

    for day, day_label in enumerate(DAYS):
        y = top - head_h - (day + 1) * row_h
        canvas.rect(grid_left, y, day_w, row_h)
        canvas.fitted(grid_left, y + row_h / 2 - 3, day_w, day_label, 9, True)
        covered_until = 0
        for index, slot in enumerate(slots):
            x, width = xs[index], widths[index]
            if slot.is_break:
                canvas.rect(x, y, width, row_h)
                canvas.fitted(x, y + row_h / 2 - 4, width, 'LUNCH'[day], 11, True)
                continue
            if index < covered_until or (day, index) in taken:
                continue
            items = cells.get((day, index), [])
            span = min(max((block for _, block in items), default=1), len(slots) - index)
            covered_until = index + span
            width = sum(widths[index:index + span])
            canvas.rect(x, y, width, row_h)
            canvas.cell_text(x, y, width, row_h, [label for label, _ in items])

    for days, first, length, lines in trainings:
        runs = []
        for day in sorted(days):
            if runs and runs[-1][-1] == day - 1:
                runs[-1].append(day)
            else:
                runs.append([day])
        x, width = xs[first], sum(widths[first:first + length])
        for run in runs:
            height = row_h * len(run)
            y = top - head_h - (run[-1] + 1) * row_h
            canvas.rect(x, y, width, height, GREY)
            shown = lines if height >= 14 * len(lines) else [' '.join(lines[:-1])]
            for number, text in enumerate(shown):
                baseline = y + height / 2 - 4 + (len(shown) - 1) * 7 - number * 14
                canvas.fitted(x, baseline, width, text, 11, number < len(shown) - 1 or len(shown) == 1)

    table_w = right - left
    coordinator = _coordinator(section)
    y = grid_bottom - 17
    canvas.rect(left, y, table_w, 17, YELLOW)
    canvas.text(left + 6, y + 5, f"Class Coordinator: {coordinator['name']}", 9, True)
    canvas.text(right - 190, y + 5, f"Mobile No.: {coordinator['mobile']}", 9, True)

    columns = [44, 82, 290, 160, table_w - 576]
    positions = [left + sum(columns[:i]) for i in range(len(columns))]
    signoff_top = SIGNOFF_RESERVE
    rows = len(offerings) + 1
    course_h = min(14, (y - 13 - signoff_top) / (rows or 1))
    y -= 13
    for x, width, title in zip(positions, columns, ['Credit', 'Codes', 'Course Name', 'Meta Data', 'Faculty Name']):
        canvas.rect(x, y, width, 13, YELLOW)
        canvas.fitted(x, y + 3.5, width, title, TABLE_SIZE, True)

    table_rows = []
    for offering in offerings:
        course = offering.course
        faculty, external = _taught_by(entries, offering.pk)  # from this version's class rows, never from the Course Offering
        prefix = 'P' if offering.default_class_type == 'PRACTICAL' else 'L'
        initials = '+'.join([f.initials for f in faculty if f.initials] + [name.split()[0] for name in external])
        credit = '' if course.credit is None else f'{float(course.credit):g}'
        table_rows.append([credit, course.code, course.name,
                           f'{prefix}/{_subject(offering)}/{initials}',
                           ', '.join([f.name for f in faculty] + external)])
    table_rows.append(['', '', 'Library', 'LIB', ''])
    size = min(TABLE_SIZE, course_h * 0.72)
    for row in table_rows:
        y -= course_h
        for column, (x, width, value) in enumerate(zip(positions, columns, row)):
            canvas.rect(x, y, width, course_h)
            canvas.fitted(x, y + course_h / 2 - size * 0.35, width, value, size, center=column < 2)

    signoff = section_signoff(section)
    draw_signoff(canvas, left, right, [signoff['head']], signoff['dean'], table_end=y)
    if footer:
        canvas.fitted(0, 5, PAGE_W, footer, 7)
    return canvas.commands


def _build_pdf(pages):
    # Objects: 1 catalog, 2 page tree, 3-4 fonts, then a (page, stream) pair per page.
    kids = ' '.join(f'{5 + 2 * i} 0 R' for i in range(len(pages)))
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        f'<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>'.encode(),
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman /Encoding /WinAnsiEncoding >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Times-Bold /Encoding /WinAnsiEncoding >>',
    ]
    for index, commands in enumerate(pages):
        stream = zlib.compress('\n'.join(commands).encode('cp1252', 'replace'))
        objects.append(
            f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] '
            f'/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * index} 0 R >>'.encode())
        objects.append(f'<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n'.encode()
                       + stream + b'\nendstream')
    pdf = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f'{number} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(pdf)
    pdf.extend(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    for offset in offsets:
        pdf.extend(f'{offset:010d} 00000 n \n'.encode())
    pdf.extend(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode())
    return bytes(pdf)


def version_label(version):
    """"Live v19" for the published version, "Draft v24 (not published)" for a draft."""
    if version.status == TimetableVersion.Status.PUBLISHED:
        return f'Live v{version.version_no}'
    suffix = ' (not published)' if version.status == TimetableVersion.Status.DRAFT else ''
    return f'{version.get_status_display()} v{version.version_no}{suffix}'


def resolve_version(source='live', version_id=None):
    """The version a PDF is built from: an explicit id, the latest draft (source=draft) or the live one (None).

    Raises LookupError with a message for the user when it does not exist."""
    base = TimetableVersion.objects.select_related('timetable__semester__session')
    if version_id:
        try:
            found = base.filter(pk=version_id).first()
        except (ValueError, ValidationError):
            found = None
        if not found:
            raise LookupError('That timetable version does not exist.')
        return found
    if source == 'draft':
        found = base.filter(status=TimetableVersion.Status.DRAFT, timetable__active=True,
                            timetable__semester__type='EVEN').order_by('-created_at', '-version_no').first()
        if not found:
            raise LookupError('There is no draft timetable to download.')
        return found
    if source not in ('', 'live', None):
        raise LookupError('Choose Live (published) or Latest draft.')
    return None


def pdf_response(content, kind, labels, versions):
    """A PDF download named after the version, and never cached."""
    name = '_'.join(label.split(' (')[0].replace(' ', '_') for label in labels) or 'Timetables'
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{kind}_{name}.pdf"'
    response['Cache-Control'] = 'no-store'
    return response


def build_timetable_book(sections, version=None, trainings=None, info=None):
    """Return (pdf_bytes, semester) for the published Even Semester, or None.

    For a training PDF pass its base version and {section_id: [(weekdays, first slot id, periods, lines)]}.
    `info`, if given, is filled with {'labels': [...]} naming the versions the book was built from.
    Faculty names always come from the class rows of that version, never from the Course Offering.
    """
    semester = version.timetable.semester if version else \
        Semester.objects.select_related('session').filter(type='EVEN').order_by('-start_date').first()
    if not semester:
        return None
    versions = {}
    published = [version] if version else TimetableVersion.objects.select_related('timetable').filter(
        status=TimetableVersion.Status.PUBLISHED, timetable__active=True, timetable__semester=semester,
    ).order_by('published_at', 'version_no')
    for item in published:
        versions[item.timetable.department_id] = item
    labels = [version_label(item) for item in versions.values()]
    if info is not None:
        info['labels'] = labels
    footer = f"Source: {', '.join(labels)} | {semester.name} {semester.session.name} | Generated {timezone.localtime():%d %b %Y} {fmt_time(timezone.localtime().time())}"

    sections = list(sections.filter(semester=semester).select_related(
        'program__department__institution', 'semester__session', 'coordinator',
    ).prefetch_related('coordinator__faculty_profile'))
    # B.Tech years 1-4 first, then M.Tech.
    sections.sort(key=lambda s: (s.program.code.upper().startswith('MTECH'), s.year, s.name))

    entries = defaultdict(list)
    for entry in ScheduleEntry.objects.filter(version__in=versions.values()).exclude(
        entry_type='LIBRARY',
    ).select_related('course_offering__course', 'room', 'start_slot').prefetch_related(
        'faculty_assignments__faculty',
    ):
        entries[(entry.version_id, entry.section_id)].append(entry)
    reservations = defaultdict(list)
    for reservation in TimetableSourceReservation.objects.filter(version__in=versions.values()):
        reservations[(reservation.version_id, reservation.section_id)].append(reservation)
    offerings = defaultdict(list)
    for offering in CourseOffering.objects.filter(semester=semester, active=True).select_related(
        'course',
    ).order_by('default_class_type', 'course__code'):
        offerings[offering.section_id].append(offering)
    slots_by_template = defaultdict(list)
    for slot in TimeSlot.objects.order_by('order'):
        slots_by_template[slot.template_id].append(slot)

    pages = []
    for section in sections:
        version = versions.get(section.program.department_id)
        key = (version.pk if version else None, section.pk)
        if not entries[key]:
            continue
        slots = slots_by_template[entries[key][0].start_slot.template_id]
        position = {slot.pk: index for index, slot in enumerate(slots)}
        training = [(days, position[start], length, lines)
                    for days, start, length, lines in (trainings or {}).get(section.pk, []) if start in position]
        pages.append(_draw_page(section, slots, entries[key], reservations[key], offerings[section.pk], training, footer))
    return (_build_pdf(pages), semester) if pages else None


def _allowed_sections(user):
    """Sections this user may export, or None when the role may not export at all."""
    if user.is_superuser or user.role == Role.SUPER_ADMIN:
        return Section.objects.all()
    if user.role == Role.HOD_OR_DEAN_APPROVER:
        return _managed_sections(user) if _valid_manager_scope(user) else None
    if user.role == Role.TIMETABLE_COORDINATOR:
        if user.managed_departments.exists():
            return Section.objects.filter(program__department__in=user.managed_departments.all())
        return Section.objects.all()
    return None


class AllSectionTimetablesPdf(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections = _allowed_sections(request.user)
        if sections is None:
            return Response({'detail': 'You do not have permission to download all section timetables.'}, status=403)
        try:
            version = resolve_version(request.query_params.get('source'), request.query_params.get('version'))
        except LookupError as error:
            return Response({'detail': str(error)}, status=404)
        info = {}
        built = build_timetable_book(sections, version, info=info)
        if not built:
            return Response({'detail': 'No published Even Semester timetable is available.'}, status=404)
        return pdf_response(built[0], 'Timetables', info['labels'], version)
