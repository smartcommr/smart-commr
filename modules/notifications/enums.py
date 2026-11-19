"""TextChoices for notifications. Never inline string constants in models."""

from django.db import models


class NotificationKind(models.TextChoices):
    # Work waiting in the generic review queue (REVIEW_SUBMISSIONS).
    SUBMISSION_RECEIVED = "submission_received", "Records awaiting review"
    # The verdict on a record you filed.
    SUBMISSION_REVIEWED = "submission_reviewed", "Your records were reviewed"
    # A report entered review — from the Studio or from the field (APPROVE_REPORTS).
    REPORT_SUBMITTED = "report_submitted", "Reports awaiting sign-off"
    # One gate of a multi-gate report was signed; the rest are still open.
    REPORT_GATE_SIGNED = "report_gate_signed", "Reports needing the next sign-off"
    # A report you wrote or submitted was approved.
    REPORT_APPROVED = "report_approved", "Your reports were approved"
    # Somebody commented on a report you wrote or commented on.
    REPORT_COMMENTED = "report_commented", "Comments on your reports"


class EmailMode(models.TextChoices):
    IMMEDIATE = "immediate", "Immediately"
    DIGEST = "digest", "In a digest"
    OFF = "off", "Never"


#: What a user gets before they change anything. Queue-shaped work (a sync can
#: carry hundreds of records) defaults to the digest; anything addressed to one
#: person is sent as it happens.
DEFAULT_EMAIL_MODE = {
    NotificationKind.SUBMISSION_RECEIVED: EmailMode.DIGEST,
    NotificationKind.SUBMISSION_REVIEWED: EmailMode.DIGEST,
    NotificationKind.REPORT_SUBMITTED: EmailMode.IMMEDIATE,
    NotificationKind.REPORT_GATE_SIGNED: EmailMode.IMMEDIATE,
    NotificationKind.REPORT_APPROVED: EmailMode.IMMEDIATE,
    NotificationKind.REPORT_COMMENTED: EmailMode.IMMEDIATE,
}
