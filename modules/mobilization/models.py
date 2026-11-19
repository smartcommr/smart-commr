"""
Mobilization tool models (MOB-02 screening, MOB-05 stakeholders, MOB-06 matrix).

Hybrid model per SRD §5.2: identity/anchor/query fields (name, phone, geo FKs,
bands, derived quadrant) are relational columns so summary cards, filters and
GROUP BYs are cheap; free-form multi-enum selections captured against the
versioned form schema live in JSONB arrays (migration-free when eHA adjusts an
option set). Geo references to refdata are string-ref FKs (layer-legal, PROTECT
— refdata deactivates, never deletes). All models inherit ModelMixin (UUIDv7 pk,
created_at/updated_at/created_by).

Rows here are the *official* (approved) pool: mobile-captured records only
materialize into these tables after review approval (workflow §7.5); the web
capture / register paths are authored directly by permission-holding staff.
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin

from .enums import DayOutcomeStatus, DIPRoundType, DIPStatus, DIPTransport, ExperienceBand, Level, MarketType, PlanStatus, Quadrant, ResourceStatus, Sex


class Mobilizer(ModelMixin):
    """Person record a screening links to or creates (W-MOB02-040).

    Deduplicated by phone within the instance — a re-screening of the same
    mobilizer reuses this record rather than spawning a duplicate person.
    """

    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=32, blank=True, db_index=True)
    email = models.EmailField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class MobilizerScreening(ModelMixin):
    """Core Competency Screening (MOB-02). Captured on web directly or synced from mobile."""

    mobilizer = models.ForeignKey(Mobilizer, on_delete=models.SET_NULL, null=True, blank=True, related_name="screenings")
    # One-to-one link back to the approved submission that materialised this row
    # (null for web-captured screenings). Lets re-approval update in place.
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # Which project screened this person (W-MOB02-040). Nullable, and the nullability
    # is the honest part: a screening captured before the anchor existed belongs to no
    # project, and guessing one would invent programme history. Such rows stay visible
    # under "Unassigned" rather than being silently attributed.
    #
    # Taken from the *submission's* anchor on materialization, never from the payload —
    # so mob02's schema and the sync contract are untouched, and a handset keeps sending
    # exactly what it sends today. SET_NULL because deleting a project must not delete
    # the record that a person was screened.
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="screenings")

    # Section A — bio-data
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, db_index=True)
    date_of_birth = models.DateField(null=True, blank=True)
    residential_address = models.CharField(max_length=500, blank=True)

    # Section B — location/base (anchor FKs for the by-LGA card + geo filters)
    state = models.ForeignKey("refdata.State", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    lga = models.ForeignKey("refdata.LGA", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    ward = models.ForeignKey("refdata.Ward", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    settlement = models.ForeignKey("refdata.Settlement", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    settlement_name = models.CharField(max_length=255, blank=True)

    # Section I — years of experience (anchor for the by-experience card).
    #
    # Sized to `refdata.OptionItem.code` rather than to today's longest band. This
    # vocabulary *is* closed — MOB-02's schema pins the four codes as an `enum` and
    # `create_submission` validates against it, which is the difference between this
    # field and `Stakeholder.age_category`, whose schema pinned nothing and whose
    # 8-character column met a 13-character code as a 500 on approval. Keeping the
    # width at the enum's own length made the column a second, quieter place for
    # that enum to be revised; it now only has to store what validation admits.
    experience_band = models.CharField(max_length=64, choices=ExperienceBand.choices, blank=True)

    # Sections C–H — multi-enum selections captured as JSONB arrays of option codes.
    qualifications = models.JSONField(default=list, blank=True)
    # Section C, from MOB-02 v3 — the field of study, one `disciplines` option code.
    # A column rather than a `details` key so the register can filter and count by it;
    # blank for every screening captured before v3 asked.
    discipline = models.CharField(max_length=64, blank=True)
    trainings = models.JSONField(default=list, blank=True)
    languages = models.JSONField(default=list, blank=True)
    core_skills = models.JSONField(default=list, blank=True)
    it_skills = models.JSONField(default=list, blank=True)
    applications = models.JSONField(default=list, blank=True)
    # Free-text "Others (+text)" extras keyed by section, plus any spillover.
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["lga"]),
            models.Index(fields=["experience_band"]),
            models.Index(fields=["project"]),
        ]

    def __str__(self) -> str:
        return self.name


class Stakeholder(ModelMixin):
    """A community stakeholder with a derived Influence–Interest quadrant (MOB-05)."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="stakeholders")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    name = models.CharField(max_length=200)
    sex = models.CharField(max_length=64, choices=Sex.choices, blank=True)
    # Sized to `refdata.OptionItem.code` and deliberately not `choices`-gated: the
    # `age_category` list is admin-editable, so the closed set this column used to
    # declare was a promise the product does not keep. It held 8 characters against
    # a seeded code of 13 (`65_plus_years`), which is how approving a stakeholder
    # became a 500 rather than a validation error. `AgeCategory` still names the
    # seeded bands for labelling.
    age_category = models.CharField(max_length=64, blank=True)
    title_designation = models.CharField(max_length=200, blank=True)
    role_in_community = models.CharField(max_length=200, blank=True)
    contact = models.CharField(max_length=160, blank=True)

    # Section A/B classification flags (W-MOB05-020).
    is_primary = models.BooleanField(default=False)
    is_secondary = models.BooleanField(default=False)
    is_key = models.BooleanField(default=False)

    influence_level = models.CharField(max_length=64, choices=Level.choices)
    interest_level = models.CharField(max_length=64, choices=Level.choices)
    # Derived on save by QuadrantService (W-BE-010) — never user-editable.
    quadrant = models.CharField(max_length=20, choices=Quadrant.choices, db_index=True)

    reason = models.TextField(blank=True)
    engagement_strategy = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["community", "quadrant"]),
        ]

    def __str__(self) -> str:
        return self.name


