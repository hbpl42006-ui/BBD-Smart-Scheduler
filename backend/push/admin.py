from django.contrib import admin

from .models import DeviceToken, NotificationSettings, PushLog, ReminderLog, TimetableChangeNotice


@admin.register(DeviceToken)
class DeviceTokenAdmin(admin.ModelAdmin):
    list_display = ('user', 'platform', 'device_name', 'app_version', 'active', 'last_seen_at')
    list_filter = ('platform', 'active')
    search_fields = ('user__email', 'device_name')
    exclude = ('token',)  # do not show raw tokens


@admin.register(PushLog)
class PushLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'kind', 'status', 'title', 'error')
    list_filter = ('kind', 'status')
    search_fields = ('user__email', 'title')


@admin.register(NotificationSettings)
class NotificationSettingsAdmin(admin.ModelAdmin):
    list_display = ('user', 'class_reminders_enabled', 'lead_minutes', 'morning_digest_enabled', 'digest_time', 'updated_at')
    search_fields = ('user__email',)


@admin.register(ReminderLog)
class ReminderLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'kind', 'date', 'slot_start', 'title', 'sent', 'skipped', 'failed')
    list_filter = ('kind', 'date')
    search_fields = ('user__email', 'title')


@admin.register(TimetableChangeNotice)
class TimetableChangeNoticeAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'faculty_name', 'employee_code', 'version', 'push_status', 'push_detail', 'email_status', 'attempts', 'next_retry_at', 'last_error')
    list_filter = ('push_status', 'email_status')
    search_fields = ('faculty_name', 'employee_code')
    readonly_fields = ('version', 'previous_version', 'faculty', 'user', 'notification', 'changes', 'created_by', 'created_at', 'updated_at', 'sent_at')
