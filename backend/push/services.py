"""Sending push notifications with Firebase Cloud Messaging (firebase-admin).

- Only app users linked to a faculty record (faculty, or HOD, Dean, Coordinator, Super Admin who teach) receive a push.
- No credentials (FIREBASE_CREDENTIALS_FILE unset or missing) means every push is skipped and logged, nothing fails.
- PUSH_TEST_USER_EMAIL, when set, sends only to that one user (safe testing on a real database).
- Sending runs after the database commit, in a background thread (PUSH_INLINE=True in tests).
- A token that FCM rejects as unregistered is switched off so it is not tried again."""
import logging
import os
import threading

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts.app_access import APP_ROLES
from accounts.models import User

from .models import DeviceToken, PushLog

logger = logging.getLogger(__name__)

# Android notification channels. Changing a channel's sound or importance needs a NEW id (channels are immutable).
CHANNELS = {'timetable': 'timetable-updates-v1', 'reminder': 'class-reminders-v1',
            'changes': 'timetable_changes'}  # 'Timetable changes', high importance (made by the app)

_app = None
_app_lock = threading.Lock()


class TokenInvalid(Exception):
    """FCM says this token no longer belongs to an installed app."""


def configured():
    path = getattr(settings, 'FIREBASE_CREDENTIALS_FILE', '')
    return bool(path) and os.path.isfile(path)


def _firebase_app():
    global _app
    with _app_lock:
        if _app is None:
            import firebase_admin
            from firebase_admin import credentials
            _app = firebase_admin.initialize_app(credentials.Certificate(settings.FIREBASE_CREDENTIALS_FILE), name='bbd-push')
        return _app


def _send_one(token, title, body, data, channel):
    """Send one message, return the FCM message id. Raises TokenInvalid for dead tokens. Tests replace this function."""
    from firebase_admin import exceptions, messaging
    message = messaging.Message(
        token=token,
        notification=messaging.Notification(title=title, body=body) if title else None,
        data={str(k): str(v) for k, v in (data or {}).items()},
        android=messaging.AndroidConfig(priority='high', notification=messaging.AndroidNotification(channel_id=channel) if title else None),
    )
    try:
        return messaging.send(message, app=_firebase_app())
    except (messaging.UnregisteredError, messaging.SenderIdMismatchError) as error:
        raise TokenInvalid(type(error).__name__) from error
    except exceptions.InvalidArgumentError as error:
        if 'registration token' in str(error).lower():
            raise TokenInvalid('InvalidRegistrationToken') from error
        raise


def faculty_recipients(user_ids):
    """Active app users linked to a faculty record among these ids (and only the test user when PUSH_TEST_USER_EMAIL is set)."""
    users = User.objects.filter(pk__in=list(user_ids), role__in=APP_ROLES, is_active=True, faculty_profile__isnull=False)
    test_email = (getattr(settings, 'PUSH_TEST_USER_EMAIL', '') or '').strip()
    if test_email:
        users = users.filter(email__iexact=test_email)
    return users


def _push_to_devices(user, devices, kind, title, body, data, channel_id):
    """Send to these devices. Returns (sent, failed, invalid, last_error). Dead tokens are switched off."""
    sent = failed = invalid = 0
    last_error = ''
    for device in devices:
        log = PushLog(user=user, device=device, kind=kind, title=title, body=body, data=data or {})
        try:
            log.message_id = _send_one(device.token, title, body, data, channel_id) or ''
            log.status = PushLog.Status.SENT
            sent += 1
        except TokenInvalid as error:
            device.active = False
            device.save(update_fields=['active', 'updated_at'])
            log.status, log.error = PushLog.Status.FAILED, f'token no longer valid ({error})'
            invalid += 1
        except Exception as error:  # network, quota, bad credentials: logged, never raised to the caller
            logger.warning('Push %s to user %s failed: %s', kind, user.pk, type(error).__name__)
            log.status, log.error = PushLog.Status.FAILED, f'{type(error).__name__}: {error}'[:300]
            last_error = log.error
            failed += 1
        log.save()
    return sent, failed, invalid, last_error


def deliver(user, *, kind, title, body, data=None, channel='timetable'):
    """Push to one faculty user's phones. Returns (status, detail): status is 'sent', 'skipped' or 'failed'.

    Never raises. 'failed' means worth trying again later (network, quota); everything final is 'sent' or 'skipped'."""
    if not configured():
        logger.warning('Push not configured (FIREBASE_CREDENTIALS_FILE is not set or the file is missing): %s skipped', kind)
        return 'skipped', 'push not configured'
    if user is None or not faculty_recipients([user.pk]).exists():
        return 'skipped', 'push test mode, not the test user' if (getattr(settings, 'PUSH_TEST_USER_EMAIL', '') or '').strip() else 'no app account'
    devices = list(DeviceToken.objects.filter(user=user, active=True))
    if not devices:
        PushLog.objects.create(user=user, kind=kind, title=title, body=body, data=data or {}, status=PushLog.Status.SKIPPED, error='no registered device')
        return 'skipped', 'no app installed'
    sent, failed, invalid, last_error = _push_to_devices(user, devices, kind, title, body, data, CHANNELS.get(channel, channel))
    if sent:
        return 'sent', f"sent to {sent} device{'s' if sent != 1 else ''}"
    if failed:
        return 'failed', last_error or 'push failed'
    return 'skipped', 'app removed from the phone (token no longer valid)'


def send_now(user_ids, *, kind, title, body, data=None, channel='timetable'):
    """Send to every active device of these faculty users. Returns {'sent', 'failed', 'skipped'}."""
    summary = {'sent': 0, 'failed': 0, 'skipped': 0}
    ready = configured()
    channel_id = CHANNELS.get(channel, channel)
    for user in faculty_recipients(user_ids):
        devices = list(DeviceToken.objects.filter(user=user, active=True))
        if not devices or not ready:
            PushLog.objects.create(user=user, kind=kind, title=title, body=body, data=data or {}, status=PushLog.Status.SKIPPED,
                                   error='no registered device' if ready else 'push is not configured on this server')
            summary['skipped'] += 1
            continue
        sent, failed, invalid, _ = _push_to_devices(user, devices, kind, title, body, data, channel_id)
        summary['sent'] += sent
        summary['failed'] += failed + invalid
    return summary


def send_test(user, *, title, body, data=None, channel='changes'):
    """A TEST push to any one user's own phones (an admin checking their phone, or a chosen faculty member).

    Not limited to faculty or to PUSH_TEST_USER_EMAIL, because the person is picked on purpose. Returns a summary."""
    if not configured():
        return {'configured': False, 'devices': 0, 'sent': 0, 'failed': 0}
    devices = list(DeviceToken.objects.filter(user=user, active=True))
    sent, failed, invalid, _ = _push_to_devices(user, devices, 'test', title, body, data, CHANNELS.get(channel, channel))
    return {'configured': True, 'devices': len(devices), 'sent': sent, 'failed': failed + invalid}


def queue(user_ids, **message):
    """Send after the current transaction commits, in the background (inline in tests). Never raises."""
    ids = list(user_ids)
    if not ids:
        return

    def run():
        try:
            send_now(ids, **message)
        except Exception:
            logger.exception('Push %s could not be sent', message.get('kind'))

    def start():
        if getattr(settings, 'PUSH_INLINE', False):
            run()
        else:
            threading.Thread(target=run, daemon=True, name='push').start()
    transaction.on_commit(start)


def mark_seen(device):
    device.last_seen_at = timezone.now()
    device.save(update_fields=['last_seen_at', 'updated_at'])