class StakeholderMatrix(ModelMixin):
    """Per-community Influence–Interest matrix cache (W-BE-010).

    Recomputed by QuadrantService on every stakeholder write; the matrix
    endpoint and JPEG/PDF exports read the cached quadrant buckets so the web
    SVG and server renders agree (W-MOB06-030).
    """

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="stakeholder_matrix")
    data = models.JSONField(default=dict, blank=True)  # {"q1_key_players": [...chips], ...}
    stakeholder_count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"Matrix<{self.community_id}> ({self.stakeholder_count})"


class ScoringWeightSet(ModelMixin):
    """Versioned, instance-editable MOB-09 scoring weights (W-MOB09-040).

    Weight-sets are immutable once created (like form schemas): editing in
    Settings → Scoring publishes a NEW version, so assessments scored under an
    older version are never retroactively changed. The active weight-set is the
    highest version; every stored assessment records the version it used.
    """

    version = models.PositiveIntegerField(unique=True)
    label = models.CharField(max_length=120, blank=True)
    # {sector: {indicator: weight}} — see mobilization.scoring.DEFAULT_WEIGHTS.
    weights = models.JSONField(default=dict)
    notes = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-version"]

    def __str__(self) -> str:
        return f"Weight-set v{self.version}"


class NeedsAssessment(ModelMixin):
    """Community Needs Assessment (MOB-09) with server-computed deficit scores."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="needs_assessments")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # Sections A–H captured payload (flat indicator→value), schema-validated on capture.
    sections = models.JSONField(default=dict)

    # Completed-by block (W-MOB09-020).
    completed_by_name = models.CharField(max_length=200, blank=True)
    completed_by_org = models.CharField(max_length=200, blank=True)
    completed_by_designation = models.CharField(max_length=200, blank=True)
    completed_date = models.DateField(null=True, blank=True)

    # Server-recomputed scoring outputs (the authoritative values).
    weightset_version = models.PositiveIntegerField()
    sector_scores = models.JSONField(default=dict)  # raw Σ weight×deficit per sector
    normalized = models.JSONField(default=dict)  # sector_score / max_possible
    max_possible = models.JSONField(default=dict)
    suggested_ranking = models.JSONField(default=list)  # sectors desc by normalized
    final_ranking = models.JSONField(default=list)  # suggested unless overridden
    override_justification = models.TextField(blank=True)
    identified_needs = models.JSONField(default=dict, blank=True)  # {sector: text}

    # Device-computed scores kept for the match check (M-NFR-007). A mismatch is
    # FLAGGED, never silently overwritten — server values remain authoritative.
    device_normalized = models.JSONField(default=dict, blank=True)
    score_mismatch = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community"])]

    def __str__(self) -> str:
        return f"Needs assessment <{self.community_id}>"


class NeedPrioritization(ModelMixin):
    """Needs Prioritization (MOB-10): ranks identified needs by a fixed rule."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="need_prioritizations")
    assessment = models.ForeignKey(NeedsAssessment, on_delete=models.SET_NULL, null=True, blank=True, related_name="prioritizations")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # Ranked list: [{need, sector?, negative_impact, actionable, resources, score, rank}] —
    # score = impact(H3/M2/L1) + actionable(yes 1) + resources(available 1); ties broken
    # by impact then the source assessment's sector score (W-MOB10-010).
    items = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community"])]

    def __str__(self) -> str:
        return f"Prioritization <{self.community_id}> ({len(self.items or [])} needs)"


