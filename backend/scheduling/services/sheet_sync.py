"""Sync the official section-grid workbook from Google Sheets into a DRAFT timetable version.

The cell parsing is the parser of the Even Semester 2026-27 server import, moved into the repo.
It maps (section, L/P, abbreviation) to a course offering and takes faculty from the offering.
"""
import difflib
import io
import json
import re
import sqlite3
import urllib.request
from collections import Counter, defaultdict

import openpyxl
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from academics.models import CourseOffering, Section, SectionWeeklyOffPolicy
from faculty.models import Faculty
from common.models import TimeSlot
from faculty.models import CourseOfferingFaculty
from rooms.models import Room
from scheduling.models import (ScheduleEntry, ScheduleEntryFaculty, TemporarySchedulePlan,
                               TimetableSourceReservation, TimetableVersion)
from scheduling.services import combined_classes, faculty_mail
from scheduling.services.audit import record
from scheduling.training_schedules import room_key
from common.timefmt import academic_now, fmt_time

MAX_BYTES = 20 * 1024 * 1024
SOURCE = 'google-sheet'
DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri']
DAYS = {name: number for number, name in enumerate(DAY_NAMES)}
PERIOD_COLS = [3, 4, 5, 6, 8, 9, 10]
SLOT_ORDERS = [1, 2, 3, 4, 6, 7, 8]

SECTION_MAP = {f'CS-1{x}': f'CS-1{x}' for x in 'ABCDE'}
SECTION_MAP.update({f'CS AI-1{x}': f'CSAI-1{x}' for x in 'ABCDEFG'})
SECTION_MAP.update({'CS AIBC-1A': 'AIBC-1A', 'CS CCML1A': 'CCML-1A', 'GENAI-1A': 'GENAI-1A'})
SECTION_MAP.update({f'CS2{x}': f'CS 2{x}' for x in 'ABCDE'})
SECTION_MAP.update({'CS2F': 'CS 2F (LE)', '(CCML)2A': 'CCML 2A', 'CSE(AIBC)2A': 'AIBC 2A'})
SECTION_MAP.update({f'CSE(AI)2{x}': f'CSAI 2{x}' for x in 'ABDEFG'})
SECTION_MAP['CSE(AI)2C'] = 'CSAI 2C (LE)'
SECTION_MAP.update({f'CS3{x}': f'CS 3{x}' for x in 'ABCDEFGH'})
SECTION_MAP.update({f'CSE(AI)3{x}': f'CSAI 3{x}' for x in 'ABCDEFGH'})
SECTION_MAP.update({'CSE(CCML)3A': 'CCML 3A', 'CSE(IOTBC)3A': 'IOTBC 3A'})
SECTION_MAP.update({f'CS-4{x}': f'CS 4{x}' for x in 'ABCDEFGHIL'})
SECTION_MAP.update({'CS4J': 'CS 4J', 'CS4K': 'CS 4K'})
SECTION_MAP.update({f'CSE(AI)4{x}': f'CSAI 4{x}' for x in 'ABCDEF'})
SECTION_MAP.update({'CSE(CCML)4A': 'CCML 4A', 'CSE(IOTBC)4A': 'IOTBC 4A',
                    'M.Tech-I': 'MTCSAI-1', 'M.Tech-II': 'MTCSAI-2'})


class SheetSyncError(Exception):
    pass


