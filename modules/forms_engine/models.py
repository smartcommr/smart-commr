"""
Versioned form-schema registry + payload validation (P-ADR-004, architecture §7.2).

Each mobile-captured tool has a `FormSchema` per version: a JSON Schema document
that validates the submission payload. A schema is a draft until published; once
`published_at` is set it is immutable (edits require a new version), so a
submission validated against version N keeps validating against version N even
after N+1 ships (P-QA-5). All models inherit ModelMixin (UUIDv7 pk).
"""

from django.db import models

from common.mixins import ModelMixin

from .enums import ToolCategory


class FormSchema(ModelMixin):
    code = models.CharField(max_length=64)  # internal slug id (e.g. "mob05_stakeholder") — used in URLs/payloads
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=200, blank=True)  # full display name (from the source workbook)
    category = models.CharField(max_length=16, choices=ToolCategory.choices, default=ToolCategory.MOBILIZATION, db_index=True)
    document = models.JSONField(default=dict)  # a JSON Schema (draft 2020-12)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["code", "-version"]
        constraints = [models.UniqueConstraint(fields=["code", "version"], name="uniq_formschema_code_version")]

    def __str__(self) -> str:
        return f"{self.code} v{self.version}{'' if self.published_at else ' (draft)'}"

    @property
    def is_published(self) -> bool:
        return self.published_at is not None

    def save(self, *args, **kwargs):
        # A published schema is immutable: its document/version/code cannot change.
        if self.pk and not self._state.adding:
            original = FormSchema.objects.filter(pk=self.pk).first()
            if original and original.published_at is not None:
                if (original.document, original.version, original.code) != (self.document, self.version, self.code):
                    raise ValueError("Published form schemas are immutable; publish a new version.")
        super().save(*args, **kwargs)
