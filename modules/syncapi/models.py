"""
Mobile sync: device binding + idempotent batch ingest (architecture §7.1, §9.1, SRD-M §5).

Two models back the sync contract:
  * Device    — binds a device_id to its owner (single-owner capture, M-SYS-005),
                logs per-session clock skew, and carries the remote-wipe flag
                surfaced on the /sync/inbox stream (M-SYS-003).
  * SyncBatch — the idempotency + replay record. A row means "this batch was
                already processed"; its cached response is returned byte-for-byte
                on retransmit, making retried pushes incapable of duplicating
                (P-QA-2). Rows expire after 7 days (purged by a Celery task).

All models inherit common.mixins.ModelMixin (UUIDv7 pk; created_at is the server
receive time). Submission records themselves live in `workflow` — syncapi frames
batches around WorkflowService, never touching another module's models (W-BE-001).
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin


class Device(ModelMixin):
    """A mobile device bound to its owner at first login (architecture §9.1)."""

    device_id = models.CharField(max_length=128, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="devices")

    registered_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    # Skew between the device's newest captured_at and the server receive time,
    # logged per push session; device clocks are untrusted (architecture §7.1).
    last_clock_skew_seconds = models.FloatField(null=True, blank=True)

    # Remote wipe (M-SYS-003): set by an admin, delivered on the next inbox pull.
    wipe_requested = models.BooleanField(default=False)
    wipe_requested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.device_id


class SyncBatch(ModelMixin):
    """Idempotency + 7-day byte-identical replay record for a push (P-QA-2)."""

    device_id = models.CharField(max_length=128)
    batch_no = models.PositiveIntegerField()
    # Idempotency-Key = device_id + batch_no (architecture §7.1). Unique so a
    # retransmit is detected and the cached response replayed verbatim.
    idempotency_key = models.CharField(max_length=160, unique=True)

    response = models.JSONField(default=dict)  # the exact cached response payload
    record_count = models.PositiveIntegerField(default=0)
    received_at = models.DateTimeField()  # server-authoritative receive time

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["device_id", "batch_no"], name="uniq_syncbatch_device_batch")]
        indexes = [models.Index(fields=["created_at"])]  # purge scan by age

    def __str__(self) -> str:
        return self.idempotency_key