def download_workbook():
    sheet_id = getattr(settings, 'GOOGLE_SHEET_ID', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{20,}', sheet_id):
        raise SheetSyncError('GOOGLE_SHEET_ID is missing or invalid in the server environment.')
    url = f'https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx'
    private = ('The Google Sheet could not be downloaded. It is probably private or was removed. '
               'In Google Sheets choose Share > "Anyone with the link: Viewer" and try again.')
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            content = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise SheetSyncError(f'{private} (Google returned HTTP {error.code}.)') from error
    except OSError as error:
        raise SheetSyncError(f'Google Sheets could not be reached: {error}') from error
    if len(content) > MAX_BYTES:
        raise SheetSyncError('The downloaded sheet is larger than 20 MB.')
    if not content.startswith(b'PK'):  # a private sheet answers with a sign-in web page
        raise SheetSyncError(private)
    return content


def _abbreviations(sheet):
    """{(L or P, abbreviation): course code} from the sheet's Codes table."""
    found = {}
    for row in range(12, min(40, sheet.max_row + 1)):
        if str(sheet.cell(row, 3).value or '').strip() != 'Codes':
            continue
        for line in range(row + 1, min(row + 20, sheet.max_row + 1)):
            code = str(sheet.cell(line, 3).value or '').strip()
            parts = str(sheet.cell(line, 7).value or '').strip().split('/')
            label = (parts[1] if len(parts) > 1 else parts[0]).strip()
            if code and label:
                found[(parts[0].strip() if len(parts) > 1 else '', label)] = code
        break
    return found


def _course_code(table, kind, label):
    if label == 'NSSY':
        return 'NCC4451'
    if (kind, label) in table:
        return table[(kind, label)]
    codes = {code for (_, name), code in table.items() if name == label}
    return codes.pop() if len(codes) == 1 else None


def parse_workbook(workbook, years):
    """Return (entries, weekly_off, sheets_read). `years` is {section name: year}."""
    entries, weekly_off, read = [], {}, set()
    for sheet in workbook.worksheets:
        section = SECTION_MAP.get(sheet.title.strip())
        if section not in years:
            continue
        read.add(section)
        table = _abbreviations(sheet)
        year = years[section]
        day_rows = {str(sheet.cell(row, 2).value).strip(): row for row in range(6, 15)
                    if str(sheet.cell(row, 2).value or '').strip() in DAYS}
        if year in (2, 3) and not section.startswith('MTCSAI'):
            for name, row in day_rows.items():
                if not any(str(sheet.cell(row, column).value or '').strip() for column in PERIOD_COLS):
                    weekly_off[section] = DAYS[name]
        spans = {}
        for merged in sheet.merged_cells.ranges:
            if merged.min_row == merged.max_row:
                for column in range(merged.min_col, merged.max_col + 1):
                    spans[(merged.min_row, column)] = (
                        merged.max_col - merged.min_col + 1 if column == merged.min_col else 0)
        for name, row in day_rows.items():
            skip = set()
            for index, column in enumerate(PERIOD_COLS):
                text = str(sheet.cell(row, column).value or '').strip()
                span = spans.get((row, column), 1)
                if column in skip or not text or span == 0:
                    continue
                block = 1
                if span > 1:
                    covered = [c for c in PERIOD_COLS if column <= c < column + span]
                    block = len(covered)
                    skip.update(covered[1:])
                entry = {'section': section, 'weekday': DAYS[name], 'slot_order': SLOT_ORDERS[index],
                         'block_length': block, 'sheet': sheet.title,
                         'cell': sheet.cell(row, column).coordinate, 'raw': text,
                         'room_code': None, 'course_code': None, 'delivery_mode': 'OFFLINE'}
                if text == 'LIB':
                    entries.append({**entry, 'entry_type': 'LIBRARY', 'block_length': 1})
                    continue
                parts = [part.strip() for part in text.split('/')]
                if len(parts) < 2:
                    entries.append({**entry, 'entry_type': 'OTHER', 'block_length': 1,
                                    'course_code': _course_code(table, '', text)})
                    continue
                kind = parts[0]
                initials = ''
                if kind in ('L', 'P'):
                    entry_type = 'LECTURE' if kind == 'L' else 'PRACTICAL'
                    label = parts[1]
                    initials = parts[2] if len(parts) > 2 else ''  # the faculty initial(s) written in the cell
                    room = parts[3] if len(parts) > 3 else ''
                else:
                    entry_type, label, room = 'OTHER', kind, parts[2] if len(parts) > 2 else ''
                    kind = ''
                if entry_type == 'PRACTICAL' and block == 1:
                    block = 2
                    if index + 1 < len(PERIOD_COLS):
                        skip.add(PERIOD_COLS[index + 1])
                online = not room and year == 4 and not section.startswith('MTCSAI')
                entries.append({**entry, 'entry_type': entry_type, 'block_length': block, 'initials': initials,
                                'course_code': _course_code(table, kind, label), 'room_code': room or None,
                                'delivery_mode': 'ONLINE' if online else 'OFFLINE'})
    return entries, weekly_off, read


def _shares_a_teacher(rows):
    """True when every entry has one faculty member (or the same external trainer) in common."""
    common = None
    for entry in rows:
        people = {link.faculty_id for link in entry.faculty_assignments.all()}
        if entry.external_trainer:
            people.add(f'external:{entry.external_trainer}')
        common = people if common is None else common & people
    return bool(common)


def clash_report(version, cells=None, combined=None):
    """Room, faculty and section clashes of a version; `cells` maps entry id to "sheet!cell".

    A combined class (same faculty, same subject, different sections, same slot) is not a clash, and neither is the
    shared room of that class. Those are appended to `combined` (when a list is given) so the screen can show them."""
    cells = cells or {}
    used = defaultdict(list)
    query = ScheduleEntry.objects.filter(version=version).select_related(
        'section', 'room', 'start_slot', 'course_offering__course').prefetch_related('faculty_assignments__faculty')
    for entry in query:
        for order in range(entry.start_slot.order, entry.start_slot.order + entry.block_length):
            when = (entry.weekday, order)
            used[('section', entry.section_id, entry.section.name) + when].append(entry)
            if entry.room_id:
                key = room_key(entry.room.code)
                used[('room', key, key) + when].append(entry)
            for link in entry.faculty_assignments.all():
                used[('faculty', link.faculty_id, link.faculty.name) + when].append(entry)
    found, together = {}, {}
    for (kind, _, name, weekday, _order), rows in used.items():
        if len(rows) < 2:
            continue
        ids = tuple(sorted(str(entry.pk) for entry in rows))
        if kind in ('faculty', 'room') and combined_classes.is_combined(rows) and (kind == 'faculty' or _shares_a_teacher(rows)):
            if kind == 'faculty':
                first = rows[0]
                together.setdefault((name, ids), {
                    'faculty': name, 'day': DAY_NAMES[weekday], 'time': fmt_time(first.start_slot.start_time),
                    'subject': f'{first.course_offering.course.code} {first.course_offering.course.name}',
                    'sections': sorted(entry.section.name for entry in rows),
                    'cells': [cells.get(entry.pk, '') for entry in rows]})
            continue
        found.setdefault((kind, name, ids), {
            'type': kind, 'name': name, 'day': DAY_NAMES[weekday],
            'classes': [{'section': e.section.name, 'cell': cells.get(e.pk, ''),
                         'subject': f'{e.course_offering.course.code} {e.course_offering.course.name}',
                         'time': fmt_time(e.start_slot.start_time),
                         'faculty_source': 'Google Sheet' if cells else 'database'} for e in rows]})
    if combined is not None:
        combined.extend(together.values())
    return list(found.values())


def _signature(version):
    rows = Counter()
    for e in ScheduleEntry.objects.filter(version=version).select_related(
            'section', 'course_offering__course', 'start_slot', 'room'):
        rows[(e.section.name, e.course_offering.course.code, e.weekday, e.start_slot.order, e.block_length,
              e.entry_type, e.room.code if e.room_id else '')] += 1
    for r in TimetableSourceReservation.objects.filter(version=version).select_related('section', 'time_slot'):
        rows[(r.section.name, 'LIB', r.weekday, r.time_slot.order, 1, 'LIBRARY', '')] += 1
    return rows


def diff_versions(old, new):
    """Count entries that differ: moved room only, or removed from / added at a day and period."""
    a, b = _signature(old), _signature(new)
    removed, added = a - b, b - a
    old_rooms, new_rooms = Counter(), Counter()
    for counter, target in ((removed, old_rooms), (added, new_rooms)):
        for key, count in counter.items():
            target[key[:-1]] += count
    room_only = sum((old_rooms & new_rooms).values())
    return {'unchanged': sum((a & b).values()), 'room_changed': room_only,
            'removed': sum(removed.values()) - room_only, 'added': sum(added.values()) - room_only,
            'sections_changed': sorted({key[0] for key in list(removed) + list(added)})}


def live_version():
    return TimetableVersion.objects.select_related('timetable__semester').filter(
        status='PUBLISHED', timetable__active=True, timetable__semester__type='EVEN',
    ).order_by('-published_at', '-version_no').first()



def _name_key(value):
    return ''.join(c for c in str(value or '').casefold() if c.isalnum())


def course_lists(workbook, section_names):
    """{section: {course code: Faculty Name cell}} read from each tab's course list (column C code, I name)."""
    found = {}
    for sheet in workbook.worksheets:
        section = SECTION_MAP.get(sheet.title.strip())
        if section not in section_names:
            continue
        top = next((r for r in range(10, 20) if str(sheet.cell(r, 3).value or '').strip() == 'Codes'), None)
        if top is None:
            continue
        rows = {}
        for row in range(top + 1, min(top + 20, sheet.max_row + 1)):
            code = str(sheet.cell(row, 3).value or '').strip()
            if code:
                rows[code] = re.sub(r'\s+', ' ', str(sheet.cell(row, 9).value or '')).strip()
        found[section] = rows
    return found


TITLES = {'dr', 'mr', 'ms', 'mrs', 'prof', 'miss'}


def _tokens(name):
    return [re.sub(r'[^a-z]', '', word) for word in str(name or '').casefold().replace('.', ' ').split()
            if re.sub(r'[^a-z]', '', word) and re.sub(r'[^a-z]', '', word) not in TITLES]


def _edits(a, b):
    """Letters that differ between two words (Levenshtein distance)."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


def _close_word(a, b):
    return a == b or (min(len(a), len(b)) >= 5 and _edits(a, b) <= 2)


def external_label(text):
    """The configured external trainer a sheet name stands for ("IBM", "IBM (Industry Trainer)"), else ''."""
    key = _name_key(text)
    for short, label in getattr(settings, 'EXTERNAL_TRAINERS', {}).items():
        base = _name_key(short)
        if key in (base, base + 'industrytrainer', _name_key(label)):
            return label
    return ''


class FacultyIndex:
    """Match a sheet's Faculty Name to the Faculty table by employee code or exact full name, never by initials."""

    def __init__(self):
        self.by_name, self.by_code, self.all = defaultdict(list), {}, list(Faculty.objects.all())
        for person in self.all:
            self.by_name[_name_key(person.name)].append(person)
            if person.employee_code:
                self.by_code[str(person.employee_code).strip().casefold()] = person

    def find(self, text):
        """Return (status, faculty): 'none' (cell empty), 'external' (configured industry trainer),
        'ok', 'unknown' (not in the table) or 'ambiguous'."""
        text = (text or '').strip()
        if not text:
            return 'none', None
        if external_label(text):
            return 'external', None
        if text.casefold() in self.by_code:
            return 'ok', self.by_code[text.casefold()]
        matches = self.by_name.get(_name_key(text), [])
        if len(matches) == 1:
            return 'ok', matches[0]
        return ('ambiguous' if matches else 'unknown'), None

    def suggest(self, text):
        """A hint only, and only for a very close spelling of the same person: every word is the same
        or one or two letters off (Awasti/Awasthi, Saurabh/Shaurbh). Different first names (Abha, Ayushi)
        never match. A shorter name that is a word-for-word part of a longer one also counts."""
        wanted = _tokens(text)
        if not wanted:
            return ''
        for person in self.all:
            have = _tokens(person.name)
            if len(have) == len(wanted) and all(_close_word(a, b) for a, b in zip(wanted, have)):
                return person.name
            short, long_ = sorted((wanted, have), key=len)
            if short and len(short) < len(long_) and (len(short) > 1 or len(short[0]) >= 5):
                it = iter(long_)
                if all(any(word == other for other in it) for word in short):
                    return person.name
        return ''


def initial_tokens(text):
    """'AB', 'AB+CD' or 'AB, CD' -> ['AB', 'CD'] (upper case)."""
    return [token.upper() for token in re.split(r'[,+&\s]+', str(text or '').strip()) if token]


def known_initials():
    return {str(person.initials).strip().upper() for person in Faculty.objects.exclude(initials='').exclude(initials__isnull=True)}


def missing_initials(text, known):
    """Initials in a cell that no Faculty record has (a configured external trainer is fine)."""
    return [token for token in initial_tokens(text) if token not in known and not external_label(token)]


def backup_database(label):
    """Copy the SQLite database file before a data change; returns the path of the copy."""
    config = settings.DATABASES['default']
    if not str(config['ENGINE']).endswith('sqlite3'):
        raise SheetSyncError('An automatic database backup is only available for SQLite. Take a backup first, then retry.')
    folder = settings.BASE_DIR / 'backups'
    folder.mkdir(exist_ok=True)
    target = folder / f"db_before_{label}_{timezone.now():%Y%m%d_%H%M%S}.sqlite3"
    source, copy = sqlite3.connect(str(config['NAME'])), sqlite3.connect(str(target))
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    return str(target)



def offering_mismatches(lists, sections, offerings, links_by_offering, people):
    """Where a Course Offering's stored faculty differs from the sheet's course list.

    Returns (rows to show, rows the "update from sheet" step applies). The sheet is the truth: a name that is
    an external trainer or not in the Faculty table clears the stored faculty (nobody else is guessed)."""
    names = {person.pk: person.name for person in people.all}
    shown, to_apply = [], []
    for section_name, codes in sorted(lists.items()):
        section = sections[section_name]
        for code, text in sorted(codes.items()):
            offering = offerings.get((section.pk, code))
            if not offering:
                continue
            status, person = people.find(text)
            if status == 'ambiguous':
                continue
            stored = {link.faculty_id for link in links_by_offering.get(offering.pk, [])}
            wanted = {person.pk} if status == 'ok' else set()
            target_external = external_label(text) if status == 'external' else ''
            if stored == wanted and (offering.external_trainer or '') == target_external:
                continue
            shown.append({'section': section_name, 'subject': f'{code} {offering.course.name}',
                          'database': sorted(names[pk] for pk in stored) + ([offering.external_trainer] if offering.external_trainer else []),
                          'sheet': text or '(blank)', 'status': status, 'can_apply': True})
            to_apply.append({'offering': str(offering.pk), 'faculty': [str(pk) for pk in wanted],
                             'external': target_external, 'sheet': text})
    return shown, to_apply


def sync(user):
    live = live_version()
    if not live:
        raise SheetSyncError('There is no published Even Semester timetable to compare with.')
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(download_workbook()), data_only=True)
    except SheetSyncError:
        raise
    except Exception as error:
        raise SheetSyncError(f'The downloaded file is not a readable Excel workbook: {error}') from error
    semester = live.timetable.semester
    sections = {s.name: s for s in Section.objects.filter(semester=semester)}
    entries, weekly_off, read = parse_workbook(workbook, {name: s.year for name, s in sections.items()})
    if not entries:
        raise SheetSyncError('No class was found. The sheet does not have the expected section tabs.')

    offerings = {(o.section_id, o.course.code): o for o in
                 CourseOffering.objects.filter(semester=semester).select_related('course')}
    faculty = defaultdict(list)
    for link in CourseOfferingFaculty.objects.filter(course_offering__semester=semester):
        faculty[link.course_offering_id].append(link)
    rooms = {r.code: r for r in Room.objects.all()}
    lists = course_lists(workbook, set(sections))
    people = FacultyIndex()
    roles = {(link.course_offering_id, link.faculty_id): link.role for links in faculty.values() for link in links}
    unmatched, external, unknown_initials = {}, {}, {}
    initials_in_table = known_initials()
    slots = {t.order: t for t in TimeSlot.objects.filter(
        template_id=live.entries.values_list('start_slot__template_id', flat=True).first())}
    problems = [{'sheet': '', 'cell': '', 'value': '', 'message': f'No sheet found for section {name}.'}
                for name in sorted(set(sections) - read)]

    def problem(item, message):
        problems.append({'sheet': item['sheet'], 'cell': item['cell'], 'value': item['raw'], 'message': message})

    with transaction.atomic():
        number = max(v.version_no for v in live.timetable.versions.all()) + 1
        draft = TimetableVersion.objects.create(timetable=live.timetable, version_no=number, status='DRAFT',
                                                previous_version=live, created_by=user)
        cells, reserved = {}, set()
        for item in entries:
            section, slot = sections[item['section']], slots.get(item['slot_order'])
            if not slot:
                problem(item, 'No time slot for this column.')
                continue
            if item['entry_type'] == 'LIBRARY':
                key = (section.pk, item['weekday'], slot.pk)
                if key not in reserved:
                    reserved.add(key)
                    TimetableSourceReservation.objects.create(
                        version=draft, section=section, weekday=item['weekday'], time_slot=slot,
                        annotation_type='LIB', original_workbook=SOURCE, worksheet=item['sheet'],
                        source_cell=item['cell'])
                continue
            offering = offerings.get((section.pk, item['course_code']))
            if not offering:
                problem(item, 'The abbreviation does not match a course offering of this section.')
                continue
            room, code = None, item['room_code']
            if code:
                room = rooms.get(code) or rooms.get(code.replace(' ', ''))
                if not room:
                    problem(item, f'Unknown room "{code}".')
            elif item['delivery_mode'] == 'OFFLINE':
                problem(item, 'Room is missing.')
            entry = ScheduleEntry.objects.create(
                version=draft, section=section, course_offering=offering, weekday=item['weekday'],
                start_slot=slot, block_length=item['block_length'], room=room,
                entry_type=item['entry_type'], delivery_mode=item['delivery_mode'])
            cells[entry.pk] = f"{item['sheet']}!{item['cell']}"
            missing = missing_initials(item.get('initials'), initials_in_table)
            if missing:
                # Never fall back to the course list's faculty (often the theory teacher) for this cell.
                for token in missing:
                    problem(item, f'initial not found: {token}')
                    unknown_initials.setdefault(token, []).append(f"{item['sheet']}!{item['cell']}")
                continue
            name = lists.get(item['section'], {}).get(offering.course.code, '')
            status, person = people.find(name)
            if status == 'ok':
                ScheduleEntryFaculty.objects.create(schedule_entry=entry, faculty=person,
                                                    role=roles.get((offering.pk, person.pk), 'PRIMARY'))
            elif status == 'external':
                label = external_label(name)
                ScheduleEntry.objects.filter(pk=entry.pk).update(external_trainer=label)
                external[label] = external.get(label, 0) + 1
            elif status == 'ambiguous':
                problem(item, f'Faculty "{name}" matches more than one person in the Faculty table.')
            elif status == 'unknown':
                unmatched.setdefault(name, []).append(f"{item['sheet']}!{item['cell']}")
        combined = []
        clashes = clash_report(draft, cells, combined)
        mismatches, to_apply = offering_mismatches(lists, sections, offerings, faculty, people)
        draft.notes = json.dumps({'source': SOURCE, 'base': str(live.pk), 'problems': len(problems),
                                  'weekly_off': weekly_off, 'offering_faculty': to_apply})
        draft.save(update_fields=['notes', 'updated_at'])
        record('TIMETABLE_SHEET_SYNCED', user, timetable=draft.timetable, version=draft,
               entity_type='TimetableVersion', entity_id=draft.pk,
               metadata={'problems': len(problems), 'clashes': len(clashes)})

    ending_plans = TemporarySchedulePlan.objects.filter(
        base_timetable_version=live, status='PUBLISHED', end_date__gte=academic_now().date()).count()
    return {'version_id': str(draft.pk), 'version_no': draft.version_no, 'live_version_no': live.version_no,
            'entries': len(cells), 'library_periods': len(reserved), 'problems': problems, 'clashes': clashes,
            'diff': diff_versions(live, draft), 'running_temporary_plans': ending_plans,
            'mismatches': mismatches,
            'external_trainers': [{'name': name, 'classes': count} for name, count in sorted(external.items())],
            'combined_classes': combined,
            'unknown_initials': [{'initial': token, 'cells': len(found), 'examples': found[:3]}
                                 for token, found in sorted(unknown_initials.items(), key=lambda pair: (-len(pair[1]), pair[0]))],
            'unmatched_faculty': [{'name': name, 'classes': len(cells_), 'cells': cells_[:3], 'suggestion': people.suggest(name)}
                                  for name, cells_ in sorted(unmatched.items())],
            'faculty_to_email': len(faculty_mail.timetable_mail.plan(draft)[0]), 'email_configured': faculty_mail.configured(),
            'email_by_default': bool(faculty_mail.automatic()),
            'can_publish': not problems and not clashes}