class ResourceMappingEntry(ModelMixin):
    """Community Resource Mapping (MOB-07). Header row; resource items are children."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="resource_entries")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    completed_by = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community"])]

    def __str__(self) -> str:
        return f"Resources <{self.community_id}>"


class ResourceItem(ModelMixin):
    entry = models.ForeignKey(ResourceMappingEntry, on_delete=models.CASCADE, related_name="items")
    resource_type_name = models.CharField(max_length=200)
    available = models.BooleanField(default=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=64, choices=ResourceStatus.choices, blank=True)  # option code from `resource_functional_status` (refdata.OPTION_CODE_MAX_LENGTH)
    location = models.CharField(max_length=255, blank=True)
    owned_managed_by = models.CharField(max_length=255, blank=True)
    utilization_plan = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=["entry", "status"])]

    def __str__(self) -> str:
        return self.resource_type_name


class ProblemTree(ModelMixin):
    """Problem Tree Analysis (MOB-11): core problem, causes (roots), effects (branches).

    `causes` / `effects` are JSONB trees of at most 2 levels — a list of nodes
    `{text, children: [{text}, ...]}`; children never nest further (depth guard in
    the service). The web renders the tree (effects above, core in the middle,
    causes below) and exports PNG/PDF.
    """

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="problem_trees")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    core_problem = models.CharField(max_length=500)
    causes = models.JSONField(default=list)  # [{text, children:[{text}]}]
    effects = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community"])]

    def __str__(self) -> str:
        return self.core_problem[:60]


class ProblemAnalysisEntry(ModelMixin):
    """Community Problem Analysis (MOB-12). Header row; problem rows in JSONB.

    Each row: {stakeholder_name, reported_problem, root_causes, consequences,
    category (social/institutional/technical), priority_level (high/medium/low),
    proposed_action, responsible_persons, timeline}. `root_causes` may be
    auto-offered from an approved Problem Tree (W-MOB11-020).
    """

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="problem_analyses")
    source_submission = models.OneToOneField("workflow.Submission", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    completed_by = models.CharField(max_length=200, blank=True)
    rows = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community"])]

    def __str__(self) -> str:
        return f"Problem analysis <{self.community_id}> ({len(self.rows or [])} rows)"


# --------------------------------------------------------------------------- #
# Web-owned plan tools (MOB-08 · MOB-14 · MOB-15) — one editable grid per
# community per tool. Header columns are relational; the repeatable grid rows
# are schema-validated JSONB (SRD §5.2). Plans autosave as DRAFT and are
# finalized explicitly; only FINAL plans feed prefill/roll-ups.
# --------------------------------------------------------------------------- #
class ActionPlan(ModelMixin):
    """Action Planning Template (MOB-08)."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="action_plan")
    organization_name = models.CharField(max_length=255, blank=True)  # auto from org profile
    completed_by = models.CharField(max_length=200, blank=True)
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Action plan <{self.community_id}>"


class ResourceMobilizationPlan(ModelMixin):
    """Community Resource Mobilization Plan (MOB-14). Feeds Advocacy prefill (W-MOB14-010)."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="resource_mobilization_plan")
    organization_name = models.CharField(max_length=255, blank=True)
    activity_title = models.CharField(max_length=255, blank=True)
    activity_location = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Resource mobilization plan <{self.community_id}>"


class AdvocacyPlan(ModelMixin):
    """Advocacy & Resource Mobilization (MOB-15). Objective/stakeholder prefilled from MOB-14."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="advocacy_plan")
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Advocacy plan <{self.community_id}>"


