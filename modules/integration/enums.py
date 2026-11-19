"""TextChoices for integration. Never inline string constants in models."""

from django.db import models


class TokenScope(models.TextChoices):
    """What a machine token may ask for (SAD §4.2, §5.4).

    Scopes **narrow, never widen**: each one is checked at the service layer *in
    addition to* the ordinary permission gate on the principal the token
    represents, so a token can only ever be a subset of that user's rights
    (integration README, W-SYS-002).
    """

    SUBMISSIONS_READ = "submissions:read", "Read approved submissions"
    FACTS_READ = "facts:read", "Read approved report facts"
    AGGREGATES_READ = "aggregates:read", "Read approved campaign + indicator aggregates"
    FORMS_REPLICATE = "forms:replicate", "Replicate form definitions"


class WebhookEvent(models.TextChoices):
    """The outbound event registry. Additive: a new event is a new entry here plus
    a `common.events.publish` call in the module that owns the transition."""

    SUBMISSION_APPROVED = "submission.approved", "Submission approved"
    REPORT_APPROVED = "report.approved", "Narrative report approved"
    TALLY_APPROVED = "tally.approved", "Campaign tally approved"
    # Scheduled, not bus-published: the daily CoMM-R indicator snapshot (phase 58).
    INDICATORS_SNAPSHOT = "indicators.snapshot", "CoMM-R indicator snapshot (daily)"


#: Events no module publishes on `common.events` — the integration module raises them
#: itself (on a schedule or an operator's click), so `events.register` skips them.
SCHEDULED_EVENTS: tuple[str, ...] = (WebhookEvent.INDICATORS_SNAPSHOT,)


class DeliveryStatus(models.TextChoices):
    """One webhook delivery attempt chain's state."""

    PENDING = "pending", "Pending"
    DELIVERED = "delivered", "Delivered"
    FAILED = "failed", "Failed (retries exhausted)"