def publish(version_id, user, email_faculty=False, faculty_ids=None, include_empty=False, notify_faculty=True):
    """Make a clean sheet-sync draft the live timetable.

    Faculty whose own week changed get a change notice (push when notify_faculty is on, and the Updates list in the app).
    The timetable email (email_faculty) is separate and lists their changes at the top."""
    with transaction.atomic():
        draft = TimetableVersion.objects.select_for_update().select_related('timetable').filter(pk=version_id).first()
        try:
            info = json.loads(draft.notes)
            assert info['source'] == SOURCE
        except (AttributeError, ValueError, KeyError, TypeError, AssertionError):
            raise SheetSyncError('This version was not created by a Google Sheet sync.') from None
        live = live_version()
        if draft.status != 'DRAFT':
            raise SheetSyncError('Only a draft can be published.')
        if not live or str(live.pk) != info['base']:
            raise SheetSyncError('The live timetable changed after this sync. Sync again.')
        if info['problems'] or clash_report(draft):
            raise SheetSyncError('Fix the problems and clashes in the sheet, then sync again.')
        if email_faculty and not faculty_mail.configured():
            raise SheetSyncError('Email is not set up on this server. Publish without email or set EMAIL_HOST.')
        if email_faculty and faculty_ids is not None and not faculty_ids:
            raise SheetSyncError('Select at least one faculty to email, or choose All faculty.')
        now = timezone.now()
        live.status = 'ARCHIVED'
        live.save(update_fields=['status', 'updated_at'])
        draft.status, draft.published_by, draft.published_at = 'PUBLISHED', user, now
        draft.save(update_fields=['status', 'published_by', 'published_at', 'updated_at'])
        for policy in SectionWeeklyOffPolicy.objects.filter(semester=draft.timetable.semester).select_related('section'):
            day = info['weekly_off'].get(policy.section.name)
            if day is not None and day != policy.weekday:
                policy.weekday = day
                policy.save()
        record('TIMETABLE_PUBLISHED', user, timetable=draft.timetable, version=draft,
               entity_type='TimetableVersion', entity_id=draft.pk)
        from push import change_notices
        notices = change_notices.create(draft, live, actor=user, push=notify_faculty, email=False)  # before the mail, which lists them
        emailing = 0
        if email_faculty:
            emailing = faculty_mail.queue(draft, user, faculty_ids, include_empty)
    return {'version_no': draft.version_no, 'emailing': emailing, 'version_id': str(draft.pk), 'faculty_notified': len(notices)}


