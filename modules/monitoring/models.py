"""
Monitoring models (W-MON-001/002 · SRD §5.2).

The Monitoring component's new behaviour class is the LIVING TRACKER: a document
whose rows are individually updatable after creation, with no draft/current split
(the document is always live). Anchor/query fields are relational columns; the
variable grid content is a JSONB `rows` array where each row carries a stable
`row_id` (UUIDv7), a `row_version` (optimistic-concurrency token), and a
`source_link` recording prefill provenance. Every row update is audited with a
field diff in the relational `TrackerRowChange` table so the row-history drawer
(W-MON-01-010, FR-W-060) can render who/when/what.

Geo/project/community references are string-ref FKs to projects (layer-legal, no
model import — W-BE-001), mirroring workflow.Submission.
"""

from django.conf import settings
from django.db import models

from common.mixins import ModelMixin
from common.validators import validate_ng_phone_number

from .enums import ActivitySource, AttendanceSource, ExtractPageState, ExtractState, TrackerKind


class ImplementationTracker(ModelMixin):
    """MON-01 — one living Implementation Plan Tracker per community. Rows seed
    from the community's approved MOB-08 Action Plan (W-MON-002) and evolve
    through implementation via row-scoped updates (web PATCH + mobile deltas)."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="implementation_trackers")
    organization_name = models.CharField(max_length=255, blank=True)
    activity_location = models.CharField(max_length=255, blank=True)
    rows = models.JSONField(default=list, blank=True)

    class Meta:
        # One living tracker per community (the "one grid per community" plan precedent).
        constraints = [models.UniqueConstraint(fields=["community"], name="uniq_implementation_tracker_community")]
        indexes = [models.Index(fields=["community"])]


class TransitionTracker(ModelMixin):
    """MON-03 — one living Program Transition Tracker per community. Rows seed
    from the community's approved MOB-18 Transition Road Map (W-MON-003) and a
    'sync rows' action pulls roadmap activities not yet tracked. Web-only."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="transition_trackers")
    organization_name = models.CharField(max_length=255, blank=True)
    rows = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["community"], name="uniq_transition_tracker_community")]
        indexes = [models.Index(fields=["community"])]


class SupervisionVisit(ModelMixin):
    """MON-02 — Monitoring & Supervision Checklist. Per mapped community per
    project: 13 fixed focus areas each assessed Done/Not done/N-A with
    observations and follow-up actions (W-MON-02). One-shot (not a living
    document): web direct create or mobile materialization; the reviewed-by
    block is filled by a reviewer as an audited action (FR-W-061)."""

    community = models.ForeignKey("projects.Community", on_delete=models.CASCADE, related_name="supervision_visits")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="supervision_visits")
    organization_name = models.CharField(max_length=255, blank=True)
    visit_date = models.DateField(null=True, blank=True)
    supervisors = models.CharField(max_length=500, blank=True)
    # [{area, status, observations, follow_up_action}] over the fixed 13 areas.
    focus_areas = models.JSONField(default=list, blank=True)
    general_comments = models.TextField(blank=True)
    prepared_by = models.JSONField(default=dict, blank=True)  # {name, designation}
    reviewed_by = models.JSONField(default=dict, blank=True)  # {name, designation, date}
    # Idempotency anchor when materialized from a mobile submission (MON-02 mobile path).
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        indexes = [models.Index(fields=["community", "visit_date"])]


