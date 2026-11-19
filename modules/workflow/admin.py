from django.contrib import admin

from .models import Submission


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ["tool_code", "state", "community", "reviewed_by", "reviewed_at", "created_at"]
    list_filter = ["state", "tool_code"]
    search_fields = ["device_id", "tool_code", "reason_code"]
    list_select_related = ["community", "reviewed_by"]
    readonly_fields = ["device_id", "client_uuid", "created_at", "updated_at"]
