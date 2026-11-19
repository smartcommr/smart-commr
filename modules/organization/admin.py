from django.contrib import admin

from .models import Organization, ToRDocument


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ["org_name", "created_at", "updated_at"]
    readonly_fields = ["singleton", "created_at", "updated_at"]


@admin.register(ToRDocument)
class ToRDocumentAdmin(admin.ModelAdmin):
    list_display = ["position_title", "version", "is_active", "created_at"]
    list_filter = ["is_active"]
    readonly_fields = ["version", "created_at", "updated_at"]
