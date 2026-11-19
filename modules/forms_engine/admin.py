from django.contrib import admin

from .models import FormSchema


@admin.register(FormSchema)
class FormSchemaAdmin(admin.ModelAdmin):
    list_display = ["title", "code", "version", "category", "published_at"]
    list_filter = ["category", "code", "published_at"]
    search_fields = ["code", "title"]
    readonly_fields = ["published_at", "created_at", "updated_at"]