class AttendanceSession(ModelMixin):
    """MON-04 — an attendance session header (activity, location, dates). Rows
    are relational (AttendanceRow) so they can be queried for dedup, MOV evidence
    links, and Reporting's GESI/payment prefill. `source` records the capture
    path; `extract` links the AI Tier-B paper pipeline (reserved, phase 23)."""

    community = models.ForeignKey("projects.Community", on_delete=models.SET_NULL, null=True, blank=True, related_name="attendance_sessions")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="attendance_sessions")
    activity_title = models.CharField(max_length=255)
    activity_location = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    # Which activity this session is *for* (W-MON-04-040). `activity_row_id` is the
    # MON-01 or MON-03 tracker row's `row_id`, held as a soft UUID because tracker
    # rows live inside a JSONB array and have no table of their own to point at —
    # the same reason MOB-08's plan rows are referenced by id everywhere else.
    activity_source = models.CharField(max_length=32, choices=ActivitySource.choices, default=ActivitySource.UNPLANNED, db_index=True)
    activity_row_id = models.UUIDField(null=True, blank=True, db_index=True)
    source = models.CharField(max_length=20, choices=AttendanceSource.choices, default=AttendanceSource.WEB)
    # The AttendanceExtract this session was committed from (Tier B), or null for the
    # two digital paths. Kept as the soft UUID phase 17 reserved rather than promoted
    # to an FK: AttendanceExtract already points *here* (`committed_session`), and a
    # second FK back would be a cycle for no gain.
    extract_id = models.UUIDField(null=True, blank=True)
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        indexes = [
            models.Index(fields=["community", "created_at"]),
            models.Index(fields=["project"]),
            # The anchored lookup REP-05's facts and REP-03's payee matching both run.
            models.Index(fields=["activity_source", "activity_row_id"]),
        ]


class AttendanceRow(ModelMixin):
    """One attendee on a session (MON-04). Relational for dedup + evidence + GESI."""

    session = models.ForeignKey(AttendanceSession, on_delete=models.CASCADE, related_name="attendees")
    full_name = models.CharField(max_length=255)
    sex = models.CharField(max_length=64, blank=True)  # option code from the `sex` list (refdata.OPTION_CODE_MAX_LENGTH)
    special_need = models.BooleanField(default=False)
    location_community = models.CharField(max_length=255, blank=True)
    organization = models.CharField(max_length=255, blank=True)
    designation = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True, validators=[validate_ng_phone_number])
    email = models.EmailField(blank=True)
    signature_present = models.BooleanField(default=False)
    # Normalized name+phone for the in-session duplicate assist (W-MON-04-030).
    dedup_key = models.CharField(max_length=300, blank=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["session", "dedup_key"])]


