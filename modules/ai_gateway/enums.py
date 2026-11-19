"""TextChoices for ai_gateway. Never inline string constants in models."""

from django.db import models


class AITier(models.TextChoices):
    """The instance's AI tier (SAD §5.5). Read from `settings.AI_TIER`.

    Not a stored field — it is deployment configuration, and the enum exists so the
    capability envelope and the compose profile agree on one spelling.
    """

    NONE = "none", "Disabled"
    A = "a", "Tier A — facts-grounded report drafting"
    B = "b", "Tier B — drafting plus vision extraction"


class JobSurface(models.TextChoices):
    """What kind of record a job was requested for — the discriminator that lets one
    table serve every AI surface without the gateway holding an FK into any of them.

    Values are also the audit metadata a reader greps for, so they are spelled once
    here rather than as string literals in each calling module."""

    REPORT = "report", "Report section draft"  # Tier A (SAD §7.3)
    ATTENDANCE_SHEET = "attendance_sheet", "Attendance sheet transcription"  # Tier B (SAD §13)
    # Tier A, W-REP-011: a field officer's own section expanded into grounded prose.
    # Same guardrails, same post-check downstream; a different brief and a different
    # place for the result to land (`ReportInstance.enhancement`, never `sections`).
    REPORT_ENHANCE = "report_enhance", "Field report narrative enhancement"


class DraftStatus(models.TextChoices):
    """AIDraftJob lifecycle. `DONE` means the model returned text — not that anyone
    accepted it; whether a draft was applied is the calling surface's business."""

    PENDING = "pending", "Queued"
    RUNNING = "running", "Running"
    DONE = "done", "Drafted"
    FAILED = "failed", "Failed"
