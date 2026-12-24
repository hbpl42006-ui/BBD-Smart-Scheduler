from django.contrib import admin

from .models import DeviceToken, PushLog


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
