"""Timetable change notices: on Publish, each faculty member whose own week changed gets ONE push (and, where asked,
one short email), plus an entry in their in-app Updates list.

- Both Publish paths (Google Sheet and Versions page) call create() with the previous live version.
- One TimetableChangeNotice row per (version, faculty) is created in the publish transaction; the unique constraint
  means a retried Publish never notifies anyone twice.
- After the commit a background thread sends them (inline in tests). The every-minute job
  (manage.py send_timetable_change_notices) retries what failed: after 1, 5, 15 and 60 minutes, 5 attempts in all.
- A row is claimed with a conditional update (and select_for_update with skip_locked where the database supports it),
  so two runners can never send the same notice. A row left in 'sending' for over 10 minutes goes back to pending.
- Push or mail problems are recorded on the row, never raised: Publish always succeeds."""
import logging
import re
import threading
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Role
from notifications.models import Notification, NotificationDelivery
from notifications.services import _preference, faculty_email_address, notify, queue_whatsapp, send_delivery
from scheduling.models import TimetableVersion
from scheduling.services import change_diff

from . import services
from .models import DeviceToken, TimetableChangeNotice as Notice

logger = logging.getLogger(__name__)

RETRY_MINUTES = (1, 5, 15, 60)
MAX_ATTEMPTS = 5
STUCK_AFTER = timedelta(minutes=10)
EVENT = 'TIMETABLE_UPDATED'
S = Notice.Status


def previous_live(version):
    """The version that is (or was, just before this one) live for the same timetable."""
    return (TimetableVersion.objects.filter(timetable_id=version.timetable_id, status='PUBLISHED')
            .exclude(pk=version.pk).order_by('-published_at', '-version_no').first())


def _clean(text):
    """Short and safe for the database and the admin: long token-like strings are hidden."""
    return re.sub(r'[A-Za-z0-9_\-:]{60,}', '[hidden]', str(text or ''))[:300]


def _app_ready(user):
    return bool(user and user.is_active and services.faculty_recipients([user.pk]).exists()
                and DeviceToken.objects.filter(user=user, active=True).exists())


def preview(version, previous=None):
    """What a Publish of `version` would send, for the admin screen. Read only."""
    previous = previous if previous is not None else previous_live(version)
    result = change_diff.diff(previous, version)
    people = []
    if not result['first_publish']:
        for row in result['faculty']:
            user = row['faculty'].user
            people.append({'faculty_id': str(row['faculty'].pk), 'name': row['name'], 'employee_code': row['employee_code'],
                           'changes_count': len(row['changes']), 'changes': row['changes'], 'has_app': _app_ready(user),
                           'has_account': bool(user and user.is_active)})
    return {'version_id': str(version.pk), 'version_no': version.version_no,
            'previous_version_no': previous.version_no if previous else None, 'first_publish': result['first_publish'],
            'push_configured': services.configured(),
            'push_test_mode': bool((getattr(settings, 'PUSH_TEST_USER_EMAIL', '') or '').strip()),
            'faculty': people, 'faculty_count': len(people), 'no_faculty_affected': not result['first_publish'] and not people,
            'skipped_no_code': [{'faculty_id': str(row['faculty'].pk), 'name': row['name']} for row in result['skipped_no_code']]}


def _message(version, changes):
    lines = [f'Your timetable changed in version {version.version_no}.', '']
    lines += [f'{number}. {change["summary"]}' for number, change in enumerate(changes, 1)]
    lines += ['', f'See your week: {getattr(settings, "FRONTEND_URL", "http://localhost:3000")}/my-timetable']
    return '\n'.join(lines)


