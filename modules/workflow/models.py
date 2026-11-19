"""
Submission review state machine and scope-filtered queues (W-SYS-040, architecture §7.5).

A Submission is the server record of a captured tool payload. (device_id,
client_uuid) is unique, so a retried push cannot duplicate (P-QA-2). The payload
is validated against the tool's captured FormSchema version and binds to it
permanently (P-QA-5). Geo/project references to projects are string-ref FKs
(layer-legal). All models inherit ModelMixin (UUIDv7 pk; created_at is the
server receive time).
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin

from .enums import SubmissionState


class Submission(ModelMixin):
    # Device identity — the pair is unique so retried pushes are idempotent (P-QA-2).
    device_id = models.CharField(max_length=128)
    client_uuid = models.UUIDField()

    tool_code = models.CharField(max_length=64)
    form_version = models.PositiveIntegerField(default=1)

    # Scoping anchors (W-SYS-022) — string-ref FKs to projects (layer-legal, no import).
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    community = models.ForeignKey("projects.Community", on_delete=models.SET_NULL, null=True, blank=True, related_name="submissions")

    payload = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=16, choices=SubmissionState.choices, default=SubmissionState.SYNCED, db_index=True)

    captured_at = models.DateTimeField(null=True, blank=True)  # device clock (display only)

    # Review metadata.
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_submissions")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    reason = models.TextField(blank=True)

    # Edit-after-rejection links the new version back to the original (M-DATA-003).
    supersedes = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="superseded_by")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["device_id", "client_uuid"], name="uniq_submission_device_client")]
        indexes = [models.Index(fields=["tool_code", "state"]), models.Index(fields=["community", "state"])]

    def __str__(self) -> str:
        return f"{self.tool_code} [{self.state}]"
