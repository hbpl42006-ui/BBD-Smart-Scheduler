"""Email each faculty member their own timetable PDF (and nobody else's).

The PDF is the one page that "Download All Faculty Timetables" has for that person, built by
scheduling.faculty_book from the version being published. It is made in memory, attached to one
mail for that person, and never written to disk. Every attempt is logged in FacultyTimetableMail,
one row per (version, faculty), so nothing is sent twice unless a resend is asked for."""
import logging
import re
import threading
import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import close_old_connections
from django.utils import timezone
from django.utils.html import escape

from common.email_utils import reply_to_list, sender_header, wrap_html
from academics.models import Section
from faculty.models import Faculty
from scheduling.faculty_book import DAYS_FULL, build_faculty_book
from scheduling.models import FacultyTimetableMail as Log, ScheduleEntry, TimetableVersion

logger = logging.getLogger(__name__)
_running = set()
_lock = threading.Lock()


def configured():
    """SMTP needs a host; other backends (console, file, tests) do not."""
    return bool(settings.EMAIL_HOST) or 'smtp' not in settings.EMAIL_BACKEND


def test_mode():
    """What the screen says about delivery: whether mail really leaves this machine."""
    backend = settings.EMAIL_BACKEND
    redirect = settings.EMAIL_TEST_RECIPIENT
    fake = any(word in backend for word in ('console', 'filebased', 'locmem', 'dummy'))
    return {'test_mode': bool(fake or redirect), 'redirect_to': redirect, 'backend_delivers': not fake,
            'message': ('Test mode: emails are not delivered.' if fake else
                        f'Test mode: every email goes only to {redirect}, not to the faculty.' if redirect else '')}


def _address(value):
    value = (value or '').strip()
    try:
        validate_email(value)
    except ValidationError:
        return ''
    return value


def _sender():
    return sender_header()


def file_name(person, version):
    semester = version.timetable.semester
    part = re.sub(r'[^A-Za-z0-9]+', '_', person.name or 'Faculty').strip('_') or 'Faculty'
    kind = semester.type.title() if semester.type in ('ODD', 'EVEN') else re.sub(r'[^A-Za-z0-9]+', '_', semester.name)
    return f'Timetable_{part}_{kind}_{semester.session.name}_v{version.version_no}.pdf'


def _hours(minutes):
    return f'{round(minutes / 60, 2):g}'


def subject_for(version):
    semester = version.timetable.semester
    return f'Your Timetable: {semester.name} {semester.session.name} (v{version.version_no})'


def changes_for(version, person):
    """This person's own changes in this version (from the change notice made at Publish), or []."""
    from push.models import TimetableChangeNotice
    found = TimetableChangeNotice.objects.filter(version=version, faculty=person).values_list('changes', flat=True).first()
    return found or []


def compose(version, person, pdf, summary, changes=None):
    """The mail for one person. `pdf` is None for someone with no classes. No code, phone or other personal data.

    `changes` (their own timetable changes) are listed at the top under "What changed"."""
    semester = version.timetable.semester
    lines = [f'Dear {person.name},', '']
    if changes:
        lines += ['What changed:'] + [f'- {change["summary"]}' for change in changes] + ['']
    if pdf is None:
        lines.append(f'The {semester.name} {semester.session.name} timetable (version {version.version_no}) has been published. '
                     'No classes are allotted to you in it.')
    else:
        theory, practical, busy = summary
        free = [day for number, day in enumerate(DAYS_FULL) if number not in busy]
        lines += [f'The {semester.name} {semester.session.name} timetable (version {version.version_no}) has been published.',
                  f'Your total weekly hours: {_hours(theory + practical)} (Theory {_hours(theory)}, Practical {_hours(practical)}).',
                  f'Free day: {", ".join(free)}.' if free else 'You have classes on all working days.',
                  'Your own timetable is attached as a PDF.']
    lines += ['', 'If anything needs correction, please contact the Timetable Coordinator.', '', 'BBD Smart Scheduler']
    text = '\n'.join(lines)
    html_inner = ''.join(f'<p style="margin:0 0 10px;">{escape(line)}</p>' if line else '' for line in lines)
    subject, to = subject_for(version), [person.email]
    redirect = settings.EMAIL_TEST_RECIPIENT
    if redirect:
        subject, to = f'[TEST for {person.name}] {subject}', [redirect]
    html = wrap_html(html_inner, subject)
    message = EmailMultiAlternatives(subject, text, _sender(), to, reply_to=reply_to_list())  # exactly one recipient, no cc or bcc
    message.attach_alternative(html, 'text/html')
    if pdf is not None:
        message.attach(file_name(person, version), pdf, 'application/pdf')
    return message


def pdf_for(version, person):
    """(pdf bytes, summary) for one person from this version, or (None, None) when they have no classes."""
    info = {}
    built = build_faculty_book(Section.objects.all(), version=version, info=info, only=[person.pk])
    if not built:
        return None, None
    return built[0], info['summary'][person.pk]


