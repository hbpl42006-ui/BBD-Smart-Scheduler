"""What changed in each faculty member's own week between the previous live version and a new version.

Rules:
- Faculty are matched between the two versions by employee code only. A Faculty record with no employee code is
  skipped and listed in `skipped_no_code`; it is never matched by id, name or initials.
- A class is one timetable entry; a 2 hour practical (block of 2) is one class. Back to back pieces of the same class
  (same day, section, subject and room) are joined, so splitting a block into two rows is not a change.
- A combined class (same subject to several sections in the same slot) is one class with all its sections.
- Classes are compared by day, start and end time, section, subject and room. Row order, entry ids, slot templates
  and spelling of codes (case, spaces) do not matter. Room aliases such as 515 and Lab515 are the same room.
- Library periods are not classes. Training plans and date range changes live in other tables, so they never appear.

Change types: ADDED, REMOVED, MOVED (day or time, the room may change too), ROOM, SECTION, SUBJECT.
A swap of two classes shows as two moves."""
import re
from collections import defaultdict

from common.timefmt import fmt_time
from scheduling.models import ScheduleEntry
from scheduling.services import temporary_schedules as ts

DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
DAY_SHORT = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def employee_code(value):
    """The matching key: spaces removed, upper case. '' means no code."""
    return re.sub(r'\s+', '', str(value or '')).upper()


def _plain(value):
    return ' '.join(str(value or '').split()).upper()


def room_key(code):
    """515 and Lab515 are one physical room."""
    return re.sub(r'^LAB(?=\d)', '', re.sub(r'\s+', '', str(code or '')).upper())


def person_name(faculty):
    user = faculty.user
    full = f'{user.first_name} {user.last_name}'.strip() if user else ''
    return faculty.name or full or faculty.initials or faculty.employee_code or 'Faculty'


def _short_time(value):
    hour = (value.hour - 1) % 12 + 1
    return f'{hour}' if value.minute == 0 else f'{hour}:{value.minute:02d}'


def _end_time(entry):
    window = ts.slots(entry.start_slot, entry.block_length)
    return window[-1].end_time if window else entry.start_slot.end_time


def _class(entry):
    start, end = entry.start_slot.start_time, _end_time(entry)
    course = entry.course_offering.course
    room = entry.room.code if entry.room_id else ('Online' if entry.delivery_mode == 'ONLINE' else 'Room pending')
    return {
        'day': entry.weekday, 'day_name': DAY_NAMES[entry.weekday], 'day_short': DAY_SHORT[entry.weekday],
        'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'), 'time': f'{fmt_time(start)} - {fmt_time(end)}',
        'short_time': f'{_short_time(start)}-{_short_time(end)}', 'start_label': entry.start_slot.label,
        'block_length': entry.block_length, 'room': room, 'room_label': room, 'section': entry.section.name,
        'course_code': course.code, 'course_short': course.short_code or course.code, 'course_name': course.name,
        'class_type': 'Practical' if entry.entry_type == 'PRACTICAL' else 'Theory',
        '_k': {'section': _plain(entry.section.name), 'course': _plain(course.code), 'day': entry.weekday,
               'start': start.strftime('%H:%M'), 'end': end.strftime('%H:%M'), 'room': room_key(room)},
    }


def _join_combined(classes):
    """One person, same subject, same time, several sections: one combined class with all sections and rooms."""
    merged = {}
    for item in classes:
        key = (item['_k']['day'], item['_k']['start'], item['_k']['end'], item['_k']['course'], item['class_type'])
        found = merged.get(key)
        if found is None:
            merged[key] = item
            continue
        sections = sorted(set(found['section'].split(', ')) | {item['section']})
        rooms = sorted(set(found['room'].split(', ')) | {item['room']})
        found['section'] = ', '.join(sections)
        found['room'] = found['room_label'] = ', '.join(rooms)
        found['_k']['section'] = ' + '.join(sorted(_plain(name) for name in sections))
        found['_k']['room'] = ' + '.join(sorted({room_key(room) for room in rooms}))
    return list(merged.values())


def _join_back_to_back(classes):
    """Two rows of the same class that touch (one ends when the next starts) are one class."""
    joined = []
    for item in sorted(classes, key=lambda c: (c['_k']['day'], c['_k']['start'], c['_k']['section'], c['_k']['course'])):
        last = joined[-1] if joined else None
        same = last and all(last['_k'][f] == item['_k'][f] for f in ('day', 'section', 'course', 'room'))
        if same and last['_k']['end'] == item['_k']['start']:
            last['_k']['end'] = item['_k']['end']
            last['end'] = item['end']
            last['block_length'] += item['block_length']
            last['time'] = f"{last['time'].split(' - ')[0]} - {item['time'].split(' - ')[1]}"
            last['short_time'] = f"{last['short_time'].split('-')[0]}-{item['short_time'].split('-')[1]}"
            continue
        joined.append(item)
    return joined


def classes_by_faculty(version):
    """{Faculty: [class, ...]} for everyone with a class in this version (library periods left out)."""
    found = defaultdict(list)
    if version is None:
        return {}
    entries = (ScheduleEntry.objects.filter(version=version).exclude(entry_type='LIBRARY')
               .select_related('start_slot__template', 'room', 'section', 'course_offering__course')
               .prefetch_related('faculty_assignments__faculty__user', 'start_slot__template__slots'))
    people = {}
    for entry in entries:
        for link in entry.faculty_assignments.all():
            people[link.faculty_id] = link.faculty
            found[link.faculty_id].append(_class(entry))
    return {people[pk]: _join_back_to_back(_join_combined(items)) for pk, items in found.items()}


