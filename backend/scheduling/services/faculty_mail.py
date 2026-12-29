"""Email every faculty member their own weekly timetable for a version."""
import logging
import threading
from collections import defaultdict

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection, send_mail
from django.db import transaction

from django.utils.html import escape

from common.email_utils import reply_to_list, sender_header, wrap_html
from faculty.models import Faculty
from scheduling.services import timetable_mail
from scheduling.models import ScheduleEntry
from common.timefmt import fmt_time

logger = logging.getLogger(__name__)
DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']


def configured():
    """SMTP needs a host; other backends (console, file, tests) do not."""
    return bool(settings.EMAIL_HOST) or 'smtp' not in settings.EMAIL_BACKEND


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
            send_mail('Faculty timetable email report', '\n'.join(lines), sender_header(), [report_to])
        except Exception:
            logger.exception('Could not send the email report to %s', report_to)


def _start(messages, report_to=None, missing=()):
    """Sending 100+ mails takes minutes, longer than a web request may run."""
    threading.Thread(target=_deliver, args=(messages, report_to, missing)).start()


def automatic():
    """Every publish emails faculty when FACULTY_PUBLISH_EMAIL is on and email is set up."""
    return getattr(settings, 'FACULTY_PUBLISH_EMAIL', False) and configured()


def queue(version, user, faculty_ids=None, include_empty=False):
    """After the publish commits, email each chosen faculty their own timetable PDF; return how many mails.

    The work itself is in timetable_mail. A mail problem is only logged: it never fails the publish."""
    try:
        count = len(timetable_mail.plan(version, faculty_ids, include_empty)[0])
    except Exception:
        logger.exception('Could not plan the timetable emails for version %s', version.pk)
        return 0

    def run():
        try:
            if timetable_mail.prepare(version, faculty_ids, include_empty):
                timetable_mail.start(version.pk)
        except Exception:
            logger.exception('Could not start the timetable emails for version %s', version.pk)
    transaction.on_commit(run)
    return count


def send_test(version, address, faculty=None):
    """One faculty member's real mail and PDF, delivered to `address` only. False when nobody has classes."""
    if faculty is None:
        with_classes = ScheduleEntry.objects.filter(version=version).exclude(entry_type='LIBRARY').values_list(
            'faculty_assignments__faculty_id', flat=True)
        faculty = Faculty.objects.filter(active=True, pk__in=list(with_classes)).order_by('name').first()
    if faculty is None:
        return False
    timetable_mail.send_test(version, faculty, address)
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
                    f'{fmt_time(entry.start_slot.start_time)} {entry.section.name} {entry.course_offering.course.name}')
            for link in entry.faculty_assignments.all():
                found[link.faculty_id].add(line)
    return found


def queue_training(plan, user):
    """Email all faculty about a published training after commit; return how many."""
    timings = {10: '10:00 AM - 1:00 PM', 14: '2:00 PM - 5:00 PM'}
    rows = sorted({(b.start_slot.start_time.hour, b.section.name, b.room.code if b.room_id else '-')
                   for b in plan.blocks.select_related('section', 'room', 'start_slot')})
    schedule = '\n'.join(f'{section} | {timings.get(hour, hour)} | Room {room}' for hour, section, room in rows)
    suspended = _suspended_classes(plan)
    messages, missing = [], []
    for person in Faculty.objects.filter(active=True).order_by('name'):
        if not person.email:
            missing.append(person.name)
            continue
        text = (f'Dear {person.name},\n\n{plan.title} runs from {plan.start_date:%d/%m/%Y} to '
                f'{plan.end_date:%d/%m/%Y}.\n\n{schedule}')
        mine = [line for _, _, line in sorted(suspended.get(person.pk, []))]
        if mine:
            text += '\n\nThese regular classes of yours are suspended during the training:\n' + '\n'.join(mine)
        subject = f'Training schedule: {plan.title}'
        html_inner = ''.join(f'<p style="margin:0 0 10px;">{escape(line)}</p>' if line else '' for line in text.splitlines())
        msg = EmailMultiAlternatives(subject, text, sender_header(), [person.email], reply_to=reply_to_list())
        msg.attach_alternative(wrap_html(html_inner, subject), 'text/html')
        messages.append(msg)
    transaction.on_commit(lambda: _start(messages, user.email, missing))
    return len(messages)
