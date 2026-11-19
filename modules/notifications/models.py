"""
Notification models (phase 56).

* `Notification` — one entry in one user's bell. Queue-shaped events *group*: a
  sync that brings 200 records gives each reviewer one row whose `count` climbs,
  keyed by `group_key`, rather than 200 rows. A grouped row stops collecting once
  it is read, so the next arrival starts a fresh, unread one.
* `NotificationPreference` — a user's choice per kind; absent means the default
  in `enums.DEFAULT_EMAIL_MODE`.

References to the thing a notification is about (`entity_id`, `project_id`) are
soft UUIDs: this module sits above everything and must not hold FKs into other
modules' tables.
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin

from .enums import EmailMode, NotificationKind


class Notification(ModelMixin):
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=32, choices=NotificationKind.choices, db_index=True)
    title = models.CharField(max_length=255)
    body = models.CharField(max_length=500, blank=True)
    # An SPA path ("/reports/weekly/<id>"), never an absolute URL: the web app and
    # (phase 57) the email build the full link from FRONTEND_URL.
    link = models.CharField(max_length=500, blank=True)
    entity_type = models.CharField(max_length=64, blank=True)
    entity_id = models.UUIDField(null=True, blank=True)
    project_id = models.UUIDField(null=True, blank=True)
    count = models.PositiveIntegerField(default=1)
    group_key = models.CharField(max_length=255, blank=True)
    # False when the user turned the bell off for this kind but still wants email:
    # the row exists for the mailer and never shows in the bell.
    in_app = models.BooleanField(default=True)
    read_at = models.DateTimeField(null=True, blank=True)
    email_mode = models.CharField(max_length=16, choices=EmailMode.choices, default=EmailMode.OFF)
    emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["recipient", "in_app", "read_at"]),
            models.Index(fields=["recipient", "group_key"]),
            models.Index(fields=["email_mode", "emailed_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.recipient_id}: {self.title}"


class NotificationPreference(ModelMixin):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preferences")
    kind = models.CharField(max_length=32, choices=NotificationKind.choices)
    in_app = models.BooleanField(default=True)
    email_mode = models.CharField(max_length=16, choices=EmailMode.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "kind"], name="uniq_notification_pref_user_kind")]

    def __str__(self) -> str:
        return f"{self.user_id} {self.kind}: in_app={self.in_app} email={self.email_mode}"