def public(item):
    return {key: value for key, value in item.items() if key != '_k'} if item else None


def _label(item):
    return f"{item['course_short']} {item['section']}"


def summary_line(change):
    """One short plain line, for a push body or an email list."""
    old, new, kind = change.get('old'), change.get('new'), change['type']
    if kind == 'ADDED':
        return f"New: {_label(new)} {new['day_short']} {new['short_time']} in {new['room']}"
    if kind == 'REMOVED':
        return f"Removed: {_label(old)} {old['day_short']} {old['short_time']}"
    if kind == 'ROOM':
        return f"{_label(new)} {new['day_short']} {new['short_time']}: room {old['room']} to {new['room']}"
    if kind == 'MOVED':
        room = f", room {old['room']} to {new['room']}" if change.get('room_changed') else ''
        return f"{_label(new)} moved {old['day_short']} {old['short_time']} to {new['day_short']} {new['short_time']}{room}"
    return f"{new['day_short']} {new['short_time']}: {_label(old)} is now {_label(new)}"  # SECTION or SUBJECT


def _change(kind, old=None, new=None):
    change = {'type': kind, 'old': public(old), 'new': public(new)}
    if kind == 'MOVED':
        change['room_changed'] = old['_k']['room'] != new['_k']['room']
    change['summary'] = summary_line(change)
    return change


def _take(pool, item, fields, prefer=None):
    """Remove and return the first class in `pool` equal to `item` on `fields` (a same day one first, if asked)."""
    wanted = tuple(item['_k'][f] for f in fields)
    matches = [c for c in pool if tuple(c['_k'][f] for f in fields) == wanted]
    if prefer:
        matches.sort(key=lambda c: c['_k'][prefer] != item['_k'][prefer])
    if not matches:
        return None
    pool.remove(matches[0])
    return matches[0]


def compare(old_classes, new_classes):
    """The changes for one person, in a stable order. Empty list means nothing really changed."""
    old = sorted(old_classes, key=lambda c: (c['_k']['day'], c['_k']['start']))
    new = sorted(new_classes, key=lambda c: (c['_k']['day'], c['_k']['start']))
    changes = []
    exact = ('section', 'course', 'day', 'start', 'end', 'room')
    for item in list(old):  # 1. unchanged
        if _take(new, item, exact):
            old.remove(item)
    for item in list(old):  # 2. same class, same time, other room
        other = _take(new, item, ('section', 'course', 'day', 'start', 'end'))
        if other:
            old.remove(item)
            changes.append(_change('ROOM', item, other))
    for item in list(old):  # 3. same class at another day or time (a swap is two of these)
        other = _take(new, item, ('section', 'course'), prefer='day')
        if other:
            old.remove(item)
            changes.append(_change('MOVED', item, other))
    for item in list(old):  # 4. same time, other section or subject
        other = _take(new, item, ('day', 'start'))
        if other:
            old.remove(item)
            changes.append(_change('SUBJECT' if item['_k']['course'] != other['_k']['course'] else 'SECTION', item, other))
    changes += [_change('REMOVED', old=item) for item in old]
    changes += [_change('ADDED', new=item) for item in new]
    order = {'MOVED': 0, 'ROOM': 1, 'SUBJECT': 2, 'SECTION': 3, 'ADDED': 4, 'REMOVED': 5}
    return sorted(changes, key=lambda c: (order[c['type']], (c['new'] or c['old'])['day'], (c['new'] or c['old'])['start']))


def diff(old_version, new_version):
    """Per faculty changes from old_version (None on a first publish) to new_version.

    Returns {'first_publish', 'faculty': [{'faculty', 'employee_code', 'name', 'changes'}] (only people with changes,
    sorted by name), 'skipped_no_code': [{'faculty', 'name'}], 'unchanged': int}."""
    old_people, new_people = classes_by_faculty(old_version), classes_by_faculty(new_version)
    by_code, skipped = {}, {}
    for side, people in (('old', old_people), ('new', new_people)):
        for person, items in people.items():
            code = employee_code(person.employee_code)
            if not code:
                skipped[person.pk] = person
                continue
            slot = by_code.setdefault(code, {'faculty': person, 'old': [], 'new': []})
            if side == 'new':
                slot['faculty'] = person  # the record as it is now
            slot[side].extend(items)
    affected, unchanged = [], 0
    for code, slot in by_code.items():
        changes = compare(slot['old'], slot['new'])
        if changes:
            affected.append({'faculty': slot['faculty'], 'employee_code': code, 'name': person_name(slot['faculty']), 'changes': changes})
        else:
            unchanged += 1
    affected.sort(key=lambda row: (row['name'].casefold(), row['employee_code']))
    return {'first_publish': old_version is None, 'faculty': affected, 'unchanged': unchanged,
            'skipped_no_code': sorted(({'faculty': person, 'name': person_name(person)} for person in skipped.values()),
                                      key=lambda row: row['name'].casefold())}


def push_text(changes):
    """('Your timetable changed', '3 changes: DC CS-4L moved Fri 9-10 to Mon 2-3. Tap to see details.')"""
    count = len(changes)
    first = changes[0]['summary'] if changes else ''
    body = f"{count} change{'s' if count != 1 else ''}: {first}. Tap to see details."
    return 'Your timetable changed', body[:240]
