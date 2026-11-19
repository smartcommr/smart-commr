"""TextChoices + shared constants for monitoring. Never inline string constants in models."""

from django.db import models


class TrackerKind(models.TextChoices):
    """The living-tracker tools (W-MON-001).

    MON-01 and MON-03 both reach mobile as row deltas — one behaviour class, one
    implementation, parameterised by kind on both sides of the wire. MON-05
    (dissemination) is web-only: a headquarters instrument, not field work.

    The kind is never a discriminator *inside* a payload or an inbox array. Each
    tracker gets its own `tool_code` (`ROW_UPDATE_TOOLS`) and its own inbox key, because
    a handset shipped before a kind existed switches on neither and must not be handed a
    second meaning for a key it already reads (sync contract §7.8, §7.11).
    """

    IMPLEMENTATION = "implementation", "Implementation Plan Tracker"  # MON-01
    TRANSITION = "transition", "Program Transition Tracker"  # MON-03
    DISSEMINATION = "dissemination", "Program Dissemination Checklist"  # MON-05


class ActivitySource(models.TextChoices):
    """Where the activity a record is *about* comes from (MON-04, REP-03, REP-05).

    The three codes are exactly the `report_activity_source` option list's, because
    the phone renders that list and the server stores what it sends. REP-05 reached
    this vocabulary first, as `TemplateSpec.scope_any_of`; MON-04 and REP-03 store it
    as a column because an attendance session and a payment sheet are records about
    one activity rather than documents scoped to one.

    `unplanned` is the default and the backfill: every session captured before the
    anchor existed was about an activity nobody had planned, as far as the data can
    honestly say.
    """

    ACTION_PLAN = "action_plan", "Action Plan"
    TRANSITION_ROADMAP = "transition_roadmap", "Transition Road Map"
    UNPLANNED = "unplanned", "Unplanned activity"


# The two codes that name a plan row, so `activity_row_id` is required. Kept beside
# the enum rather than derived, so a fourth source added later has to decide.
PLANNED_ACTIVITY_SOURCES: tuple[str, ...] = (ActivitySource.ACTION_PLAN, ActivitySource.TRANSITION_ROADMAP)

# The option list the handset renders the choice from (refdata seed). Named here so
# the form-schema builder and the enum cannot drift apart silently.
ACTIVITY_SOURCE_OPTION_LIST = "report_activity_source"


class AttendanceSource(models.TextChoices):
    """How an attendance session was captured (MON-04). All three paths produce the
    same session and the same rows; `source` is provenance, never a quality grade —
    nothing downstream filters on it (W-MON04-100)."""

    WEB = "web", "Web direct entry"
    MOBILE = "mobile", "Mobile venue capture"
    PAPER_EXTRACTION = "paper_extraction", "Paper sheet digitization"


class ExtractState(models.TextChoices):
    """AttendanceExtract lifecycle (SAD §13, P-ADR-007).

    `ready_for_review` is not "ready to commit": the review is mandatory and the
    commit is server-locked until the reviewer has been through the sheet. The two
    terminal states are both useful records — a committed extract is the provenance of
    a session, and a rejected one is the reason somebody was asked to re-photograph.
    """

    UPLOADED = "uploaded", "Uploaded"
    EXTRACTING = "extracting", "Extracting"
    READY_FOR_REVIEW = "ready_for_review", "Ready for review"
    COMMITTED = "committed", "Committed"
    REJECTED = "rejected", "Rejected"
    FAILED = "failed", "Extraction failed"


class ExtractPageState(models.TextChoices):
    """One page of a photographed bundle (phase 41).

    A page carries its own state because a 16-page register fails a page at a time: a
    thumb over the corner of page 7 must not cost the fifteen transcriptions beside it.
    So the page is what gets re-photographed and re-read, and the extract's own state
    is a summary of its pages — `extracting` while any page is still out, and
    `ready_for_review` when every one of them has landed or given up.
    """

    UPLOADED = "uploaded", "Uploaded"
    EXTRACTING = "extracting", "Extracting"
    EXTRACTED = "extracted", "Read"
    FAILED = "failed", "Extraction failed"


