"""Phones of faculty members for push notifications (FCM), and a log of every push attempt."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class DeviceToken(models.Model):
    class Platform(models.TextChoices):
        ANDROID = 'android', 'Android'
        IOS = 'ios', 'iOS'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='device_tokens')
    token = models.CharField(max_length=512, unique=True)  # an FCM registration token belongs to one app install
    platform = models.CharField(max_length=10, choices=Platform.choices, default=Platform.ANDROID)
    app_version = models.CharField(max_length=32, blank=True)
    device_name = models.CharField(max_length=120, blank=True)
    active = models.BooleanField(default=True)  # turned off when FCM says the token is no longer valid
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_seen_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-last_seen_at']

    def __str__(self):
        return f'{self.user} {self.platform} ...{self.token[-8:]}'


class PushLog(models.Model):
    class Status(models.TextChoices):
        SENT = 'SENT', 'Sent'
        FAILED = 'FAILED', 'Failed'
        SKIPPED = 'SKIPPED', 'Skipped'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='push_logs')
    device = models.ForeignKey(DeviceToken, null=True, blank=True, on_delete=models.SET_NULL, related_name='logs')
    kind = models.CharField(max_length=40)
    title = models.CharField(max_length=200, blank=True)
    body = models.CharField(max_length=500, blank=True)
    data = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    error = models.CharField(max_length=300, blank=True)  # never a token or a credential
    message_id = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['kind', 'created_at'])]


def default_quiet_days():
    return [5, 6]  # Saturday and Sunday (Monday is 0)


class NotificationSettings(models.Model):
    """A faculty member's reminder choices. Created with the defaults the first time it is read."""
    LEAD_CHOICES = (5, 10, 15, 30)

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notification_settings')
    class_reminders_enabled = models.BooleanField(default=True)
    lead_minutes = models.PositiveSmallIntegerField(default=10)
    morning_digest_enabled = models.BooleanField(default=False)
    digest_time = models.TimeField(default='07:30')
    quiet_days = models.JSONField(default=default_quiet_days, blank=True)  # weekdays with no reminders, Monday is 0
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Reminders for {self.user}'


class ReminderLog(models.Model):
    """One row per reminder sent (or attempted), so the every-minute job never sends the same one twice."""
    class Kind(models.TextChoices):
        CLASS = 'class', 'Class reminder'
        DIGEST = 'digest', 'Morning digest'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reminder_logs')
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CLASS)
    date = models.DateField()
    slot_start = models.TimeField()
    title = models.CharField(max_length=200, blank=True)
    body = models.CharField(max_length=500, blank=True)
    sent = models.PositiveSmallIntegerField(default=0)
    skipped = models.PositiveSmallIntegerField(default=0)
    failed = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['user', 'kind', 'date', 'slot_start'], name='one_reminder_per_class')]


class TimetableChangeNotice(models.Model):
    """One row per (published version, faculty) whose own week changed. It is what stops a second push or email.

    Push and email have their own status. The every-minute job sends what is pending or failed and due, with backoff."""
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SENDING = 'sending', 'Sending'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'
        SKIPPED = 'skipped', 'Skipped'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey('scheduling.TimetableVersion', on_delete=models.CASCADE, related_name='change_notices')
    previous_version = models.ForeignKey('scheduling.TimetableVersion', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    faculty = models.ForeignKey('faculty.Faculty', on_delete=models.CASCADE, related_name='change_notices')
    employee_code = models.CharField(max_length=50)
    faculty_name = models.CharField(max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='change_notices')
    notification = models.ForeignKey('notifications.Notification', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    changes = models.JSONField(default=list, blank=True)
    push_status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    push_detail = models.CharField(max_length=120, blank=True)  # 'sent to 1 device', 'no app installed', 'push not configured'
    email_status = models.CharField(max_length=10, choices=Status.choices, default=Status.SKIPPED)
    email_detail = models.CharField(max_length=120, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)  # empty: nothing more to try
    sending_since = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)  # short, never a token or a key
    sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['version', 'faculty'], name='one_change_notice_per_faculty_version')]

    def __str__(self):
        return f'{self.faculty_name or self.employee_code} v{getattr(self.version, "version_no", "?")}'
