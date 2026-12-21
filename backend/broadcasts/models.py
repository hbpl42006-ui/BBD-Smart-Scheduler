import uuid

from django.conf import settings
from django.db import models


class Broadcast(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft'
        SENDING = 'sending'
        DONE = 'done'
        FAILED = 'failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject = models.CharField(max_length=255)
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='broadcasts')
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    total_count = models.PositiveIntegerField(default=0)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    scope = models.CharField(max_length=20, default='all')
    # Faculty who were left out (no valid email), kept as [{"name":..,"reason":..}].
    skipped = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-created_at']


class BroadcastRecipient(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending'
        SENT = 'sent'
        FAILED = 'failed'

    broadcast = models.ForeignKey(Broadcast, on_delete=models.CASCADE, related_name='recipients')
    faculty = models.ForeignKey('faculty.Faculty', null=True, on_delete=models.SET_NULL, related_name='broadcast_recipients')
    email = models.EmailField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True, default='')
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['faculty__name', 'email']
