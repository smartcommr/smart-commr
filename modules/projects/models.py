"""
Projects and the Community anchor entity (W-SYS-020..022, MOB-04).

Community is THE anchor: stakeholders, resources, assessments and plans all
reference it. Geo references to refdata are real string-ref FKs (layer-legal,
no import; PROTECT — refdata deactivates, never deletes). Variable MOB-04
content (structures, transport, catchment, priority needs) lives in `profile`
JSONB; influencers and org/volunteers are relational child tables. All models
inherit ModelMixin (UUIDv7 pk, created_at/updated_at/created_by).
"""

from django.db import models
from django.db.models import F, Func, Value
from django.db.models.functions import Lower, Trim

from common.mixins import ModelMixin

from .enums import ProjectStatus


class Project(ModelMixin):
    name = models.CharField(max_length=255)
    programme_type = models.CharField(max_length=120, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=ProjectStatus.choices, default=ProjectStatus.ACTIVE)

    # The states this programme covers (W-SYS-023). Every community mapped into
    # the project must sit in one of them, which is what makes a project's
    # geography a declared fact rather than something inferred after the event
    # from whatever happened to be mapped.
    states = models.ManyToManyField("refdata.State", through="ProjectState", related_name="projects", blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ProjectState(ModelMixin):
    """
    Explicit project↔state join (W-SYS-023).

    A ModelMixin rather than the implicit M2M table, following the UserRole
    precedent: each grant carries a UUIDv7 pk and created_at/created_by
    (W-BE-002), so widening or narrowing a project's footprint is itself
    auditable. The state reference is a **string-ref FK** — layer-legal, since
    naming `refdata.State` in a string never imports refdata's models
    (W-BE-001) — and PROTECT, because refdata deactivates and never deletes.
    """

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="project_states")
    state = models.ForeignKey("refdata.State", on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "state"], name="uniq_project_state"),
        ]

    def __str__(self) -> str:
        return f"{self.project_id} → {self.state_id}"


class Community(ModelMixin):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="communities")

    # Geo anchors — real FKs for efficient dashboard joins / GROUP BY (Phase 4 decision).
    state = models.ForeignKey("refdata.State", on_delete=models.PROTECT, related_name="+")
    lga = models.ForeignKey("refdata.LGA", on_delete=models.PROTECT, related_name="+")
    ward = models.ForeignKey("refdata.Ward", on_delete=models.PROTECT, related_name="+")
    # Settlement may be an existing reference or a free-typed new name (MOB-04 field spec).
    settlement = models.ForeignKey("refdata.Settlement", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    settlement_name = models.CharField(max_length=255)

    estimated_population = models.PositiveIntegerField(null=True, blank=True)
    accessibility_status = models.CharField(max_length=64, blank=True)  # option code
    security_situation = models.CharField(max_length=255, blank=True)

    geo_latitude = models.FloatField(null=True, blank=True)
    geo_longitude = models.FloatField(null=True, blank=True)
    geo_accuracy_m = models.FloatField(null=True, blank=True)

    volunteer_count = models.PositiveIntegerField(default=0)

    # {structures: [...], road_accessibility, transport_means, nearby_communities, priority_needs: {sector: text}}
    profile = models.JSONField(default=dict, blank=True)

    # Idempotency anchor when materialized from an approved mob04 mobile
    # submission (soft UUID — no cross-module FK, W-BE-001); null for web-mapped.
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["settlement_name"]
        indexes = [
            models.Index(fields=["project", "ward"]),
            models.Index(fields=["state", "lga", "ward"]),
        ]
        # One community per place per project (phase 52): the same ward and the same
        # name, compared as `CommunityService.find_duplicate` compares it — case-folded,
        # trimmed, inner whitespace collapsed. The service refuses first, with a message
        # a person can act on; this is the backstop for a race between two writers. The
        # ward fixes the LGA and the state, so they need not be in the key.
        constraints = [
            models.UniqueConstraint(
                F("project"),
                F("ward"),
                Lower(Trim(Func(F("settlement_name"), Value(r"\s+"), Value(" "), Value("g"), function="REGEXP_REPLACE"))),
                name="uniq_community_place_per_project",
            ),
        ]

    def __str__(self) -> str:
        return self.settlement_name


class CommunityInfluencer(ModelMixin):
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="influencers")
    name = models.CharField(max_length=200)
    title_role = models.CharField(max_length=200, blank=True)
    contact = models.CharField(max_length=120, blank=True)
    influence_level = models.CharField(max_length=64, blank=True)  # option code

    def __str__(self) -> str:
        return self.name


class CommunityOrgVolunteer(ModelMixin):
    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name="organizations")
    org_name = models.CharField(max_length=200)
    org_type = models.CharField(max_length=64, blank=True)  # option code from `community_org_type` (refdata.OPTION_CODE_MAX_LENGTH)
    active = models.BooleanField(default=True)

    def __str__(self) -> str:
        return self.org_name