def test_email(version_id, user, faculty_id=None):
    version = TimetableVersion.objects.select_related('timetable__semester__session').filter(pk=version_id).first()
    if not version or not faculty_mail.configured():
        raise SheetSyncError('Email is not set up, or the draft no longer exists.')
    try:
        person = Faculty.objects.filter(pk=faculty_id).first() if faculty_id else None
        if not faculty_mail.send_test(version, user.email, person):
            raise SheetSyncError('No faculty has classes in this draft.')
    except OSError as error:
        raise SheetSyncError(f'The email could not be sent: {error}') from error
    return {'sent_to': user.email}


def _draft_for_offering_update(version_id):
    draft = TimetableVersion.objects.filter(pk=version_id).first()
    try:
        info = json.loads(draft.notes)
        assert info['source'] == SOURCE and draft.status == 'DRAFT'
    except (AttributeError, ValueError, KeyError, TypeError, AssertionError):
        raise SheetSyncError('Only a Google Sheet draft can update the Course Offerings.') from None
    return info.get('offering_faculty', [])


def offering_faculty_changes(version_id):
    """What "update Course Offering faculty from the sheet" would change right now."""
    wanted = {item['offering']: item for item in _draft_for_offering_update(version_id)}
    offerings = CourseOffering.objects.filter(pk__in=list(wanted)).select_related('course', 'section').prefetch_related(
        'faculties__faculty')
    changes = []
    for offering in offerings:
        item = wanted[str(offering.pk)]
        have = {str(link.faculty_id): link.faculty.name for link in offering.faculties.all()}
        if set(have) == set(item['faculty']) and (offering.external_trainer or '') == item.get('external', ''):
            continue
        target = sorted(p.name for p in Faculty.objects.filter(pk__in=item['faculty']))
        if item.get('external'):
            target = [f"{item['external']} (external trainer)"]
        elif not target:
            target = [f"(unassigned, sheet says {item.get('sheet') or 'blank'})" if item.get('sheet') else '(unassigned)']
        before = sorted(have.values()) + ([offering.external_trainer] if offering.external_trainer else [])
        changes.append({'section': offering.section.name, 'subject': f'{offering.course.code} {offering.course.name}',
                        'from': before, 'to': target})
    return sorted(changes, key=lambda c: (c['section'], c['subject']))