class AttendanceExtract(ModelMixin):
    """MON-04 path (c) — one photographed attendance sheet on its way to becoming a
    session (W-MON04-100, SAD §13, P-ADR-007).

    The row exists so the *model's* output and the *committed* record are separate
    things. A transcription lives here with its per-cell confidences, its validator
    flags, and the reviewer's visits; only when the reviewer has been through the
    sheet does a normal AttendanceSession appear, and the diff between what the model
    read and what was committed stays on this row forever. That diff is the honest
    answer to "how good is this feature", and it is the only place it can be measured.

    Nothing here is queryable programme data: dashboards, exports and prefill read
    AttendanceSession, which this produces. A rejected extract produces nothing at
    all — it is a request to re-photograph, kept with its reason.

    Since phase 41 an extract is a **bundle of pages** (`AttendanceExtractPage`), not
    one photograph. A CoMM-R register runs to continuation sheets — the Dambam payment
    bundle that prompted this is sixteen of them for one activity — and sixteen extracts
    would have meant sixteen sessions for one two-day deployment, a `session_count` of
    16 in REP-05, sixteen rosters, and a duplicate-attendee check that never once looked
    across a page break. One bundle, one review, one session.
    """

    community = models.ForeignKey("projects.Community", on_delete=models.SET_NULL, null=True, blank=True, related_name="attendance_extracts")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="attendance_extracts")

    # The session header the reviewer supplies at upload: a photographed sheet's own
    # header is prose in a dozen handwritings, and asking the model for it would add
    # transcription risk to fields the uploader already knows.
    activity_title = models.CharField(max_length=255)
    activity_location = models.CharField(max_length=255, blank=True)
    activity_start = models.DateField(null=True, blank=True)
    activity_end = models.DateField(null=True, blank=True)
    # Carried from upload to commit so a digitized sheet anchors exactly like a typed
    # one: the person who photographed the page knows which activity it was for, and
    # asking a reviewer to guess weeks later would be inventing the answer.
    activity_source = models.CharField(max_length=32, choices=ActivitySource.choices, default=ActivitySource.UNPLANNED)
    activity_row_id = models.UUIDField(null=True, blank=True)

    state = models.CharField(max_length=20, choices=ExtractState.choices, default=ExtractState.UPLOADED, db_index=True)

    # [{row_id, page, page_number, index, cells: {col: {value, confidence, extracted, edited}}, visited_at}] —
    # `extracted` is the model's original value, kept beside the current one so the
    # commit diff is computable after any number of edits. Ordered by
    # `(page_number, index)` — the bundle read front to back.
    cells = models.JSONField(default=list, blank=True)
    # {stated_total: {value, confidence}} — the sheet's own total, which the row-count
    # validator checks the transcription against.
    header = models.JSONField(default=dict, blank=True)
    # [{id, code, severity, row_index, column, message, visited_at}] — validator flags
    # and low-confidence highlights, in one list because the reviewer treats them the
    # same way: something to look at before committing.
    flags = models.JSONField(default=list, blank=True)

    # Provenance (P-QA-7): which model read the bundle, under which prompt version.
    # Pinned at extraction time, never re-read from settings — a session committed last
    # month must keep naming the model that read it. Since phase 41 the per-page job is
    # on `AttendanceExtractPage`; these hold the bundle's summary, which is the same
    # model and prompt for every page of one digitize.
    model_tag = models.CharField(max_length=128, blank=True)
    prompt_version = models.CharField(max_length=128, blank=True)
    job_id = models.UUIDField(null=True, blank=True)  # soft ref to ai_gateway.AIDraftJob — page 1's, kept for pre-41 rows
    preprocessing = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=500, blank=True)

    # {user, user_name, at} — who took responsibility for the sheet, as data (the
    # sign-off pattern used across REP-07 and MOB-13).
    reviewed_by = models.JSONField(default=dict, blank=True)
    # {rows_extracted, rows_committed, cells_edited, changes: [{row, column, from, to}]}
    commit_diff = models.JSONField(default=dict, blank=True)
    committed_session = models.OneToOneField(AttendanceSession, on_delete=models.SET_NULL, null=True, blank=True, related_name="extract")
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["community", "state"]), models.Index(fields=["state", "created_at"])]

    def __str__(self) -> str:
        return f"Attendance extract {self.activity_title} — {self.state}"


class AttendanceExtractPage(ModelMixin):
    """One photographed page of an attendance bundle (phase 41).

    The page is a row rather than an entry in a JSONB list because it is the unit of
    *work*: it has a vision job of its own, a state of its own, and it is what gets
    re-photographed when a thumb covers a corner. Fifteen good transcriptions must not
    be the price of one bad photograph, and that is only true if the page can fail,
    be replaced and be re-read on its own.

    Its rows live on the parent's `cells`, keyed back by `page`. Two reasons: the
    reviewer reads a bundle as one continuous grid — the serial numbers run 1 → 160
    across the paper and the review should too — and the validators that matter most
    here span pages (the same payee on sheet 3 and sheet 11, a serial-number gap where
    a page went missing). Rows split per page could not see either.
    """

    extract = models.ForeignKey(AttendanceExtract, on_delete=models.CASCADE, related_name="pages")
    # 1-based, and the **bundle's** order rather than the paper's. The Dambam sheets
    # carry handwritten corner numbers that do not match the order they were scanned
    # in — page 16 of that PDF is marked "9" — so what the paper says in its corner is
    # not read and not trusted.
    page_number = models.PositiveIntegerField(default=1)
    # Soft reference to the media_svc object (P-ADR-008 — the image is never copied
    # into this table, only signed for on demand).
    source_image_id = models.UUIDField()
    state = models.CharField(max_length=20, choices=ExtractPageState.choices, default=ExtractPageState.UPLOADED, db_index=True)

    # Per-page provenance (P-QA-7). A bundle digitized once carries the same model and
    # prompt on every page, but a page re-read after being re-photographed may not —
    # and then "which model read row 137" has a page to answer from.
    job_id = models.UUIDField(null=True, blank=True)  # soft ref to ai_gateway.AIDraftJob
    model_tag = models.CharField(max_length=128, blank=True)
    prompt_version = models.CharField(max_length=128, blank=True)
    preprocessing = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["page_number", "created_at"]
        constraints = [models.UniqueConstraint(fields=["extract", "page_number"], name="uniq_attendance_extract_page_number")]

    def __str__(self) -> str:
        return f"page {self.page_number} of attendance extract {self.extract_id}"


