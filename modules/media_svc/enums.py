"""TextChoices for media_svc. Never inline string constants in models."""

from django.db import models


class MediaKind(models.TextChoices):
    """What a media object represents — drives allowed MIME types and processing."""

    IMAGE = "image", "Image"
    DOCUMENT = "document", "Document"
    OTHER = "other", "Other"