def plan(version, faculty_ids=None, include_empty=False):
    """(to_send, skipped) for a version. Read only.

    to_send: [(Faculty, address, has_classes)]; skipped: [{'faculty': Faculty, 'reason': str}]."""
    people = Faculty.objects.filter(active=True).order_by('name')
    if faculty_ids is not None:
        people = people.filter(pk__in=list(faculty_ids))
    with_classes = set(ScheduleEntry.objects.filter(version=version).exclude(entry_type='LIBRARY').values_list(
        'faculty_assignments__faculty_id', flat=True))
    to_send, skipped = [], []
    for person in people:
        address = _address(person.email)
        has_classes = person.pk in with_classes
        if not address:
            skipped.append({'faculty': person, 'reason': 'No email address' if not (person.email or '').strip() else 'Email address is not valid'})
        elif not has_classes and not include_empty:
            skipped.append({'faculty': person, 'reason': 'No classes allotted'})
        else:
            to_send.append((person, address, has_classes))
    return to_send, skipped


def summary_counts(version):
    rows = Log.objects.filter(version=version)
    return {status: rows.filter(status=status).count() for status in ('pending', 'sent', 'failed', 'skipped')}


def prepare(version, faculty_ids=None, include_empty=False, resend_all=False):
    """Write the log rows for this run and return the number of mails that will be sent.

    Rows already 'sent' are left alone (that is what stops a double send) unless resend_all is true."""
    to_send, skipped = plan(version, faculty_ids, include_empty)
    for item in skipped:
        person = item['faculty']
        row, _ = Log.objects.get_or_create(version=version, faculty=person, defaults={'faculty_name': person.name})
        if row.status != Log.Status.SENT or resend_all:
            row.status, row.reason, row.email, row.faculty_name = Log.Status.SKIPPED, item['reason'], person.email or '', person.name
            row.save()
    count = 0
    for person, address, has_classes in to_send:
        row, _ = Log.objects.get_or_create(version=version, faculty=person, defaults={'faculty_name': person.name})
        if row.status == Log.Status.SENT and not resend_all:
            continue
        row.status, row.reason, row.error, row.email, row.faculty_name = Log.Status.PENDING, '' if has_classes else 'No classes allotted', '', address, person.name
        row.save()
        count += 1
    return count


def _send_one(version, row):
    person = row.faculty
    pdf, summary = pdf_for(version, person)
    message = compose(version, person, pdf, summary, changes_for(version, person))
    message.send(fail_silently=False)


def process(version_id):
    """Send every pending row, slowly, retrying a failed one. Never raises: a mail problem is only logged."""
    close_old_connections()
    try:
        version = TimetableVersion.objects.select_related('timetable__semester__session').get(pk=version_id)
        gap = 60.0 / max(settings.TIMETABLE_MAIL_PER_MINUTE, 1)
        first = True
        for row in Log.objects.filter(version=version, status=Log.Status.PENDING).select_related('faculty'):
            if row.faculty is None:
                continue
            if not first and not settings.TIMETABLE_MAIL_INLINE:
                time.sleep(gap)
            first = False
            error = ''
            for attempt in range(1, settings.TIMETABLE_MAIL_RETRIES + 1):
                row.attempts += 1
                try:
                    _send_one(version, row)
                    error = ''
                    break
                except Exception as problem:  # one bad address must not stop the rest
                    error = str(problem)[:1000]
                    logger.exception('Timetable mail failed for %s (try %s)', row.email, attempt)
                    if attempt < settings.TIMETABLE_MAIL_RETRIES:
                        time.sleep(settings.TIMETABLE_MAIL_RETRY_DELAY * 2 ** (attempt - 1))
            if error:
                row.status, row.error = Log.Status.FAILED, error
            else:
                row.status, row.error, row.sent_at = Log.Status.SENT, '', timezone.now()
            row.save()
    except Exception:
        logger.exception('Timetable mail run %s stopped unexpectedly', version_id)
    finally:
        with _lock:
            _running.discard(str(version_id))
        close_old_connections()


def start(version_id):
    """Run in the background so the web request returns at once. False if a run for this version is already going."""
    with _lock:
        if str(version_id) in _running:
            return False
        _running.add(str(version_id))
    if settings.TIMETABLE_MAIL_INLINE:
        process(version_id)
    else:
        threading.Thread(target=process, args=(version_id,), daemon=True).start()
    return True


def retry_failed(version):
    Log.objects.filter(version=version, status=Log.Status.FAILED).update(status=Log.Status.PENDING, error='')
    return start(version.pk)


def send_test(version, person, address):
    """ONE person's mail and PDF, delivered to `address` only. For checking how it looks."""
    pdf, summary = pdf_for(version, person)
    message = compose(version, person, pdf, summary)
    message.subject = f'[TEST for {person.name}] {subject_for(version)}'
    message.to = [settings.EMAIL_TEST_RECIPIENT or address]
    message.send(fail_silently=False)
