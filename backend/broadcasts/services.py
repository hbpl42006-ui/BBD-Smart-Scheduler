import logging
import threading
import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import close_old_connections
from django.db.models import F
from django.utils import timezone
from django.utils.html import escape

from common.email_utils import reply_to_list, sender_header, wrap_html
from faculty.models import Faculty
from .models import Broadcast, BroadcastRecipient

logger = logging.getLogger(__name__)
_running = set()
_lock = threading.Lock()


def _address(value):
    value = (value or '').strip()
    if value.lower().startswith('mailto:'):
        value = value[7:].strip()
    try:
        validate_email(value)
    except ValidationError:
        return ''
    return value


def select(scope, department_ids=(), faculty_ids=()):
    """Active faculty for the chosen scope, split into (recipients, skipped).

    Faculty are picked by their own record (id), never by initials. A person without a valid
    address, or whose address was already used by another faculty, is skipped and listed.
    """
    people = Faculty.objects.filter(active=True).select_related('department').order_by('name')
    if scope == 'department':
        people = people.filter(department_id__in=list(department_ids))
    elif scope == 'faculty':
        people = people.filter(pk__in=list(faculty_ids))
    elif scope != 'all':
        raise ValueError('Choose All faculty, a department, or selected faculty.')
    recipients, skipped, seen = [], [], set()
    for person in people:
        label = person.name or person.employee_code or 'Unnamed faculty'
        address = _address(person.email)
        if not address:
            skipped.append({'name': label, 'employee_code': person.employee_code or '',
                            'reason': 'No email address' if not (person.email or '').strip() else 'Email address is not valid'})
        elif address.lower() in seen:
            skipped.append({'name': label, 'employee_code': person.employee_code or '',
                            'reason': 'Same email address as another faculty'})
        else:
            seen.add(address.lower())
            recipients.append((person, address))
    return recipients, skipped


def full_subject(subject):
    prefix = (getattr(settings, 'BROADCAST_SUBJECT_PREFIX', '') or '').strip()
    subject = subject.strip()
    return subject if not prefix or subject.startswith(prefix) else f'{prefix} {subject}'


def create(subject, body, scope, user, department_ids=(), faculty_ids=()):
    recipients, skipped = select(scope, department_ids, faculty_ids)
    broadcast = Broadcast.objects.create(subject=subject.strip(), body=body.strip(), scope=scope, created_by=user,
                                         total_count=len(recipients), skipped=skipped)
    BroadcastRecipient.objects.bulk_create([BroadcastRecipient(broadcast=broadcast, faculty=p, email=a) for p, a in recipients])
    return broadcast


def _message(broadcast, recipient):
    name = recipient.faculty.name if recipient.faculty else ''
    subject = full_subject(broadcast.subject)
    test_address = getattr(settings, 'BROADCAST_TEST_ADDRESS', '')
    to = recipient.email
    if test_address:  # development safety: nothing reaches the real faculty
        subject, to = f'[TEST for {recipient.email}] {subject}', test_address
    html_inner = ''.join(f'<p style="margin:0 0 10px;">{escape(line)}</p>' if line.strip() else '' for line in broadcast.body.splitlines())
    html = wrap_html(html_inner, subject)
    message = EmailMultiAlternatives(subject, broadcast.body, sender_header(), [to], reply_to=reply_to_list())  # one mail per person
    message.attach_alternative(html, 'text/html')
    return message


def process(broadcast_id):
    """Send every pending recipient one by one, slowly. Safe to run again: only pending ones are sent."""
    close_old_connections()
    try:
        broadcast = Broadcast.objects.get(pk=broadcast_id)
        Broadcast.objects.filter(pk=broadcast_id).update(status=Broadcast.Status.SENDING, finished_at=None)
        interval = float(getattr(settings, 'BROADCAST_MAIL_INTERVAL', 1.0))
        first = True
        for recipient in broadcast.recipients.filter(status='pending').select_related('faculty'):
            if not first and interval > 0:
                time.sleep(interval)
            first = False
            try:
                _message(broadcast, recipient).send(fail_silently=False)
            except Exception as error:
                logger.exception('Broadcast mail failed for %s', recipient.email)
                recipient.status, recipient.error = 'failed', str(error)[:1000]
                recipient.save(update_fields=['status', 'error'])
                Broadcast.objects.filter(pk=broadcast_id).update(failed_count=F('failed_count') + 1)
            else:
                recipient.status, recipient.error, recipient.sent_at = 'sent', '', timezone.now()
                recipient.save(update_fields=['status', 'error', 'sent_at'])
                Broadcast.objects.filter(pk=broadcast_id).update(sent_count=F('sent_count') + 1)
        counts = {s: broadcast.recipients.filter(status=s).count() for s in ('sent', 'failed')}
        done = Broadcast.Status.FAILED if counts['failed'] and not counts['sent'] else Broadcast.Status.DONE
        Broadcast.objects.filter(pk=broadcast_id).update(
            status=done, sent_count=counts['sent'], failed_count=counts['failed'], finished_at=timezone.now())
    except Exception:
        logger.exception('Broadcast %s stopped unexpectedly', broadcast_id)
        Broadcast.objects.filter(pk=broadcast_id).update(status=Broadcast.Status.FAILED)
    finally:
        with _lock:
            _running.discard(str(broadcast_id))
        close_old_connections()


def start(broadcast_id):
    """Run in the background so the web request returns at once. Returns False if already running."""
    with _lock:
        if str(broadcast_id) in _running:
            return False
        _running.add(str(broadcast_id))
    if getattr(settings, 'BROADCAST_INLINE', False):
        process(broadcast_id)
    else:
        threading.Thread(target=process, args=(broadcast_id,), daemon=True).start()
    return True


def retry_failed(broadcast):
    """Put failed mails back to pending and send them (also resumes ones left pending by a restart)."""
    broadcast.recipients.filter(status='failed').update(status='pending', error='')
    Broadcast.objects.filter(pk=broadcast.pk).update(failed_count=0, status=Broadcast.Status.SENDING)
    return start(broadcast.pk)
