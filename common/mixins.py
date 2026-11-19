"""
Model base classes shared by every module.

W-BE-002: all primary keys are UUIDv7; every row carries created_at /
updated_at / created_by. UUIDv7 is time-ordered, which keeps b-tree
indexes append-friendly and lets client-generated ids (mobile sync)
sort naturally by creation time.
"""

import uuid

import uuid_utils
from django.conf import settings
from django.db import models
from django.utils import timezone


def uuid7() -> uuid.UUID:
    # uuid_utils returns its own UUID type; Django's UUIDField wants stdlib uuid.UUID
    return uuid.UUID(str(uuid_utils.uuid7()))


class ModelMixin(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )

    objects = models.Manager()

    class Meta:
        abstract = True
