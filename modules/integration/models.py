"""
Integration models — the platform side of the DHIS2 seam (SAD §4.2, §6.5–6.6).

Three tables, and the shape of each is an architectural commitment:

  * `IntegrationToken` — a long-lived machine credential bound to a **principal**
    (an ordinary user account). The token never carries permissions of its own:
    every read re-runs `identity.authorize()` against the principal and then
    narrows by the token's scopes. Only the SHA-256 of the secret is stored, so a
    database dump cannot be replayed against the API; the plaintext exists exactly
    once, in the issue response.
  * `Webhook` — an operator-registered endpoint plus the events it subscribes to.
  * `WebhookDelivery` — one delivery chain per (webhook, event, payload), with the
    attempt counter and the last response, so the delivery log is visible rather
    than buried in worker logs.
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin

from .enums import DeliveryStatus, TokenScope, WebhookEvent


class IntegrationToken(ModelMixin):
    """A scoped, revocable machine token (P-QA-6: the middleware is just another
    external consumer — no privileged path).

    `prefix` is the public, indexed half of the credential and `token_hash` the
    private half; a presented secret is located by prefix in one indexed query and
    then compared in constant time. `principal` is the user whose rights bound the
    token — deactivate that user and every token they back stops working, which is
    the property that makes offboarding complete.
    """

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    principal = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="integration_tokens")
    prefix = models.CharField(max_length=16, unique=True, db_index=True)
    token_hash = models.CharField(max_length=64)
    scopes = models.JSONField(default=list, blank=True)  # TokenScope values
    active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    # Set when this token replaced another one (rotation keeps the audit chain).
    rotated_from = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="rotated_to")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["active", "prefix"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.prefix}…)"

    @property
    def scope_labels(self) -> list:
        labels = dict(TokenScope.choices)
        return [labels.get(s, s) for s in (self.scopes or [])]


class Webhook(ModelMixin):
    """An outbound notification endpoint. `secret` signs the body (HMAC-SHA256);
    it is write-only over the API — a rotate issues a new one rather than reading
    the old one back."""

    name = models.CharField(max_length=120)
    url = models.URLField(max_length=500)
    secret = models.CharField(max_length=64)
    events = models.JSONField(default=list, blank=True)  # WebhookEvent values
    active = models.BooleanField(default=True)
    last_delivery_at = models.DateTimeField(null=True, blank=True)
    last_delivery_status = models.CharField(max_length=16, choices=DeliveryStatus.choices, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} → {self.url}"

    @property
    def event_labels(self) -> list:
        labels = dict(WebhookEvent.choices)
        return [labels.get(e, e) for e in (self.events or [])]


class WebhookDelivery(ModelMixin):
    """One event's journey to one endpoint.

    The body is stored (a retry has to resend exactly what was signed) alongside
    its SHA-256 so the audit trail can cite a payload it does not have to re-read.
    `attempts` counts HTTP attempts, not events: a chain that succeeds on the third
    try is one row with `attempts=3`.
    """

    webhook = models.ForeignKey(Webhook, on_delete=models.CASCADE, related_name="deliveries")
    event = models.CharField(max_length=64, choices=WebhookEvent.choices, db_index=True)
    entity_id = models.CharField(max_length=64, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=DeliveryStatus.choices, default=DeliveryStatus.PENDING, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    response_status = models.PositiveIntegerField(null=True, blank=True)
    response_body = models.CharField(max_length=500, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["webhook", "status", "created_at"])]

    def __str__(self) -> str:
        return f"{self.event} → {self.webhook_id} ({self.status})"
