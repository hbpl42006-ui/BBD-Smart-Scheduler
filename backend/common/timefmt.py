"""The one place that turns a clock time into text for people: 12 hour with AM/PM.

Only for display. Times are stored and calculated as normal time values and are never changed here."""
import re

_CLOCK = re.compile(r'(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?![\d:])')


def fmt_time(value):
    """09:00 -> '9:00 AM', 13:00 -> '1:00 PM', 12:00 -> '12:00 PM', 00:30 -> '12:30 AM'."""
    hour, minute = value.hour, value.minute
    return f'{(hour - 1) % 12 + 1}:{minute:02d} {"AM" if hour < 12 else "PM"}'


def fmt_range(start, end):
    """'9:00 AM - 10:00 AM'"""
    return f'{fmt_time(start)} - {fmt_time(end)}'


def short_range(start, end):
    """The compact header used on the PDFs: '09 to 10', '10 to 11', '12 to 1', '1 to 2'. One style for every PDF."""
    first, last = (start.hour - 1) % 12 + 1, (end.hour - 1) % 12 + 1
    return f'{first:02d} to {last}' if first == 9 else f'{first} to {last}'


def localize(text):
    """Rewrite any 24 hour HH:MM in a sentence or label ('09:00-10:00', 'starts 14:00') as 12 hour text."""
    def swap(match):
        hour, minute = int(match.group(1)), int(match.group(2))
        return f'{(hour - 1) % 12 + 1}:{minute:02d} {"AM" if hour < 12 else "PM"}'
    return _CLOCK.sub(swap, str(text)) if text is not None else text
