from django.contrib import admin

from .models import Notification, NotificationPreference


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["recipient", "kind", "title", "count", "read_at", "email_mode", "emailed_at", "updated_at"]
    list_filter = ["kind", "email_mode"]
    search_fields = ["recipient__email", "title"]


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ["user", "kind", "in_app", "email_mode"]
    list_filter = ["kind", "email_mode"]
