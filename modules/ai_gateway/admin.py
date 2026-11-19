from django.contrib import admin

from .models import AIDraftJob


@admin.register(AIDraftJob)
class AIDraftJobAdmin(admin.ModelAdmin):
    """Read-only by design: a draft job is the provenance record an approved report
    cites (P-QA-7). Editing the model tag or the prompt version an approval was
    stamped against would make that citation a lie, so the admin only reads."""

    list_display = ("section", "surface", "subject_id", "status", "model_tag", "prompt_version", "facts_version", "created_at")
    list_filter = ("status", "surface", "model_tag")
    search_fields = ("section", "subject_id", "prompt_version")
    readonly_fields = tuple(f.name for f in AIDraftJob._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
