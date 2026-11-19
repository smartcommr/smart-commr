from django.contrib import admin

from .models import PaymentSheet, ReportFacts, ReportInstance


@admin.register(ReportInstance)
class ReportInstanceAdmin(admin.ModelAdmin):
    list_display = ("template", "project", "period_start", "period_end", "state", "current_facts_version", "facts_state")
    list_filter = ("template", "state", "facts_state")
    search_fields = ("title", "prepared_by")
    readonly_fields = ("created_at", "updated_at", "current_facts_version")


@admin.register(ReportFacts)
class ReportFactsAdmin(admin.ModelAdmin):
    """Read-only by design: a persisted facts document is immutable history
    (W-REP-002) — regeneration writes the next version."""

    list_display = ("report", "version", "builder_version", "built_at")
    list_filter = ("builder_version",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PaymentSheet)
class PaymentSheetAdmin(admin.ModelAdmin):
    """Header only. PaymentRow is deliberately *not* registered: the admin has no
    masking layer, so an inline of bank details would be a second, unaudited way to
    read financial PII — the whole thing W-REP-006 exists to prevent. Rows are edited
    through the payments API, where masking and the audit trail live."""

    list_display = ("activity_title", "project", "activity_start", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("activity_title", "activity_location")
    readonly_fields = ("created_at", "updated_at", "attendance_session_id", "finalized_by")
