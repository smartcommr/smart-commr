"""TextChoices for workflow. Never inline string constants in models."""

from django.db import models


class SubmissionState(models.TextChoices):
    """Review state machine (architecture §7.5)."""

    CAPTURED = "captured", "Captured"
    QUEUED = "queued", "Queued"
    SYNCED = "synced", "Synced"
    UNDER_REVIEW = "under_review", "Under review"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    REDO_REQUESTED = "redo_requested", "Redo requested"
    # Replaced by a corrected record the same device sent before review began
    # (M-MOB05-040 "edit own until approved", M-DATA-003). Terminal, and *not* a
    # verdict: nobody judged this record, so it must never read as a rejection in a
    # queue, an export or an audit trail.
    SUPERSEDED = "superseded", "Superseded by a correction"


class ReviewAction(models.TextChoices):
    APPROVE = "approve", "Approve"
    REJECT = "reject", "Reject"
    REQUEST_REDO = "request_redo", "Request redo"


# Stamped on a record retired by a device correction (contract §7.6). A reason code rather
# than a bare state so the audit trail distinguishes "replaced by its own author" from any
# reviewer verdict — the monitoring module's REASON_* constants set the precedent.
REASON_SUPERSEDED_BY_CORRECTION = "SUPERSEDED_BY_CORRECTION"
