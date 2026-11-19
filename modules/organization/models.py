"""
Organization profile + Government Recognition compliance (MOB-03) and the
Community Mobilizer ToR (MOB-01).

Single-tenant (P-ADR-002): exactly one Organization per instance, enforced by a
unique sentinel column. Since there is only ever one row, nothing needs to be a
query column — org_name and logo (frequently read: onboarding gate + PDF
letterhead) are columns, and the variable MOB-03 content lives in `profile`
JSONB keyed by ComplianceElement. `compliance` JSONB tracks supply status per
element: {element: {supplied: bool, mov_media_ids: [...]}}. Media references are
soft UUIDs resolved to signed URLs via media_svc.services.
"""

from django.db import models

from common.mixins import ModelMixin

from .enums import EmploymentType


class Organization(ModelMixin):
    # Sentinel guarantees a single row: any second insert collides on the unique value.
    singleton = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)

    org_name = models.CharField(max_length=255)  # the only mandatory field (W-MOB03-010)
    logo_media_id = models.UUIDField(null=True, blank=True)

    # All other MOB-03 element content, keyed by ComplianceElement value.
    profile = models.JSONField(default=dict, blank=True)
    # {element: {"supplied": bool, "mov_media_ids": [uuid, ...]}}
    compliance = models.JSONField(default=dict, blank=True)

    def __str__(self) -> str:
        return self.org_name or "Organization (unnamed)"


class ToRDocument(ModelMixin):
    """A versioned Terms of Reference; one active per organization (MOB-01)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="tor_documents")
    version = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    position_title = models.CharField(max_length=200, default="Community Mobilizer")
    # Geo references to refdata are real string-ref FKs (layer-legal, no import) —
    # see the Phase 4 decisions log; PROTECT matches refdata's deactivate-not-delete.
    location_state = models.ForeignKey("refdata.State", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    location_lga = models.ForeignKey("refdata.LGA", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    employment_type = models.CharField(max_length=16, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME)
    reports_to = models.CharField(max_length=200, blank=True)
    job_summary = models.TextField(blank=True)
    key_responsibilities = models.JSONField(default=list, blank=True)  # list[str]
    qualifications = models.JSONField(default=list, blank=True)  # list[str] (option codes)
    skill_requirements = models.TextField(blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "version"], name="uniq_tor_version"),
            models.UniqueConstraint(fields=["organization"], condition=models.Q(is_active=True), name="uniq_active_tor_per_org"),
        ]

    def __str__(self) -> str:
        return f"ToR v{self.version} ({'active' if self.is_active else 'archived'})"