class ExtractFlagCode(models.TextChoices):
    """Why a cell or a sheet is flagged for the reviewer's attention.

    The first three are **deterministic validators** — they bracket the model with
    rules it cannot satisfy by being confident (SAD §13.3: the 10-digit phone on the
    prototype's row 9 was transcribed correctly; the source itself was invalid). The
    fourth is a confidence highlight, which aids the eye and gates nothing.
    """

    ROW_COUNT_MISMATCH = "ROW_COUNT_MISMATCH", "Transcribed rows differ from the sheet's stated total"
    INVALID_NG_PHONE = "INVALID_NG_PHONE", "Not an 11-digit Nigerian phone number"
    DUPLICATE_IN_SESSION = "DUPLICATE_IN_SESSION", "Same name and phone as another row on this sheet"
    MISSING_REQUIRED = "MISSING_REQUIRED", "Required cell is empty or was unreadable"
    LOW_CONFIDENCE = "LOW_CONFIDENCE", "The model was unsure of these characters"
    # Phase 41's two, and they are deterministic in the strongest sense available on a
    # paper bundle: the serial numbers on continuation sheets run unbroken, so a gap or
    # a repeat in them is arithmetic evidence of a page missing, shot twice, or read
    # short. On the real Dambam form — which prints no totals at all — this is the only
    # completeness check there is.
    PAGE_SEQUENCE_GAP = "PAGE_SEQUENCE_GAP", "The serial numbers do not run on from the previous page"
    ROW_SEQUENCE_GAP = "ROW_SEQUENCE_GAP", "The serial numbers skip or repeat within a page"


# The Tier-B extraction contract for MON-04 (columns the sheet's table carries, plus
# the header total the row-count validator needs). Keys are the AttendanceRow field
# names — bar `s_no`, which belongs to the page rather than the attendee and is dropped
# at commit — so committing is a copy rather than a mapping. The semantics live here,
# in monitoring, and never reach the gateway (SAD §5.5).
ATTENDANCE_EXTRACT_COLUMNS: tuple[dict, ...] = (
    # `s_no` is not an attendee field — it is the sheet's own serial number, read so
    # the bundle's completeness can be checked (phase 41) and dropped at commit.
    {"key": "s_no", "label": "S/No", "type": "number", "hint": "The serial number printed in the first column, as written."},
    {"key": "full_name", "label": "Name", "type": "text"},
    {"key": "sex", "label": "Sex", "type": "text", "hint": "Copy as written, e.g. M, F, Male, Female."},
    {"key": "location_community", "label": "Location / community", "type": "text"},
    {"key": "organization", "label": "Organization", "type": "text"},
    {"key": "designation", "label": "Designation", "type": "text"},
    {"key": "phone", "label": "Phone number", "type": "text", "hint": "Digits exactly as written. Never add or drop a digit."},
    {"key": "email", "label": "Email", "type": "text"},
    {"key": "special_need", "label": "Special need", "type": "boolean"},
    {"key": "signature_present", "label": "Signature", "type": "boolean", "hint": "True when the signature cell carries any mark."},
)

ATTENDANCE_EXTRACT_HEADER_FIELDS: tuple[dict, ...] = (
    {"key": "stated_total", "label": "Total attendees written on the sheet", "type": "number"},
)

# Cells the reviewer must end up with a value in — a session row without a name is
# not an attendee. Kept short: everything else on a CoMM-R attendance sheet is
# legitimately blank on real pages.
ATTENDANCE_EXTRACT_REQUIRED: tuple[str, ...] = ("full_name",)

# Below this, the cell is highlighted. **A threshold highlights; it never gates.**
# The prototype's misread name carried 0.88 (SAD §13.3), so no threshold could have
# caught it — which is why the commit lock is a full-sheet review and not a score.
LOW_CONFIDENCE_THRESHOLD = 0.75


class TrackerRowStatus(models.TextChoices):
    """Row lifecycle status, shared with the `plan_activity_status` option list
    (Planned/Ongoing/Completed) so mobile and web agree on codes."""

    PLANNED = "planned", "Planned"
    ONGOING = "ongoing", "Ongoing"
    COMPLETED = "completed", "Completed"


