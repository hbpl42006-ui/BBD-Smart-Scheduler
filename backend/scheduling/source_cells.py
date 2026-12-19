"""Classification helpers for cells in official timetable grids.

These source annotations are not timetable allocations. In particular, LIB is
a source-only free-period marker and must never be converted into a class row.
"""

import re


INSTITUTIONAL_MARKERS = frozenset({'L', 'U', 'N', 'C', 'H'})


def classify_source_cell(value, *, is_break_slot=False):
    """Return a stable classification without conflating blank and LIB cells."""
    text = '' if value is None else str(value).strip()
    if text.casefold() == 'lib':
        return 'LIB_FREE_PERIOD'
    if is_break_slot:
        return 'LUNCH_OR_BREAK_SLOT'
    if not text:
        return 'BLANK'
    if text.upper() in INSTITUTIONAL_MARKERS:
        return 'INSTITUTIONAL_MARKER'
    return 'SCHEDULED_ACTIVITY'


def source_day_status(weekday, weekly_off_weekday=None):
    """Keep an official weekly OFF-day policy separate from cell contents."""
    if weekly_off_weekday is not None and weekday == weekly_off_weekday:
        return 'WEEKLY_OFF'
    return 'TEACHING_DAY'


def is_lib_free_period(value):
    """Match only the complete token after outer whitespace/case normalization."""
    return isinstance(value, str) and value.strip().casefold() == 'lib'


def normalize_source_text(value):
    """Normalization for course metadata, intentionally not used for LIB tests."""
    return re.sub(r'/+', '/', re.sub(r'\s+', '', str(value or ''))).upper()