# --------------------------------------------------------------------------- #
# Web-owned plan tools II (MOB-16 · MOB-17 · MOB-18 · MOB-19) — Phase 11.
# Same RepeatableGrid pattern: relational header columns + schema-validated JSONB
# rows, autosave DRAFT / explicit FINAL. Only FINAL plans feed prefill/roll-ups.
# --------------------------------------------------------------------------- #
class DeploymentPlan(ModelMixin):
    """Community Deployment Plan (MOB-16)."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="deployment_plan")
    organization_name = models.CharField(max_length=255, blank=True)  # auto from org profile
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Deployment plan <{self.community_id}>"


class CommsPlan(ModelMixin):
    """Communication & Dissemination Plan (MOB-17)."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="comms_plan")
    organization_name = models.CharField(max_length=255, blank=True)
    activity_title = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Comms plan <{self.community_id}>"


class TransitionRoadmap(ModelMixin):
    """Program Transition Road Map (MOB-18). Activities auto-suggest from MOB-08 (W-BE-012)."""

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="transition_roadmap")
    organization_name = models.CharField(max_length=255, blank=True)
    program_title = models.CharField(max_length=255, blank=True)
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Transition roadmap <{self.community_id}>"


class SustainabilityPlan(ModelMixin):
    """Sustainability Readiness Assessment & Plan (MOB-19).

    Ten fixed sustainability areas: all rows always present (seeded on create),
    readiness required per row on finalize; row deletion is rejected at the
    service layer (W-MOB19 fixed-grid invariant).
    """

    community = models.OneToOneField("projects.Community", on_delete=models.CASCADE, related_name="sustainability_plan")
    organization_name = models.CharField(max_length=255, blank=True)
    project_title = models.CharField(max_length=255, blank=True)
    project_closure_date = models.DateField(null=True, blank=True)
    rows = models.JSONField(default=list)
    status = models.CharField(max_length=8, choices=PlanStatus.choices, default=PlanStatus.DRAFT)
    # Optimistic-concurrency token for the whole-grid save (W-BE-016, FR-W-030).
    version = models.PositiveIntegerField(default=1)

    def __str__(self) -> str:
        return f"Sustainability plan <{self.community_id}>"


# --------------------------------------------------------------------------- #
# MOB-13 — Detailed Implementation Plan (DIP) micro-planning — Phase 12.
# A per-team, per-round web plan: header + Day Plans (1..n) + Place Listings.
# Web-owned; approval flow draft → submitted → approved with audited sign-offs
# (W-MOB13-020). Approved plans feed the mobile 'My Schedule' inbox (W-MOB13-030).
# Geo anchors are real refdata FKs (PROTECT) for scope filtering, like Community.
# --------------------------------------------------------------------------- #
class DIPlan(ModelMixin):
    """DIP header: round + geo + team + approval state and sign-offs."""

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="dips")
    round_type = models.CharField(max_length=8, choices=DIPRoundType.choices)
    year = models.PositiveIntegerField()
    state = models.ForeignKey("refdata.State", on_delete=models.PROTECT, related_name="+")
    lga = models.ForeignKey("refdata.LGA", on_delete=models.PROTECT, related_name="+")
    ward = models.ForeignKey("refdata.Ward", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    team_code = models.CharField(max_length=64, blank=True)
    settlement_head = models.CharField(max_length=255, blank=True)

    status = models.CharField(max_length=12, choices=DIPStatus.choices, default=DIPStatus.DRAFT, db_index=True)
    # Sign-offs recorded as data (role, user, timestamp) — never images (W-MOB13-020).
    # Each entry: {"role": <SignOffRole>, "user": <uuid|null>, "user_name": str, "at": iso}.
    sign_offs = models.JSONField(default=list, blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    # Catchment-area map: soft UUID resolved to a signed URL via media_svc (P-ADR-008).
    catchment_map_media_id = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["project", "status"]), models.Index(fields=["state", "lga"])]

    def __str__(self) -> str:
        return f"DIP {self.round_type} {self.year} <{self.project_id}>"


