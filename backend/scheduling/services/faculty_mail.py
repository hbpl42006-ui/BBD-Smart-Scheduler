"""Email every faculty member their own weekly timetable for a version."""
import logging
import threading
from collections import defaultdict

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection, send_mail
from django.db import transaction
from django.utils.html import escape

from faculty.models import Faculty
from scheduling.models import ScheduleEntry

logger = logging.getLogger(__name__)
DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
HEADINGS = ['Day', 'Time', 'Section', 'Course', 'Room']


def configured():
    """SMTP needs a host; other backends (console, file, tests) do not."""
    return bool(settings.EMAIL_HOST) or 'smtp' not in settings.EMAIL_BACKEND


def _rows_by_faculty(version):
    rows = defaultdict(list)
    query = ScheduleEntry.objects.filter(version=version).select_related(
        'section', 'room', 'start_slot', 'course_offering__course').prefetch_related(
        'faculty_assignments', 'start_slot__template__slots')
    for entry in query:
        order = entry.start_slot.order
        window = [s for s in entry.start_slot.template.slots.all()
                  if order <= s.order < order + entry.block_length]
        end = max((s.end_time for s in window), default=entry.start_slot.end_time)
        room = entry.room.code if entry.room else ('Online' if entry.delivery_mode == 'ONLINE' else '-')
        course = entry.course_offering.course
        row = (entry.weekday, entry.start_slot.start_time, [
            DAY_NAMES[entry.weekday], f'{entry.start_slot.start_time:%H:%M}-{end:%H:%M}',
            entry.section.name, f'{course.code} {course.name}', room])
        for link in entry.faculty_assignments.all():
            rows[link.faculty_id].append(row)
    return rows


def build_messages(version, faculty_ids=None):
    """Return (one message per active faculty, names of those without an email address).

    `faculty_ids` limits it to those faculty; None means everyone."""
    rows = _rows_by_faculty(version)
    messages, missing = [], []
    people = Faculty.objects.filter(active=True).order_by('name')
    if faculty_ids is not None:
        people = people.filter(pk__in=list(faculty_ids))
    for person in people:
        if not person.email:
            missing.append(person.name)
            continue
        classes = [cells for _, _, cells in sorted(rows.get(person.pk, []), key=lambda r: (r[0], r[1], r[2]))]
        semester = version.timetable.semester
        intro = (f'Dear {person.name}, the {semester.name} {semester.session.name} timetable '
                 f'(version {version.version_no}) has been published. ')
        intro += ('Your weekly classes are below.' if classes else
                  'No class is assigned to you in it. If that is wrong, please contact the timetable coordinator.')
        text = intro + '\\n\\n' + '\\n'.join(' | '.join(cells) for cells in classes)
        cell = 'style="border:1px solid #999;padding:4px 8px"'
        head = ''.join(f'<th {cell}>{h}</th>' for h in HEADINGS)
        body = ''.join('<tr>' + ''.join(f'<td {cell}>{escape(v)}</td>' for v in cells) + '</tr>' for cells in classes)
        table = f'<table style="border-collapse:collapse"><tr>{head}</tr>{body}</table>' if classes else ''
        html = f'<p>{escape(intro)}</p>{table}'
        message = EmailMultiAlternatives('Your timetable has been published', text,
                                         settings.DEFAULT_FROM_EMAIL, [person.email])
        message.attach_alternative(html, 'text/html')
        messages.append(message)
    return messages, missing


def _deliver(messages, report_to=None, missing=()):
    failed = []
    for message in messages:
        try:  # one bad address must not stop the others
            with get_connection(fail_silently=False) as connection:
                connection.send_messages([message])
        except Exception as error:
            logger.exception('Faculty timetable email failed for %s', message.to)
            failed.append(f'{message.to[0]}: {error}')
    logger.info('Faculty timetable emails sent: %s of %s', len(messages) - len(failed), len(messages))
    if report_to:
        lines = [f'Sent: {len(messages) - len(failed)} of {len(messages)}']
        if failed:
            lines += ['', 'Not sent:'] + failed
        if missing:
            lines += ['', 'No email address in the app:'] + list(missing)
        lines += ['', 'A wrong address can still bounce later; check the sender inbox.']
        try:
            send_mail('Faculty timetable email report', '\\n'.join(lines), settings.DEFAULT_FROM_EMAIL, [report_to])
        except Exception:
            logger.exception('Could not send the email report to %s', report_to)