class DisseminationChecklist(ModelMixin):
    """MON-05 — Program Dissemination Checklist. Web-only living checklist whose
    display view doubles as the editor (W-MON-05-010). Org-scoped; an optional
    project anchor scopes it when set."""

    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="dissemination_checklists")
    organization_name = models.CharField(max_length=255, blank=True)
    rows = models.JSONField(default=list, blank=True)

    class Meta:
        indexes = [models.Index(fields=["project"])]


class TallySheet(ModelMixin):
    """REP-07 — the house-to-house OPV tally for ONE DIP day (W-REP-007, closes
    the W-MOB13-040 seam). Mobile-captured; rows exist **only** once the carrying
    submission is approved (the materializer is the sole writer), so every row in
    this table is review-gated by construction and safe to aggregate (§7.5).

    `dip_day` is a real FK by string reference to the plan-target row this
    execution ran against (layer-legal — no model import, W-BE-001) and PROTECTs
    the plan from deletion once executed. There is deliberately no DB uniqueness
    on `dip_day`: approval happens inside the review transaction and must never
    raise IntegrityError because a second device also tallied that day — the
    campaign aggregates and the plan-vs-actual panel sum whatever approved
    tallies exist for the day.
    """

    dip_day = models.ForeignKey("mobilization.DIPDayPlan", on_delete=models.PROTECT, related_name="tally_sheets")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="tally_sheets")
    implementation_date = models.DateField(null=True, blank=True)
    # {state, lga, ward, settlement, team_code, vaccinator_names, recorder_name,
    #  first_household_landmark, last_household_landmark} — prefilled from the DIP.
    identifiers = models.JSONField(default=dict, blank=True)
    # The document version the capture was made under (P-QA-5): 1 = two counters per
    # household and the end-of-day groups; 2 (phase 47) = the door-side card below.
    form_version = models.PositiveSmallIntegerField(default=1)
    # Denormalized from the DIP day on materialization so the tally report filters and
    # groups without walking the plan: the team, and the field user the day belonged
    # to (`DIPDayPlan.owner`, else whoever captured the tally).
    team_code = models.CharField(max_length=64, blank=True, db_index=True)
    field_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # Counter sequence, one entry per household: {n, children_u5, children_immunized}
    # and, from v2, {zero_dose_0_11, zero_dose_12_59, children_absent,
    # children_noncompliant, head_name, location_street, absent_reason_code,
    # noncompliance_reason_code, reason_other}.
    households = models.JSONField(default=list, blank=True)
    # v1: {streets, parks, schools, water_points, social_events} as captured.
    # v2: {site_type: children_immunized} DERIVED from `out_of_house_sites` on approval,
    # so every reader that sums this dict is unchanged across versions.
    out_of_house = models.JSONField(default=dict, blank=True)
    # v2: [{n, site_type, children_immunized}] — one card per site visited.
    out_of_house_sites = models.JSONField(default=list, blank=True)
    # v1 as captured; v2 derived from the household cards' zero-dose steppers.
    zero_dose = models.JSONField(default=dict, blank=True)  # {months_0_11, months_12_59}
    # v2: [{household_number, revisited, revisit_date, children_immunized_on_revisit,
    #       children_not_immunized, who_intervened_code, who_intervened}] — same-day revisits.
    revisits = models.JSONField(default=list, blank=True)
    surveillance = models.JSONField(default=dict, blank=True)  # {afp_cases_seen, guinea_worm_seen}
    # [{vaccine, vials_received, vials_used, vials_returned}] over `vaccine_types`.
    vaccine_accountability = models.JSONField(default=list, blank=True)
    # [{household_at_meet, household_at_leave, supervisor_name, time}]
    supervisor_visits = models.JSONField(default=list, blank=True)
    # {identified, revisited_resolved, pending, computed: {…}, edited: bool} —
    # deterministic values are computed from the day's approved REP-06 records and
    # RETAINED under `computed` even when a reviewer overrides the headline numbers.
    revisit_summary = models.JSONField(default=dict, blank=True)
    # [{role, user, user_name, at}] — review-time sign-offs, never images.
    sign_offs = models.JSONField(default=list, blank=True)
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["-implementation_date", "-created_at"]
        indexes = [models.Index(fields=["dip_day"]), models.Index(fields=["project", "implementation_date"]), models.Index(fields=["field_user", "implementation_date"])]

    def __str__(self) -> str:
        return f"Tally {self.implementation_date} <day {self.dip_day_id}>"


