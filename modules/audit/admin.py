from django.contrib import admin

from .models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    """Read-only: the audit trail is append-only (W-SYS-041)."""

    list_display = ["created_at", "verb", "actor_email", "entity_type", "entity_id", "ip"]
    list_filter = ["verb", "entity_type"]
    search_fields = ["actor_email", "entity_type", "entity_id", "payload_hash"]
    date_hierarchy = "created_at"
    ordering = ["-created_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