def apply_offering_faculty(version_id, user, confirmed=False):
    """Preview, or (when confirmed) back up the database and copy the sheet's faculty into the Course Offerings."""
    changes = offering_faculty_changes(version_id)
    if not confirmed:
        return {'applied': False, 'changes': changes}
    if not changes:
        return {'applied': True, 'changes': [], 'backup': '', 'updated': 0}
    backup = backup_database('offering_faculty_from_sheet')
    wanted = {item['offering']: item for item in _draft_for_offering_update(version_id)}
    updated = 0
    with transaction.atomic():
        for offering in CourseOffering.objects.filter(pk__in=list(wanted)):
            item = wanted[str(offering.pk)]
            target = set(item['faculty'])
            have = {str(link.faculty_id): link for link in CourseOfferingFaculty.objects.filter(course_offering=offering)}
            if set(have) == target and (offering.external_trainer or '') == item.get('external', ''):
                continue
            for pk, link in have.items():
                if pk not in target:
                    link.delete()
            for pk in target - set(have):
                CourseOfferingFaculty.objects.create(course_offering=offering, faculty_id=pk, role='PRIMARY', priority=1)
            CourseOffering.objects.filter(pk=offering.pk).update(external_trainer=item.get('external', ''))
            updated += 1
        record('COURSE_OFFERING_FACULTY_UPDATED_FROM_SHEET', user, entity_type='TimetableVersion', entity_id=version_id,
               metadata={'offerings': updated, 'backup': backup})
    return {'applied': True, 'changes': changes, 'backup': backup, 'updated': updated}