# Sync/workflow reason codes for auto-applied row deltas (W-MON-001, M-MON01-030).
# The delta rides POST /sync/batch; a clean apply auto-approves the carrier
# submission (live documents never queue for review), a stale row_version rejects
# it so the device shows the refreshed row and re-applies.
REASON_AUTO_APPLIED_ROW_DELTA = "AUTO_APPLIED_ROW_DELTA"
REASON_STALE_ROW_VERSION = "STALE_ROW_VERSION"

# Editable row columns per tracker kind. A row patch (web PATCH or mobile delta)
# may touch only these keys; unknown keys are ignored. row_id/row_version/
# source_link are structural and never editable.
EDITABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    TrackerKind.IMPLEMENTATION: (
        "activity",
        "activity_description",
        "objective",
        "start_date",
        "end_date",
        "status",
        "frequency_of_reporting",
        "mov",
        "responsible",
        "comments",
    ),
    TrackerKind.TRANSITION: (
        "activity",
        "activity_date",
        "status",
        "follow_up_action",
        "responsible",
        "timeline",
    ),
    TrackerKind.DISSEMINATION: (
        "dissemination_activity",
        "priority",
        "responsible",
        "timeline",
        "target_audience",
        "communication_method",
        "mov",
        "status",
        "comment",
    ),
}

# Which editable columns hold an option **code**, and which list owns it (W-SYS-013).
#
# The tracker grids are JSONB with no render block to derive a binding from, so the
# binding is declared — the same reason `mobilization.plan_schemas.PLAN_OPTION_LISTS`
# exists, and deliberately not by giving `mon01_row_update` sections it must never have
# (it is `mode: "system"`; a document that claims to render a form it may not render is
# worse than a declared table).
#
# The rule for what belongs here: **a column is bound iff every door that writes it
# already writes codes from that list.** `status` on all three kinds and `priority` on
# the dissemination checklist are pickers on the web (`TrackerGrid.tsx`,
# `DisseminationPage.tsx`); every other editable column is a text or date input.
#
# `communication_method` and `target_audience` are deliberately absent even though a
# `communication_channels` list exists: the web offers free text there and rows already
# store prose ("Radio", "Town crier"). Binding them would refuse the next edit of a row
# typed before the binding existed — the regression phase 30 nearly shipped with the
# plan grids and had to paper over with nine retired items.
TRACKER_OPTION_LISTS: dict[str, dict[str, str]] = {
    TrackerKind.IMPLEMENTATION: {"status": "plan_activity_status"},
    TrackerKind.TRANSITION: {"status": "plan_activity_status"},
    TrackerKind.DISSEMINATION: {"status": "plan_activity_status", "priority": "priority_level"},
}

# MON-02 — the 13 fixed supervision focus areas (W-MON-02, seeded as the
# `supervision_focus_areas` option list). Codes are the fixed-grid invariant;
# labels here are the display default (relabelable via reference data).
SUPERVISION_FOCUS_AREAS: tuple[tuple[str, str], ...] = (
    ("community_mobilization_process", "Community Mobilization Process"),
    ("adherence_to_workplan_schedule", "Adherence to workplan/Schedule"),
    ("participation_of_target_groups", "Participation of target groups (women, youth, etc.)"),
    ("stakeholder_engagement_and_coordination", "Stakeholder engagement & coordination"),
    ("communication_and_messaging_accuracy", "Communication & messaging accuracy"),
    ("visibility_branding_of_project", "Visibility/branding of project"),
    ("timeliness_of_activity_implementation", "Timeliness of activity implementation"),
    ("resource_use_and_availability", "Resource use and availability"),
    ("challenges_encountered", "Challenges encountered"),
    ("mitigations", "Mitigations"),
    ("community_feedback_captured", "Community feedback captured"),
    ("safeguarding_do_no_harm_compliance", "Safeguarding/Do No Harm compliance"),
    ("documentation_and_reporting", "Documentation and reporting (attendance, photos)"),
)


class SupervisionStatus(models.TextChoices):
    """MON-02 per-area assessment, shared with the `supervision_status` option list."""

    DONE = "done", "Done"
    NOT_DONE = "not_done", "Not done"
    NOT_APPLICABLE = "not_applicable", "Not applicable"