class NonComplianceRecord(ModelMixin):
    """REP-06 — non-compliance / child-absent households for one DIP day, with
    the revisit outcome per household (M-REP-003). Same review-gated materializer
    discipline as TallySheet; `rows[].reason_code` carries a
    `noncompliance_reason_codes` item code (placeholder list, editable in
    Reference Data without redeploy — ADD-REP Open Item 1)."""

    dip_day = models.ForeignKey("mobilization.DIPDayPlan", on_delete=models.PROTECT, related_name="noncompliance_records")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="noncompliance_records")
    implementation_date = models.DateField(null=True, blank=True)
    # [{settlement, household_number, head_name, location_street, children_absent_count,
    #   children_noncompliant_count, reason_code, reason_other, revisited, revisit_date,
    #   children_immunized_on_revisit, children_not_immunized, who_intervened}]
    rows = models.JSONField(default=list, blank=True)
    source_submission_id = models.UUIDField(null=True, blank=True, unique=True)
    # Phase 47: set when this record was DERIVED from a v2 tally's household cards
    # (children missed at the door + the same-day revisits) rather than filed through
    # the REP-06 revisit tool. Both kinds are merged household-by-household in the
    # day's revisit summary, so a next-day REP-06 revisit of the same household never
    # counts it twice.
    tally = models.ForeignKey("TallySheet", on_delete=models.SET_NULL, null=True, blank=True, related_name="derived_noncompliance")

    class Meta:
        ordering = ["-implementation_date", "-created_at"]
        indexes = [models.Index(fields=["dip_day"]), models.Index(fields=["project", "implementation_date"])]

    def __str__(self) -> str:
        return f"Non-compliance {self.implementation_date} <day {self.dip_day_id}>"


class TrackerRowChange(ModelMixin):
    """Append-only row-update history (W-MON-001): who/when/what per row edit.

    The tracker is referenced softly by (kind, id) rather than an FK, so one
    table serves every living tracker (implementation, dissemination, and the
    phase-17 transition tracker) without contenttypes."""

    tracker_kind = models.CharField(max_length=32, choices=TrackerKind.choices)
    tracker_id = models.UUIDField()
    row_id = models.UUIDField()
    row_version = models.PositiveIntegerField()  # the version this change PRODUCED
    diff = models.JSONField(default=dict, blank=True)  # {field: {"from": x, "to": y}}
    source = models.CharField(max_length=16, default="web")  # web | sync

    class Meta:
        indexes = [models.Index(fields=["tracker_kind", "tracker_id", "row_id", "created_at"])]
