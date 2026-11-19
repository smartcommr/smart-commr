"""
Append-only audit event stream from every module (W-SYS-041, architecture §9.2).

Events carry a sha256 of the write payload, not a copy of it. Append-only is
enforced in code (save() rejects updates, delete() is blocked) and reinforced
by a read-only admin. AuditEvent.actor references AUTH_USER_MODEL by the
settings string, so audit imports nothing from identity and stays at the
bottom import-linter layer.
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin

from .enums import AuditVerb


class AuditEvent(ModelMixin):
    # actor is nullable + SET_NULL so deleting a user never erases their trail;
    # actor_email snapshots the identity at event time for the same reason.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_events",
    )
    actor_email = models.CharField(max_length=254, blank=True)
    verb = models.CharField(max_length=32, choices=AuditVerb.choices, db_index=True)
    entity_type = models.CharField(max_length=100, blank=True, help_text='e.g. "identity.User"')
    entity_id = models.CharField(max_length=64, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True, help_text="sha256 hex of the write payload")
    ip = models.GenericIPAddressField(null=True, blank=True)
    # Small non-PII context only (never a payload copy).
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["entity_type", "entity_id"]),
            models.Index(fields=["actor", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.verb} by {self.actor_email or 'system'} @ {self.created_at:%Y-%m-%d %H:%M:%S}"

    def save(self, *args, **kwargs):
        # Append-only: existing rows are immutable.
        if not self._state.adding:
            raise ValueError("AuditEvent rows are append-only and cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("AuditEvent rows are append-only and cannot be deleted.")