def create(version, previous, actor=None, push=True, email=False):
    """Inside the publish transaction: one notice per changed faculty member. Returns the new notices.

    No previous live version (a first publish) means no change notices at all. Never raises."""
    if previous is None:
        return []
    try:
        result = change_diff.diff(previous, version)
        now, made = timezone.now(), []
        for row in result['faculty']:
            person, changes = row['faculty'], row['changes']
            user = person.user if person.user_id and person.user.is_active else None
            notice, created = Notice.objects.get_or_create(version=version, faculty=person, defaults={
                'previous_version': previous, 'employee_code': row['employee_code'], 'faculty_name': row['name'],
                'user': user, 'changes': changes, 'created_by': actor if getattr(actor, 'pk', None) else None})
            if not created:
                continue  # this version already notified this person
            if user:
                notification = Notification.objects.create(
                    recipient=user, actor=notice.created_by, event_type=EVENT, title='Your timetable changed',
                    message=_message(version, changes), action_url='/my-timetable',
                    metadata={'version': version.version_no, 'version_id': str(version.pk),
                              'previous_version': previous.version_no, 'notice_id': str(notice.pk), 'changes': changes})
                notice.notification = notification
                queue_whatsapp(notification, user)
            notice.push_status, notice.push_detail = ((S.PENDING, '') if push and user else
                                                      (S.SKIPPED, 'notify faculty was off' if user else 'no app account'))
            wants_mail = email and user and _preference(user).email_enabled
            address = faculty_email_address(user) if wants_mail else None
            notice.email_status, notice.email_detail = ((S.PENDING, '') if address else
                                                        (S.SKIPPED, 'no email address' if wants_mail else 'covered by the timetable email or not asked'))
            notice.next_retry_at = now if S.PENDING in (notice.push_status, notice.email_status) else None
            notice.save()
            made.append(notice)
        if made:
            transaction.on_commit(lambda: start(version.pk))
        return made
    except Exception:
        logger.exception('Could not create timetable change notices for version %s', version.pk)
        return []


def announce_first_publish(version, actor=None, email=True):
    """A first ever publish: no change notices; each faculty member with classes gets the usual 'published' notice."""
    for person, classes in change_diff.classes_by_faculty(version).items():
        user = person.user if person.user_id else None
        if not user or not user.is_active:
            continue
        notify(event_type='TIMETABLE_PUBLISHED', recipients=[user], title='BBD Smart Scheduler - Timetable Published',
               message=f'Your official timetable for {version.timetable.title} has been published.',
               metadata={'version': version.version_no, 'previous_version': None,
                         'changes': [{'type': 'ADDED', 'old': None, 'new': change_diff.public(item)} for item in classes]},
               actor=actor, email=email)


def start(version_id=None):
    """Send what is due, in a background thread (inline in tests). Never raises."""
    def run():
        close_old_connections()
        try:
            process_due(version_id)
        except Exception:
            logger.exception('Timetable change notices could not be processed')
        finally:
            close_old_connections()
    if getattr(settings, 'PUSH_INLINE', False):
        run()
    else:
        threading.Thread(target=run, daemon=True, name='change-notices').start()


def release_stuck(now=None):
    """A runner that died mid send leaves 'sending' behind: after 10 minutes those channels are pending again."""
    now = now or timezone.now()
    count = 0
    for notice in Notice.objects.filter(Q(push_status=S.SENDING) | Q(email_status=S.SENDING), sending_since__lt=now - STUCK_AFTER):
        for field in ('push_status', 'email_status'):
            if getattr(notice, field) == S.SENDING:
                setattr(notice, field, S.PENDING)
        notice.next_retry_at, notice.sending_since = now, None
        notice.save(update_fields=['push_status', 'email_status', 'next_retry_at', 'sending_since', 'updated_at'])
        count += 1
    return count


def _due(now):
    waiting = [S.PENDING, S.FAILED]
    return Notice.objects.filter(Q(push_status__in=waiting) | Q(email_status__in=waiting), next_retry_at__isnull=False, next_retry_at__lte=now)


def claim(notice_id, attempts, now=None):
    """Take one notice for sending. True only for the one runner whose conditional update wins."""
    now = now or timezone.now()
    with transaction.atomic():
        rows = _due(now).filter(pk=notice_id, attempts=attempts)
        if connection.features.has_select_for_update_skip_locked:
            rows = rows.select_for_update(skip_locked=True)
        notice = rows.first()
        if notice is None:
            return None
        changes = {field: S.SENDING for field in ('push_status', 'email_status') if getattr(notice, field) in (S.PENDING, S.FAILED)}
        won = Notice.objects.filter(pk=notice_id, attempts=attempts).update(
            attempts=F('attempts') + 1, sending_since=now, updated_at=now, **changes)
        if not won:
            return None
    return Notice.objects.select_related('user', 'notification', 'version', 'faculty').get(pk=notice_id)


def _send_push(notice):
    title, body = change_diff.push_text(notice.changes)
    data = {'type': 'timetable_changes', 'version_id': str(notice.version_id), 'notice_id': str(notice.pk),
            'notification_id': str(notice.notification_id or '')}
    return services.deliver(notice.user, kind='timetable_changes', title=title, body=body, data=data, channel='changes')


