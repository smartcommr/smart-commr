"""TextChoices for syncapi. Never inline string constants in models."""

from django.db import models


class SyncStream(models.TextChoices):
    """The three cursored pull streams (architecture §7.1, SRD-M M-DATA-002)."""

    SCHEMAS = "schemas", "Schemas"
    REFERENCE = "reference", "Reference"
    INBOX = "inbox", "Inbox"


class RecordStatus(models.TextChoices):
    """Per-record outcome in a batch push response (SRD-M M-DATA-001)."""

    ACCEPTED = "accepted", "Accepted"
    DUPLICATE = "duplicate", "Duplicate"
    REJECTED = "rejected", "Rejected"