class TallySignOffRole(models.TextChoices):
    """REP-07 tally sign-offs (ADD-REP §REP-07 `sign_offs`). Recorded as review
    actions on approval — data (role, user, timestamp), never images, exactly
    like the MOB-13 DIP sign-off pattern."""

    TEAM_SUPERVISOR = "team_supervisor", "Team Supervisor"
    VWS = "vws", "Volunteer Ward Supervisor"
    WFP = "wfp", "Ward Focal Person"
    SETTLEMENT_HEAD = "settlement_head", "Settlement Head"


class PeriodType(models.TextChoices):
    """Aggregation granularity for the campaign aggregate seam (phase 24).

    The values are DHIS2's period identifiers, because the one consumer that asks
    for aggregates by period is the DHIS2 middleware and re-deriving the format on
    its side would be a second place to get it wrong (ADD-REP §6). This stays in
    `monitoring` — the module that owns the tally rows — so `integration` reads it
    downward like every other public seam.
    """

    DAILY = "daily", "Daily (yyyyMMdd)"
    WEEKLY = "weekly", "Weekly (yyyyWn)"
    MONTHLY = "monthly", "Monthly (yyyyMM)"


# Vaccine codes the REP-07 accountability block reports on — the `vaccine_types`
# option list (is_system, relabel-only, so the codes are stable enough to pin in
# the JSON Schema enum). Display labels live in crosschecks.VACCINE_LABELS.
VACCINE_CODES: tuple[str, ...] = ("nopv2", "bopv")


# Sync tool_codes (D2 additive extensions — new codes ride the existing batch push).
MON01_ROW_UPDATE_TOOL = "mon01_row_update"  # MON-01 living-tracker row deltas
MON03_ROW_UPDATE_TOOL = "mon03_row_update"  # MON-03 living-tracker row deltas

#: Which tool_code carries a row delta for which tracker kind.
#:
#: A separate code per kind rather than a `kind` inside one payload: the handler has
#: to know which model a bare `tracker` uuid belongs to before it can look it up, and
#: a device that switches on a tool_code it already knows must not be handed a second
#: meaning for it (sync contract §7.8's rule about widening an enum a client reads).
ROW_UPDATE_TOOLS: dict[str, str] = {
    TrackerKind.IMPLEMENTATION: MON01_ROW_UPDATE_TOOL,
    TrackerKind.TRANSITION: MON03_ROW_UPDATE_TOOL,
}
MON02_SUPERVISION_TOOL = "mon02_supervision"  # MON-02 one-shot visit capture
MON04_ATTENDANCE_TOOL = "mon04_attendance"  # MON-04 one-shot attendance capture
REP07_TALLY_TOOL = "rep07_tally"  # REP-07 house-to-house tally (per DIP day)
REP06_NONCOMPLIANCE_TOOL = "rep06_noncompliance"  # REP-06 non-compliance / child-absent redo

# Audit entity_type per tracker kind (the model each kind's rows live on).
ENTITY_TYPE: dict[str, str] = {
    TrackerKind.IMPLEMENTATION: "monitoring.ImplementationTracker",
    TrackerKind.TRANSITION: "monitoring.TransitionTracker",
    TrackerKind.DISSEMINATION: "monitoring.DisseminationChecklist",
}


class IndicatorFact(models.TextChoices):
    """Approved facts monitoring contributes to the CoMM-R indicator framework
    (phase 58). Indicator codes live in `reporting.indicators`."""

    COMMUNITY_MEETING = "community_meeting", "Community meeting held (MON-04)"
    ACTIVITY_TRACKED = "activity_tracked", "Activity tracked (MON-01)"
    ACTIVITY_COMPLETED = "activity_completed", "Activity completed (MON-01)"
    SUPERVISION_VISIT = "supervision_visit", "Supervision visit (MON-02)"
    # Campaign execution (phase 61) — REP-07 tallies and the merged REP-06 households.
    CHILDREN_IMMUNIZED = "children_immunized", "Children immunized (REP-07; in house / out of house)"
    CHILDREN_NONCOMPLIANT = "children_noncompliant", "Non-compliant children (REP-06)"
    CHILDREN_ABSENT = "children_absent", "Absent children identified and recorded (REP-06)"
    CHILDREN_ABSENT_RESOLVED = "children_absent_resolved", "Absent children revisited and resolved (REP-06)"
    CHILDREN_ABSENT_PENDING = "children_absent_pending", "Absent children still pending (REP-06)"