class DIPDayPlan(ModelMixin):
    """One planned day of a DIP: settlement, travel, landmarks, plan-target counts.

    Tally-sheet seam (W-MOB13-040): campaign *execution* data (household visit
    statuses, children counts, vaccine accountability) is a Monitoring-component
    concern and is NOT modelled here. When Monitoring lands, its daily tally
    record will FK back to this DIPDayPlan (the plan-target row it executed
    against). This model stores plan targets and — since phase 45 — the day's
    **outcome** (W-MOB13-060): whether the plan item was achieved, which is the
    status of the plan row exactly as `plan_activity_status` is on an Action Plan
    row, not an execution count. It lives here and not in monitoring because the
    schedule stream and the DIP export are both assembled in this module.
    """

    dip = models.ForeignKey(DIPlan, on_delete=models.CASCADE, related_name="days")
    day_date = models.DateField()
    settlement_name = models.CharField(max_length=255, blank=True)
    # The source sheet asks for "distance from the take-off point and time required
    # to reach the settlement" in one cell; captured here as two fields so each is
    # separately filterable/reportable. The Excel export re-joins them into the
    # single verbatim sheet row.
    distance_from_meeting_point = models.CharField(max_length=255, blank=True)
    estimated_travel_time = models.CharField(max_length=255, blank=True)
    transport = models.CharField(max_length=16, choices=DIPTransport.choices, blank=True)
    settlement_profile = models.TextField(blank=True)
    scattered_households = models.BooleanField(default=False)
    scattered_household_heads = models.JSONField(default=list, blank=True)  # list[str]
    high_risk = models.BooleanField(default=False)
    start_point = models.CharField(max_length=255, blank=True)  # take-off landmark
    via_midpoint = models.CharField(max_length=255, blank=True)
    end_point = models.CharField(max_length=255, blank=True)
    important_places = models.JSONField(default=list, blank=True)  # [{type, details}]
    team_meeting_point = models.CharField(max_length=255, blank=True)
    social_event = models.CharField(max_length=255, blank=True)

    # Plan-target counts (non-negative — validated at the service layer).
    households_planned = models.PositiveIntegerField(default=0)
    vaccine_doses_required = models.PositiveIntegerField(default=0)
    vials_given = models.PositiveIntegerField(default=0)
    safety_boxes = models.PositiveIntegerField(default=0)

    # Set when the day was captured on a handset (`mob13_day_plan`, W-MOB13-050)
    # and promoted here by its materializer on approval; null for a day authored
    # in the web planner. Unique so a replayed approval updates the same row, and
    # the discriminator `save_days` uses to leave field-captured days alone when
    # the planner replaces its own (a soft reference to workflow.Submission —
    # mobilization may not import that model, W-BE-001).
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)

    # Whose day this is (W-MOB13-070). Every day belongs to one field user: a
    # web-authored day is assigned by the planner, a field-captured day belongs to
    # whoever filed it (set by the materializer, never posted). Required at save
    # for web days and at submit for the plan; nullable in the schema only so the
    # rows that predate the rule keep their history. Nothing on the handset shows
    # a day to anyone but its owner (mobile phase 25), so an unassigned day is a
    # day nobody sees — which is why the planner cannot leave it blank.
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    # The day's outcome (W-MOB13-060, M-MOB13-030): recorded by the team from the
    # handset after the day, correctable on the web. Blank status = not yet recorded.
    # `outcome_version` is the optimistic-concurrency counter the row-delta pattern
    # uses (a stale version is refused with the current row, never merged).
    outcome_status = models.CharField(max_length=24, choices=DayOutcomeStatus.choices, blank=True)
    outcome_reason_code = models.CharField(max_length=64, blank=True)  # `day_outcome_reasons` item code
    outcome_comment = models.TextField(blank=True)
    outcome_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    outcome_at = models.DateTimeField(null=True, blank=True)
    outcome_version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["day_date", "created_at"]
        indexes = [models.Index(fields=["dip", "day_date"])]

    @property
    def from_field(self) -> bool:
        return self.source_submission_id is not None

    @property
    def owner(self):
        """The field user this day is for: `assigned_to`, else — on a field day that
        predates the column — its capturer. None only on a legacy web day."""
        return self.assigned_to or (self.created_by if self.from_field else None)

    def __str__(self) -> str:
        return f"DIP day {self.day_date} <{self.dip_id}>"


class DIPPlaceListing(ModelMixin):
    """A place to visit on a DIP day: school/market flags, timing, target count."""

    dip = models.ForeignKey(DIPlan, on_delete=models.CASCADE, related_name="places")
    day = models.ForeignKey(DIPDayPlan, on_delete=models.CASCADE, null=True, blank=True, related_name="places")
    settlement = models.CharField(max_length=255, blank=True)
    school_islamic = models.BooleanField(default=False)
    school_quranic = models.BooleanField(default=False)
    school_nursery = models.BooleanField(default=False)
    school_primary = models.BooleanField(default=False)
    market_type = models.CharField(max_length=8, choices=MarketType.choices, blank=True)
    planned_visit_timing = models.CharField(max_length=255, blank=True)
    number_target = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["dip"])]

    def __str__(self) -> str:
        return f"DIP place {self.settlement} <{self.dip_id}>"
