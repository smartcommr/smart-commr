"""
Signed-URL uploads to MinIO (P-ADR-008): media bypasses the API process. The
client asks for a signed PUT URL, uploads straight to MinIO, then confirms;
images are then EXIF-stripped (capture time + geotag kept) and thumbnailed.
Objects are sha256-addressable. All models inherit ModelMixin (UUIDv7 pk).
"""

from django.db import models

from common.mixins import ModelMixin

from .enums import MediaKind


class MediaObject(ModelMixin):
    kind = models.CharField(max_length=16, choices=MediaKind.choices, default=MediaKind.IMAGE)
    original_filename = models.CharField(max_length=255)
    mime = models.CharField(max_length=127)
    size = models.BigIntegerField(default=0)  # bytes; authoritative value set on confirm
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    bucket_key = models.CharField(max_length=512, unique=True)
    # False until the client confirms the direct-to-MinIO PUT succeeded.
    uploaded = models.BooleanField(default=False)
    # Populated by the post-upload image pipeline.
    processed = models.BooleanField(default=False)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    thumbnail_key = models.CharField(max_length=512, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.original_filename} ({self.kind})"
