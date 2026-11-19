from django.contrib import admin

from .models import MediaObject


@admin.register(MediaObject)
class MediaObjectAdmin(admin.ModelAdmin):
    list_display = ["original_filename", "kind", "mime", "size", "uploaded", "processed", "created_at"]
    list_filter = ["kind", "uploaded", "processed"]
    search_fields = ["original_filename", "bucket_key", "sha256"]
    readonly_fields = ["bucket_key", "sha256", "thumbnail_key", "width", "height", "created_at", "updated_at"]