def _start(messages, report_to=None, missing=()):
    """Sending 100+ mails takes minutes, longer than a web request may run."""
    threading.Thread(target=_deliver, args=(messages, report_to, missing)).start()


def automatic():
    """Every publish emails faculty when FACULTY_PUBLISH_EMAIL is on and email is set up."""
    return getattr(settings, 'FACULTY_PUBLISH_EMAIL', False) and configured()


def queue(version, user, faculty_ids=None):
    """Email all (or the chosen) faculty after the publishing transaction commits; return how many."""
    messages, missing = build_messages(version, faculty_ids)
    transaction.on_commit(lambda: _start(messages, user.email, missing))
    return len(messages)


def send_test(version, address):
    """Send one real faculty mail to `address` only, and report SMTP errors."""
    messages, _ = build_messages(version)
    if not messages:
        return False
    message = messages[0]
    message.subject = f'[TEST, meant for {message.to[0]}] {message.subject}'
    message.to = [address]
    message.send()
    return True


def _suspended_classes(plan):
    """{faculty id: regular classes of the training sections that fall inside training hours}."""
    hours = defaultdict(list)
    for block in plan.blocks.select_related('start_slot'):
        first = block.start_slot.order
        hours[(block.section_id, block.weekday)].append(range(first, first + block.block_length))
    found = defaultdict(set)
    query = ScheduleEntry.objects.filter(version=plan.base_timetable_version_id,
        section__in=plan.sections.all()).select_related('section', 'start_slot', 'course_offering__course'
        ).prefetch_related('faculty_assignments')
    for entry in query:
        mine = range(entry.start_slot.order, entry.start_slot.order + entry.block_length)
        if any(set(mine) & set(window) for window in hours[(entry.section_id, entry.weekday)]):
            line = (entry.weekday, entry.start_slot.start_time, f'{DAY_NAMES[entry.weekday]} '
                    f'{entry.start_slot.start_time:%H:%M} {entry.section.name} {entry.course_offering.course.name}')
            for link in entry.faculty_assignments.all():
                found[link.faculty_id].add(line)
    return found


def queue_training(plan, user):
    """Email all faculty about a published training after commit; return how many."""
    timings = {10: '10:00-13:00', 14: '14:00-17:00'}
    rows = sorted({(b.start_slot.start_time.hour, b.section.name, b.room.code if b.room_id else '-')
                   for b in plan.blocks.select_related('section', 'room', 'start_slot')})
    schedule = '\\n'.join(f'{section} | {timings.get(hour, hour)} | Room {room}' for hour, section, room in rows)
    suspended = _suspended_classes(plan)
    messages, missing = [], []
    for person in Faculty.objects.filter(active=True).order_by('name'):
        if not person.email:
            missing.append(person.name)
            continue
        text = (f'Dear {person.name},\\n\\n{plan.title} runs from {plan.start_date:%d/%m/%Y} to '
                f'{plan.end_date:%d/%m/%Y}.\\n\\n{schedule}')
        mine = [line for _, _, line in sorted(suspended.get(person.pk, []))]
        if mine:
            text += '\\n\\nThese regular classes of yours are suspended during the training:\\n' + '\\n'.join(mine)
        messages.append(EmailMultiAlternatives(f'Training schedule: {plan.title}', text,
                                               settings.DEFAULT_FROM_EMAIL, [person.email]))
    transaction.on_commit(lambda: _start(messages, user.email, missing))
    return len(messages)
