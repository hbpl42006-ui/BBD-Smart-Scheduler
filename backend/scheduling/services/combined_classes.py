"""Combined classes: one faculty member teaching the same subject to two or more sections in the same slot.

That is one class taught to several sections together, not a clash. It counts once in workload and shows as one
class (sections "CS 2A, CS 2B") in the faculty timetable. A faculty member with different subjects in one slot, or
a section twice in one slot, is still a real clash."""
from collections import OrderedDict


def key(entry):
    """Entries with the same key, taught by the same person, are one combined class."""
    practical = entry.entry_type in ('PRACTICAL', 'LAB')
    return (entry.weekday, entry.start_slot_id, entry.block_length, entry.course_offering.course_id, practical)


def group(entries):
    """One person's entries as a list of groups; a group of two or more is a combined class. Order is kept."""
    groups = OrderedDict()
    for entry in entries:
        groups.setdefault(key(entry), []).append(entry)
    return list(groups.values())


def is_combined(entries):
    """True when these entries (one slot) are the same subject for different sections: allowed, not a clash."""
    if len(entries) < 2:
        return False
    courses = {entry.course_offering.course_id for entry in entries}
    sections = [entry.section_id for entry in entries]
    return len(courses) == 1 and len(set(sections)) == len(sections)


def counted_once(entries, faculty_id):
    """For workload totals: keep the first entry of each combined class of this faculty member."""
    seen, kept = set(), []
    for entry in entries:
        marker = (faculty_id, key(entry))
        if marker in seen:
            continue
        seen.add(marker)
        kept.append(entry)
    return kept