def _send_email(notice):
    if not notice.notification_id or not notice.user:
        return 'skipped', 'no account'
    address = faculty_email_address(notice.user)
    if not address:
        return 'skipped', 'no email address'
    redirect = getattr(settings, 'EMAIL_TEST_RECIPIENT', '')  # never mail real faculty from a test setup
    delivery, _ = NotificationDelivery.objects.get_or_create(notification=notice.notification, channel='EMAIL',
                                                             defaults={'recipient_address': redirect or address})
    if delivery.status == 'SENT':
        return 'sent', 'email sent'
    delivery = send_delivery(delivery)
    return ('sent', 'email sent') if delivery.status == 'SENT' else ('failed', _clean(delivery.last_error) or 'email failed')


def _finish(notice, results, now):
    errors = []
    retry = notice.attempts < MAX_ATTEMPTS
    for field, (status, detail) in results.items():
        if status == 'failed':
            errors.append(detail)
            status = S.FAILED
        setattr(notice, field, status)
        setattr(notice, field.replace('_status', '_detail'), _clean(detail)[:120])
    still_failing = any(getattr(notice, f) == S.FAILED for f in ('push_status', 'email_status'))
    notice.next_retry_at = now + timedelta(minutes=RETRY_MINUTES[min(notice.attempts, len(RETRY_MINUTES)) - 1]) if still_failing and retry else None
    notice.last_error = _clean('; '.join(errors)) if errors else ''
    notice.sending_since = None
    if any(getattr(notice, f) == S.SENT for f in ('push_status', 'email_status')) and not notice.sent_at:
        notice.sent_at = now
    notice.save()


def send(notice, now=None):
    """Send the channels of a claimed notice and record the result."""
    results = {}
    if notice.push_status == S.SENDING:
        try:
            results['push_status'] = _send_push(notice)
        except Exception as error:
            results['push_status'] = ('failed', f'{type(error).__name__}')
    if notice.email_status == S.SENDING:
        try:
            results['email_status'] = _send_email(notice)
        except Exception as error:
            results['email_status'] = ('failed', f'{type(error).__name__}')
    _finish(notice, results, timezone.now() if now is None else now)
    return results


def process_due(version_id=None, now=None, limit=500):
    """Send every due notice (of one version, or all). Returns {'processed', 'released'}."""
    now = now or timezone.now()
    released = release_stuck(now)
    rows = _due(now).order_by('next_retry_at', 'created_at')
    if version_id:
        rows = rows.filter(version_id=version_id)
    processed = 0
    for notice_id, attempts in list(rows.values_list('pk', 'attempts')[:limit]):
        notice = claim(notice_id, attempts, now)
        if notice is None:
            continue  # another runner has it
        send(notice, now)
        processed += 1
    return {'processed': processed, 'released': released}


def summary(version):
    """After a Publish: how the push and email went, for the admin screen."""
    rows = list(Notice.objects.filter(version=version).order_by('faculty_name'))
    def count(field, status, detail=None):
        return sum(1 for row in rows if getattr(row, field) == status and (detail is None or getattr(row, field.replace('_status', '_detail')) == detail))
    return {'total': len(rows),
            'push': {'sent': count('push_status', S.SENT), 'failed': count('push_status', S.FAILED),
                     'pending': count('push_status', S.PENDING) + count('push_status', S.SENDING),
                     'no_app': count('push_status', S.SKIPPED, 'no app installed') + count('push_status', S.SKIPPED, 'no app account')
                     + count('push_status', S.SKIPPED, 'app removed from the phone (token no longer valid)'),
                     'not_configured': count('push_status', S.SKIPPED, 'push not configured'),
                     'off': count('push_status', S.SKIPPED, 'notify faculty was off')},
            'email': {'sent': count('email_status', S.SENT), 'failed': count('email_status', S.FAILED),
                      'pending': count('email_status', S.PENDING) + count('email_status', S.SENDING)},
            'rows': [{'name': row.faculty_name, 'employee_code': row.employee_code, 'changes_count': len(row.changes or []),
                      'push_status': row.push_status, 'push_detail': row.push_detail, 'email_status': row.email_status,
                      'email_detail': row.email_detail, 'attempts': row.attempts} for row in rows]}


STAFF = {Role.SUPER_ADMIN, Role.ACADEMIC_ADMIN, Role.TIMETABLE_COORDINATOR, Role.HOD_OR_DEAN_APPROVER}


def can_view(user):
    return bool(user.is_superuser or user.role in STAFF)
