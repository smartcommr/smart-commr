"""
Monitoring service layer — the module's public interface (W-BE-001).

Owns the living-tracker tools (W-MON-001/002): MON-01 Implementation Plan
Tracker (web grid + mobile row deltas) and MON-05 Program Dissemination Checklist
(web-only, display-view-is-editor). Rows are updated in place under optimistic
concurrency (see monitoring.rows); there is no draft/current split.

Cross-module work goes through other modules' services only — never their models
(W-BE-001): community scope/name via projects.CommunityService, MOB-08 prefill
via mobilization.PlanService, the mobile delta path via workflow's generic
register_delta_handler hook. `monitoring` sits above `mobilization` and below
`syncapi | reporting`, which read this module's inbox/dashboard payloads downward.
"""

import datetime as dt
import logging
from typing import Any, Optional

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from common import events
from common.db import assert_constraints
from identity.enums import Permission
from identity.services import authorize, can_see_project, project_forbidden, scope_queryset

from . import crosschecks, extracts, visit_checks
from . import rows as rowlib
from .enums import (
    ATTENDANCE_EXTRACT_COLUMNS,
    ATTENDANCE_EXTRACT_HEADER_FIELDS,
    EDITABLE_COLUMNS,
    MON01_ROW_UPDATE_TOOL,
    MON02_SUPERVISION_TOOL,
    MON03_ROW_UPDATE_TOOL,
    ROW_UPDATE_TOOLS,
    MON04_ATTENDANCE_TOOL,
    REASON_AUTO_APPLIED_ROW_DELTA,
    REP06_NONCOMPLIANCE_TOOL,
    REP07_TALLY_TOOL,
    SUPERVISION_FOCUS_AREAS,
    VACCINE_CODES,
    PLANNED_ACTIVITY_SOURCES,
    ActivitySource,
    AttendanceSource,
    ExtractFlagCode,
    ExtractPageState,
    ExtractState,
    IndicatorFact,
    PeriodType,
    SupervisionStatus,
    TallySignOffRole,
    TrackerKind,
    TrackerRowStatus,
)
from .models import (
    AttendanceExtract,
    AttendanceExtractPage,
    AttendanceRow,
    AttendanceSession,
    DisseminationChecklist,
    ImplementationTracker,
    NonComplianceRecord,
    SupervisionVisit,
    TallySheet,
    TrackerRowChange,
    TransitionTracker,
)

logger = logging.getLogger(__name__)


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _iso(value):
    """ISO string for a date/datetime; pass strings through (mobile payloads and
    direct service calls may carry raw ISO strings not yet coerced by the ORM)."""
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else value


def _community(requester, community_id) -> Optional[dict]:
    """Community payload (settlement_name, org) if it is in the caller's scope.

    `get_community` resolves by id and does **not** scope, so asking it alone was an
    existence check wearing a scope check's clothes — the substitution
    `CommunityService.in_scope`'s own docstring warns about. `in_scope` first, then
    the payload (W-SYS-002).
    """
    from projects.services import CommunityService

    if not CommunityService.in_scope(requester, community_id):
        return None
    res = CommunityService.get_community(requester, community_id)
    return res["data"] if res["success"] else None


def _org_name(requester) -> str:
    """Organization display name for the tracker header (auto-filled, MON-01/05)."""
    from organization.services import OrganizationService

    res = OrganizationService.get_profile(requester)
    return (res.get("data") or {}).get("org_name", "") if res.get("success") else ""


def _project_title(requester, project_id) -> str:
    """Project/Program title for the MON-02 visit-report header (workbook §MON-02)."""
    if not project_id:
        return ""
    from projects.services import ProjectService

    res = ProjectService.get_project(requester, project_id)
    return (res.get("data") or {}).get("name", "") if res.get("success") else ""


# --------------------------------------------------------------------------- #
# The activity anchor (W-MON-04-040) — shared by MON-04 and REP-03
# --------------------------------------------------------------------------- #
# Normalization for the two halves of an attendee/payee identity, re-exported from
# `extracts` so `reporting` can reach them through this module's public interface
# (W-BE-001 — a module's services and enums are its interface, its other files are
# not). REP-03's payee matching and MON-04's duplicate assist must agree on what a
# name is, or the same two people are the same person on one screen and not the other.
dedup_key = extracts.dedup_key
name_key = extracts.name_key
phone_key = extracts.phone_key

# Titles are compared after collapsing case and whitespace, because an unplanned
# activity is identified by nothing else: two workers typing "Community  Dialogue"
# and "community dialogue" are talking about one meeting.
title_key = extracts.name_key


def _anchor_refusal(message: str, error_code: str = "VALIDATION_ERROR", path: str = "") -> dict:
    """The refusal shape `workflow._IngestRejected` flattens into one `errors[]`
    entry — identical to `reporting.ingest._refuse`, so a device reads the same
    `{code, path, message}` whichever tool it filed."""
    return {"success": False, "message": message, "error_code": error_code, "data": {"path": path}}


def resolve_activity_anchor(requester, project_id, community_id, kind, row_id) -> tuple[Optional[dict], Optional[dict]]:
    """Validate an activity anchor, returning `(anchor, error)` — exactly one set.

    The anchor is the answer to "which activity is this record about", and it has
    three legal shapes: a MOB-08 action-plan row, a MOB-18 transition-roadmap row, or
    nothing at all (an activity nobody planned). A planned anchor is resolved through
    `MonitoringFactsService`, which scopes by community — so a row the caller cannot
    see reads as missing rather than leaking, and a row belonging to *another*
    community is refused rather than silently filed against the wrong place.

    `unplanned` never carries a row id: skip logic drops `activity_source_id` from
    the payload the moment the worker picks it (rendering contract §6), and a stray
    id arriving anyway is dropped here rather than stored as a reference to an
    activity the record does not claim.
    """
    kind = (str(kind).strip() if kind is not None else "") or ActivitySource.UNPLANNED
    row_id = str(row_id).strip() if row_id is not None else ""
    if kind not in ActivitySource.values:
        return None, _anchor_refusal(
            f"'{kind}' is not one of the activity sources this instance publishes.",
            path="activity_source_kind",
        )
    if kind not in PLANNED_ACTIVITY_SOURCES:
        return {"activity_source": kind, "activity_row_id": None}, None
    if not row_id:
        return None, _anchor_refusal(
            "Pick the plan row this activity comes from, or mark the activity as unplanned.",
            path="activity_source_id",
        )
    row = MonitoringFactsService.activity_row(requester, project_id, kind, row_id) if project_id else None
    if not row:
        return None, _anchor_refusal(
            "That plan row was not found on this project. Sync the plan and pick it again, or mark the activity as unplanned.",
            "NOT_FOUND",
            path="activity_source_id",
        )
    if community_id and str(row.get("community") or "") != str(community_id):
        # A plan row belongs to one community. Filing a session or a payment sheet
        # against a row from somewhere else would attach real attendees — and real
        # money — to an activity that happened in another place.
        return None, _anchor_refusal(
            "That plan row belongs to another community.",
            "NOT_FOUND",
            path="activity_source_id",
        )
    return {"activity_source": kind, "activity_row_id": row_id}, None


# --------------------------------------------------------------------------- #
# MON-01 — Implementation Plan Tracker (living tracker, web + mobile)
# --------------------------------------------------------------------------- #
class ImplementationTrackerService:
    KIND = TrackerKind.IMPLEMENTATION

    @staticmethod
    def _serialize(tracker: ImplementationTracker) -> dict:
        return {
            "id": str(tracker.id),
            "community": str(tracker.community_id),
            "organization_name": tracker.organization_name,
            "activity_location": tracker.activity_location,
            "rows": tracker.rows or [],
            "status_rollup": _status_rollup(tracker.rows),
            "updated_at": tracker.updated_at.isoformat() if tracker.updated_at else None,
        }

    @staticmethod
    def get(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = ImplementationTracker.objects.filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No implementation tracker for this community yet.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Implementation tracker.", "data": ImplementationTrackerService._serialize(tracker)}

    @staticmethod
    @transaction.atomic
    def create(requester, community_id, data: Optional[dict] = None, ip=None) -> dict:
        """Create the community's tracker, seeding rows from the approved MOB-08
        Action Plan (W-MON-002). Idempotent: returns the existing tracker if present."""
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        community = _community(requester, community_id)
        if community is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}

        existing = ImplementationTracker.objects.filter(community_id=community_id).first()
        if existing:
            return {"success": True, "message": "Implementation tracker already exists.", "data": ImplementationTrackerService._serialize(existing)}

        data = data or {}
        seeded = _seed_rows_from_action_plan(requester, community_id)
        tracker = ImplementationTracker.objects.create(
            community_id=community_id,
            organization_name=data.get("organization_name") or _org_name(requester),
            activity_location=data.get("activity_location", ""),
            rows=seeded,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        rowlib.record_seeded_rows(tracker, TrackerKind.IMPLEMENTATION, seeded, requester, source="plan_seed")
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="monitoring.ImplementationTracker", entity_id=tracker.id, metadata={"seeded_rows": len(seeded)}, ip=ip)
        return {"success": True, "message": "Implementation tracker created.", "http_status": 201, "data": ImplementationTrackerService._serialize(tracker)}

    @staticmethod
    @transaction.atomic
    def patch_row(requester, community_id, row_id, row_version, changes: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = ImplementationTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No implementation tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.apply_row_patch(tracker, TrackerKind.IMPLEMENTATION, row_id, row_version, changes, requester, source="web")

    @staticmethod
    @transaction.atomic
    def add_row(requester, community_id, values: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        # Scope, not just permission: without it `MANAGE_MONITORING` plus a community
        # uuid was a write over any community on the instance (W-SYS-002).
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = ImplementationTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No implementation tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.append_row(tracker, TrackerKind.IMPLEMENTATION, values, requester)

    @staticmethod
    @transaction.atomic
    def sync_rows(requester, community_id, ip=None) -> dict:
        """Seed rows for approved MOB-08 activities not yet tracked (W-MON-01-040).

        MON-01 seeded once, at tracker creation, so an activity added to the plan
        afterwards never arrived — including one a field worker captured and a
        supervisor approved (W-MOB08-040). MON-03 has had this action since phase 17;
        this is its MON-01 counterpart, matching on the plan row's stable identity
        rather than its activity text. Idempotent: a second call adds nothing.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = ImplementationTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No implementation tracker for this community yet.", "error_code": "NOT_FOUND"}

        rows, appended, adopted = _merge_plan_rows(tracker.rows, _seed_rows_from_action_plan(requester, community_id))
        if appended or adopted:
            tracker.rows = rows
            tracker.save(update_fields=["rows", "updated_at"])
            rowlib.record_seeded_rows(tracker, TrackerKind.IMPLEMENTATION, appended, requester)
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type="monitoring.ImplementationTracker",
                entity_id=tracker.id,
                metadata={"synced_rows": len(appended), "adopted_rows": adopted},
                ip=ip,
            )
        return {"success": True, "message": f"Synced {len(appended)} new action-plan activities.", "data": ImplementationTrackerService._serialize(tracker)}

    @staticmethod
    def follow_approved_plan(actor, community_id) -> dict:
        """Create or sync the tracker because its MOB-08 Action Plan was approved
        (W-MON-002, W-MON-01-040) — see `_follow_approved_plan`."""
        return _follow_approved_plan(
            actor,
            community_id,
            model=ImplementationTracker,
            kind=TrackerKind.IMPLEMENTATION,
            seed=_seed_rows_from_action_plan,
            serialize=ImplementationTrackerService._serialize,
            noun="action-plan",
        )

    @staticmethod
    def row_history(requester, community_id, row_id=None) -> dict:
        """The audited change trail for a row (FR-W-060 step 3, and the handset's
        history sheet).

        **Scope-gated, and deliberately permission-free.** It checked
        `_authenticated` only until phase 31 — an existence check where every sibling
        does a scope check, which made a community uuid plus a row uuid an
        instance-wide read of who edited what (W-SYS-002; phase 29 swept 22 of these
        and this one survived because nothing on the web called it out of scope).
        No `MANAGE_MONITORING`, though: the handset reads this, and a Field Worker
        holds no permissions at all — the same reasoning as the delta handler's, and
        the same scope `inbox_payload` filters on, so the symmetry holds in the read
        direction too.
        """
        from projects.services import CommunityService

        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not CommunityService.in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = ImplementationTracker.objects.filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No implementation tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.row_history_result(TrackerKind.IMPLEMENTATION, tracker.id, row_id)

    @staticmethod
    def inbox_payload(requester, since_ts=None, since_id: str = "", limit: Optional[int] = None) -> tuple:
        """MON-01 tracker rows in the device-user's scope — the `tracker_rows` slot."""
        return _tracker_inbox_payload(requester, model=ImplementationTracker, kind=TrackerKind.IMPLEMENTATION, since_ts=since_ts, since_id=since_id, limit=limit)


# --------------------------------------------------------------------------- #
# MON-05 — Program Dissemination Checklist (living checklist, web-only)
# --------------------------------------------------------------------------- #
class DisseminationChecklistService:
    KIND = TrackerKind.DISSEMINATION

    @staticmethod
    def _serialize(checklist: DisseminationChecklist) -> dict:
        return {
            "id": str(checklist.id),
            "project": str(checklist.project_id) if checklist.project_id else None,
            "organization_name": checklist.organization_name,
            "rows": checklist.rows or [],
            "status_rollup": _status_rollup(checklist.rows),
            "updated_at": checklist.updated_at.isoformat() if checklist.updated_at else None,
        }

    @staticmethod
    def list(requester, project_id=None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = DisseminationChecklist.objects.all()
        if project_id:
            qs = qs.filter(project_id=project_id)
        return {"success": True, "message": "Dissemination checklists.", "data": [DisseminationChecklistService._serialize(c) for c in qs.order_by("-created_at")]}

    @staticmethod
    @transaction.atomic
    def create(requester, data: Optional[dict] = None, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        data = data or {}
        # The third door. `rows` went straight to the model: no editable-column filter,
        # no `new_row`, no validation — so a client could create rows with no `row_id`
        # or `row_version`, which are then unpatchable (`find_row` never matches) and
        # unhistoried, and could carry any status or priority code. The web only ever
        # posts `rows: []`, which is why nothing had noticed.
        rows = []
        for raw in data.get("rows") or []:
            if not isinstance(raw, dict):
                continue
            columns = {k: v for k, v in raw.items() if k in EDITABLE_COLUMNS.get(TrackerKind.DISSEMINATION, ())}
            option_errors = rowlib._option_code_errors(TrackerKind.DISSEMINATION, columns, prefix="rows")
            if option_errors:
                return {"success": False, "message": option_errors[0]["message"], "error_code": "VALIDATION_ERROR", "data": {"errors": option_errors}}
            rows.append(rowlib.new_row(row_id=rowlib_uuid(), row_version=1, source_link=None, **columns))

        checklist = DisseminationChecklist.objects.create(
            project_id=data.get("project"),
            organization_name=data.get("organization_name") or _org_name(requester),
            rows=rows,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="monitoring.DisseminationChecklist", entity_id=checklist.id, metadata={}, ip=ip)
        return {"success": True, "message": "Dissemination checklist created.", "http_status": 201, "data": DisseminationChecklistService._serialize(checklist)}

    @staticmethod
    @transaction.atomic
    def patch_row(requester, checklist_id, row_id, row_version, changes: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        checklist = DisseminationChecklist.objects.select_for_update().filter(id=checklist_id).first()
        if not checklist:
            return {"success": False, "message": "Dissemination checklist not found.", "error_code": "NOT_FOUND"}
        return rowlib.apply_row_patch(checklist, TrackerKind.DISSEMINATION, row_id, row_version, changes, requester, source="web")

    @staticmethod
    @transaction.atomic
    def add_row(requester, checklist_id, values: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        checklist = DisseminationChecklist.objects.select_for_update().filter(id=checklist_id).first()
        if not checklist:
            return {"success": False, "message": "Dissemination checklist not found.", "error_code": "NOT_FOUND"}
        return rowlib.append_row(checklist, TrackerKind.DISSEMINATION, values, requester)

    @staticmethod
    def row_history(requester, checklist_id, row_id=None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        checklist = DisseminationChecklist.objects.filter(id=checklist_id).first()
        if not checklist:
            return {"success": False, "message": "Dissemination checklist not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Row history.", "data": rowlib.row_history(TrackerKind.DISSEMINATION, checklist.id, row_id)}

    @staticmethod
    @transaction.atomic
    def delete(requester, checklist_id, ip=None) -> dict:
        """Remove a checklist — the one MON-05 record with no other way out.

        A checklist is created empty and org-scoped, so the ordinary mistakes are
        creating one against the wrong project or creating a second by accident.
        Neither has a fix without this: the rows can be edited but the checklist
        itself could only accumulate.

        A hard delete rather than a deactivate flag, because the reasons that make
        reference data deactivate-only do not apply — nothing references a
        checklist, it is not review-gated, and it feeds no aggregate. What is kept
        is the trail: `TrackerRowChange` holds who changed which row and when, keyed
        on the checklist's id as a soft reference, and it is deliberately left
        standing. The record that work happened outlives the container it happened
        in, and the DELETE audit event names the checklist so the rows can still be
        read back to it.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        checklist = DisseminationChecklist.objects.filter(id=checklist_id).first()
        if not checklist:
            return {"success": False, "message": "Dissemination checklist not found.", "error_code": "NOT_FOUND"}
        checklist_id_val, row_count = checklist.id, len(checklist.rows or [])
        checklist.delete()
        AuditService.record(
            actor=requester,
            verb=AuditVerb.DELETE,
            entity_type="monitoring.DisseminationChecklist",
            entity_id=checklist_id_val,
            metadata={"rows": row_count},
            ip=ip,
        )
        return {"success": True, "message": "Dissemination checklist deleted.", "data": None}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _status_rollup(rows, order=None) -> dict:
    """Count rows per status code — **every** code, not a fixed triple (W-SYS-013).

    It used to seed three counters from `TrackerRowStatus` and do `if status in counts`,
    which meant a status an admin added was accepted by every write door and then
    silently dropped here: the chips on the community hub added up to fewer rows than
    the tracker held, and nothing said so. `plan_activity_status` is an editable list,
    so that was a matter of time.

    Order comes from the option list, so the chips read in the admin's order rather
    than alphabetically. A code held by a row but no longer offered is appended — a
    retired option must still be *counted*, or the totals lie again; it simply does not
    get a permanent 0 chip of its own. `order` is accepted so a caller looping over
    many trackers reads the vocabulary once.
    """
    from refdata.services import code_tally

    return code_tally((row.get("status") for row in rows or []), "plan_activity_status", order=order)


def _merge_plan_rows(rows: list, seeded: list) -> tuple[list, list, int]:
    """Fold freshly-read plan rows into a tracker's rows. Returns (rows, appended, adopted).

    Matching is on `source_link.plan_row_id` — the plan row's stable identity — so a
    renamed activity is recognised as the same activity instead of appearing twice.

    Rows seeded before plan rows had ids, rows a manager typed by hand, and rows
    whose plan row has since gone away all carry no *usable* `plan_row_id`. Those are
    matched **once** on normalized activity text and then *adopted*: their
    `source_link` gains the id. Merely skipping a text match (what MON-03 did) leaves
    a legacy row unlinked forever, so the first typo fix in the plan appends a
    duplicate; adoption makes the fallback tier self-liquidating.

    Adoption deliberately does **not** bump `row_version` or write a row-change
    entry: `source_link` is structural and absent from `EDITABLE_COLUMNS`, so
    bumping it would invalidate every device's cached copy of the row for a change
    no human made and no column displays.

    Text matches are consumed from a list, because two plan rows sharing an activity
    text must not both adopt the same tracker row — the second would be silently
    dropped.
    """
    rows = [dict(r) for r in (rows or [])]
    incoming = {(src.get("source_link") or {}).get("plan_row_id") for src in seeded}
    incoming.discard(None)
    incoming.discard("")

    # A tracker row counts as linked only if the id it points at is still in the
    # plan. An id that is not — because the row was deleted, or because some client
    # re-sent the grid without echoing `row_id` and the plan re-minted identity — is
    # an orphan, and an orphan is adoptable. Without this the sync would append a
    # second row for work already being tracked, which is the exact duplicate the
    # ids were introduced to prevent.
    tracked, unlinked = set(), {}
    for i, row in enumerate(rows):
        plan_row_id = (row.get("source_link") or {}).get("plan_row_id")
        if plan_row_id and plan_row_id in incoming:
            tracked.add(plan_row_id)
            continue
        key = (row.get("activity") or "").strip().lower()
        if key:
            unlinked.setdefault(key, []).append(i)

    appended, adopted = [], 0
    for src in seeded:
        plan_row_id = (src.get("source_link") or {}).get("plan_row_id")
        if plan_row_id and plan_row_id in tracked:
            continue
        candidates = unlinked.get((src.get("activity") or "").strip().lower())
        if candidates:
            i = candidates.pop(0)
            link = dict(rows[i].get("source_link") or {})
            link.setdefault("tool", (src.get("source_link") or {}).get("tool", ""))
            link.setdefault("activity", rows[i].get("activity", ""))
            link["plan_row_id"] = plan_row_id
            rows[i]["source_link"] = link
            adopted += 1
        else:
            rows.append(src)
            appended.append(src)
        if plan_row_id:
            tracked.add(plan_row_id)
    return rows, appended, adopted


def _seed_rows_from_action_plan(requester, community_id) -> list:
    """Seed MON-01 rows from the community's approved (FINAL) MOB-08 Action Plan
    (W-MON-002). Reads down via mobilization.PlanService — approved-only by
    construction (§7.5). Each seeded row keeps a `source_link` for provenance."""
    from mobilization.services import PlanService

    res = PlanService.action_plan_rows_for_tracker(requester, community_id)
    seeded = []
    for i, src in enumerate(res or []):
        seeded.append(
            rowlib.new_row(
                row_id=rowlib_uuid(),
                row_version=1,
                source_link={"tool": "mob08_action", "plan_row_id": src.get("plan_row_id", ""), "activity": src.get("activity", "")},
                activity=src.get("activity", ""),
                activity_description=src.get("activity_description", ""),
                objective=src.get("objective", ""),
                start_date=src.get("start_date", ""),
                end_date=src.get("end_date", ""),
                status=src.get("status") or TrackerRowStatus.PLANNED,
                frequency_of_reporting=src.get("frequency_of_reporting", ""),
                mov=src.get("mov", ""),
                responsible=src.get("responsible", ""),
                comments="",
            )
        )
    return seeded


def _follow_approved_plan(actor, community_id, *, model, kind: str, seed, serialize, noun: str) -> dict:
    """Create a community's living tracker, or sync it, because the plan it is seeded
    from was approved (the `plan.approved` subscriber; MON-01 ← MOB-08, MON-03 ← MOB-18).

    What the web's Create and Sync buttons do, without a manager having to press them.
    Until this, an approved plan reached nobody's handset: REP-05's "Action plan" and
    "Transition roadmap" pickers list tracker rows, and a community whose tracker was
    never created, or was not re-synced after a later approval, offered the field
    nothing to pick.

    **No `MANAGE_MONITORING` check, deliberately.** The authorized act was the
    approval — a planner's Finalize or a reviewer's approve — and the reviewer who
    approves a field activity does not hold that permission. This moves rows the
    review gate already passed from one approved document to its derived one, and it
    still reads the plan under `actor`'s scope (W-SYS-002). Idempotent: an approval
    that adds nothing new changes nothing.
    """
    if _community(actor, community_id) is None:
        return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
    seeded = seed(actor, community_id)
    created_by = actor if getattr(actor, "pk", None) else None
    entity_type = f"monitoring.{model.__name__}"
    tracker = model.objects.select_for_update().filter(community_id=community_id).first()
    if tracker is None:
        tracker = model.objects.create(community_id=community_id, organization_name=_org_name(actor), rows=seeded, created_by=created_by)
        rowlib.record_seeded_rows(tracker, kind, seeded, created_by, source="plan_seed")
        AuditService.record(actor=created_by, verb=AuditVerb.CREATE, entity_type=entity_type, entity_id=tracker.id, metadata={"seeded_rows": len(seeded), "trigger": "plan_approved"})
        return {"success": True, "message": "Tracker created.", "data": serialize(tracker)}

    rows, appended, adopted = _merge_plan_rows(tracker.rows, seeded)
    if appended or adopted:
        tracker.rows = rows
        tracker.save(update_fields=["rows", "updated_at"])
        rowlib.record_seeded_rows(tracker, kind, appended, created_by)
        AuditService.record(
            actor=created_by,
            verb=AuditVerb.UPDATE,
            entity_type=entity_type,
            entity_id=tracker.id,
            metadata={"synced_rows": len(appended), "adopted_rows": adopted, "trigger": "plan_approved"},
        )
    return {"success": True, "message": f"Synced {len(appended)} new {noun} activities.", "data": serialize(tracker)}


def rowlib_uuid() -> str:
    from common.mixins import uuid7

    return str(uuid7())


def _seed_rows_from_roadmap(requester, community_id) -> list:
    """Seed MON-03 rows from the community's approved (FINAL) MOB-18 Transition
    Road Map (W-MON-002/003), reading down via mobilization.PlanService."""
    from mobilization.services import PlanService

    seeded = []
    for src in PlanService.transition_roadmap_rows_for_tracker(requester, community_id) or []:
        seeded.append(
            rowlib.new_row(
                row_id=rowlib_uuid(),
                row_version=1,
                source_link={"tool": "mob18_transition", "plan_row_id": src.get("plan_row_id", ""), "activity": src.get("activity", "")},
                activity=src.get("activity", ""),
                activity_date=src.get("activity_date", ""),
                status=src.get("status") or TrackerRowStatus.PLANNED,
                follow_up_action=src.get("follow_up_action", ""),
                responsible=src.get("responsible", ""),
                timeline=src.get("timeline", ""),
            )
        )
    return seeded


def _normalize_focus_areas(provided: Optional[list]) -> list:
    """Return the fixed 13 focus-area rows, merging any provided status/notes.
    Keeps the fixed-grid invariant: one row per canonical area code."""
    by_code = {}
    for row in provided or []:
        code = row.get("area") or row.get("code")
        if code:
            by_code[code] = row
    out = []
    for code, label in SUPERVISION_FOCUS_AREAS:
        row = by_code.get(code, {})
        out.append(
            {
                "area": code,
                "label": label,
                "status": row.get("status", ""),
                "observations": row.get("observations", ""),
                "follow_up_action": row.get("follow_up_action", ""),
            }
        )
    return out


def _compliance_strip(focus_areas) -> dict:
    """Done / Not-done / N-A counts across the 13 areas (W-MON-02-010)."""
    counts = {SupervisionStatus.DONE: 0, SupervisionStatus.NOT_DONE: 0, SupervisionStatus.NOT_APPLICABLE: 0}
    for fa in focus_areas or []:
        status = fa.get("status")
        if status in counts:
            counts[status] += 1
    return dict(counts)


def _open_follow_ups(focus_areas) -> list:
    return [{"area": fa.get("area"), "follow_up_action": fa.get("follow_up_action")} for fa in focus_areas or [] if (fa.get("follow_up_action") or "").strip()]


def _dedup_key(full_name: str, phone: str) -> str:
    """Normalized name+phone for in-session duplicate detection (W-MON-04-030).

    One implementation, in `extracts`, shared with the Tier-B validators: a paper sheet
    and a typed grid must agree on what a duplicate is, or the two capture paths would
    flag different rows for the same reason.
    """
    return extracts.dedup_key(full_name, phone)


# --------------------------------------------------------------------------- #
# MON-03 — Program Transition Tracker (living tracker; web grid + mobile row deltas)
# --------------------------------------------------------------------------- #
class TransitionTrackerService:
    KIND = TrackerKind.TRANSITION

    @staticmethod
    def _serialize(tracker: TransitionTracker) -> dict:
        return {
            "id": str(tracker.id),
            "community": str(tracker.community_id),
            "organization_name": tracker.organization_name,
            "rows": tracker.rows or [],
            "status_rollup": _status_rollup(tracker.rows),
            "updated_at": tracker.updated_at.isoformat() if tracker.updated_at else None,
        }

    @staticmethod
    def get(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = TransitionTracker.objects.filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No transition tracker for this community yet.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Transition tracker.", "data": TransitionTrackerService._serialize(tracker)}

    @staticmethod
    @transaction.atomic
    def create(requester, community_id, data: Optional[dict] = None, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        existing = TransitionTracker.objects.filter(community_id=community_id).first()
        if existing:
            return {"success": True, "message": "Transition tracker already exists.", "data": TransitionTrackerService._serialize(existing)}
        seeded = _seed_rows_from_roadmap(requester, community_id)
        tracker = TransitionTracker.objects.create(
            community_id=community_id,
            organization_name=(data or {}).get("organization_name") or _org_name(requester),
            rows=seeded,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        rowlib.record_seeded_rows(tracker, TrackerKind.TRANSITION, seeded, requester, source="plan_seed")
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="monitoring.TransitionTracker", entity_id=tracker.id, metadata={"seeded_rows": len(seeded)}, ip=ip)
        return {"success": True, "message": "Transition tracker created.", "http_status": 201, "data": TransitionTrackerService._serialize(tracker)}

    @staticmethod
    @transaction.atomic
    def sync_rows(requester, community_id, ip=None) -> dict:
        """Seed rows for approved MOB-18 roadmap activities not yet tracked
        (W-MON-03-010) — idempotent, never duplicates.

        Matching moved from activity text to the roadmap row's stable id
        (`source_link.plan_row_id`, W-MOB08-050), so renaming a roadmap activity no
        longer appends a second row for work already being tracked. Rows predating
        those ids are adopted on first sync; see `_merge_plan_rows`.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = TransitionTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No transition tracker for this community yet.", "error_code": "NOT_FOUND"}

        rows, appended, adopted = _merge_plan_rows(tracker.rows, _seed_rows_from_roadmap(requester, community_id))
        if appended or adopted:
            tracker.rows = rows
            tracker.save(update_fields=["rows", "updated_at"])
            rowlib.record_seeded_rows(tracker, TrackerKind.TRANSITION, appended, requester)
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type="monitoring.TransitionTracker",
                entity_id=tracker.id,
                metadata={"synced_rows": len(appended), "adopted_rows": adopted},
                ip=ip,
            )
        return {"success": True, "message": f"Synced {len(appended)} new roadmap activities.", "data": TransitionTrackerService._serialize(tracker)}

    @staticmethod
    def follow_approved_plan(actor, community_id) -> dict:
        """Create or sync the tracker because its MOB-18 Transition Road Map was
        approved (W-MON-002, W-MON-03-010) — see `_follow_approved_plan`."""
        return _follow_approved_plan(
            actor,
            community_id,
            model=TransitionTracker,
            kind=TrackerKind.TRANSITION,
            seed=_seed_rows_from_roadmap,
            serialize=TransitionTrackerService._serialize,
            noun="roadmap",
        )

    @staticmethod
    @transaction.atomic
    def patch_row(requester, community_id, row_id, row_version, changes: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = TransitionTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No transition tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.apply_row_patch(tracker, TrackerKind.TRANSITION, row_id, row_version, changes, requester, source="web")

    @staticmethod
    @transaction.atomic
    def add_row(requester, community_id, values: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = TransitionTracker.objects.select_for_update().filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No transition tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.append_row(tracker, TrackerKind.TRANSITION, values, requester)

    @staticmethod
    def row_history(requester, community_id, row_id=None) -> dict:
        """Same contract as the implementation tracker's, including why it is scoped
        but not permissioned — see `ImplementationTrackerService.row_history`."""
        from projects.services import CommunityService

        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if not CommunityService.in_scope(requester, community_id):
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        tracker = TransitionTracker.objects.filter(community_id=community_id).first()
        if not tracker:
            return {"success": False, "message": "No transition tracker for this community yet.", "error_code": "NOT_FOUND"}
        return rowlib.row_history_result(TrackerKind.TRANSITION, tracker.id, row_id)

    @staticmethod
    def inbox_payload(requester, since_ts=None, since_id: str = "", limit: Optional[int] = None) -> tuple:
        """MON-03 tracker rows in the device-user's scope — the `transition_rows` slot.

        Its own slot, not `tracker_rows`; see `_tracker_inbox_payload` for why that is
        a correctness question rather than a tidiness one.
        """
        return _tracker_inbox_payload(requester, model=TransitionTracker, kind=TrackerKind.TRANSITION, since_ts=since_ts, since_id=since_id, limit=limit)


# --------------------------------------------------------------------------- #
# MON-02 — Monitoring & Supervision Checklist (one-shot; web + mobile)
# --------------------------------------------------------------------------- #
class SupervisionVisitService:
    @staticmethod
    def _serialize(visit: SupervisionVisit, *, detail: bool = False, requester=None) -> dict:
        data = {
            "id": str(visit.id),
            "community": str(visit.community_id),
            "organization_name": visit.organization_name,
            "visit_date": _iso(visit.visit_date),
            "supervisors": visit.supervisors,
            "compliance": _compliance_strip(visit.focus_areas),
            "reviewed_by": visit.reviewed_by or {},
            "created_at": visit.created_at.isoformat(),
        }
        if detail:
            data["project_title"] = _project_title(requester, visit.project_id)  # workbook MON-02 header
            data["focus_areas"] = visit.focus_areas or []
            data["general_comments"] = visit.general_comments
            data["prepared_by"] = visit.prepared_by or {}
            data["open_follow_ups"] = _open_follow_ups(visit.focus_areas)
        return data

    @staticmethod
    def list_visits(requester, community_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if _community(requester, community_id) is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        qs = SupervisionVisit.objects.filter(community_id=community_id).order_by("-visit_date", "-created_at")
        return {"success": True, "message": "Supervision visits.", "data": [SupervisionVisitService._serialize(v) for v in qs]}

    @staticmethod
    def get_visit(requester, visit_id) -> dict:
        """One visit by id — scoped through its community, like `list_visits` above it.

        It resolved by id with an existence check only: the phase-29 class, where the
        *list* is scoped and the by-id read beside it is not, so a uuid was a read of
        any community's supervision findings on the instance (W-SYS-002). A visit
        carries observations and named follow-ups, so this is not a harmless read.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        visit = SupervisionVisit.objects.filter(id=visit_id).first()
        if not visit or _community(requester, visit.community_id) is None:
            return {"success": False, "message": "Supervision visit not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Supervision visit.", "data": SupervisionVisitService._serialize(visit, detail=True, requester=requester)}

    @staticmethod
    @transaction.atomic
    def create(requester, community_id, data: dict, ip=None) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        community = _community(requester, community_id)
        if community is None:
            return {"success": False, "message": "Community not found.", "error_code": "NOT_FOUND"}
        # The same rule the sync door runs. `register_validator(MON02_SUPERVISION_TOOL,
        # check_supervision)` blocks a handset from submitting a visit that assesses
        # none of the 13 focus areas; the web door ran nothing, so the two doors
        # disagreed about what a visit is — and `_compliance_strip` then reports an
        # empty visit as 0% compliance rather than as unassessed.
        focus_areas = _normalize_focus_areas(data.get("focus_areas"))
        violations = visit_checks.check_supervision({"focus_areas": focus_areas})
        if violations:
            return {"success": False, "message": violations[0]["message"], "error_code": "VALIDATION_ERROR", "data": {"errors": violations}}
        visit = SupervisionVisit.objects.create(
            community_id=community_id,
            project_id=community.get("project"),
            organization_name=data.get("organization_name") or _org_name(requester),
            visit_date=data.get("visit_date") or None,
            supervisors=data.get("supervisors", ""),
            focus_areas=focus_areas,
            general_comments=data.get("general_comments", ""),
            prepared_by=data.get("prepared_by") or {},
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="monitoring.SupervisionVisit", entity_id=visit.id, metadata={"community": str(community_id)}, ip=ip)
        return {"success": True, "message": "Supervision visit recorded.", "http_status": 201, "data": SupervisionVisitService._serialize(visit, detail=True, requester=requester)}

    @staticmethod
    @transaction.atomic
    def mark_reviewed(requester, visit_id, reviewed_by: dict, ip=None) -> dict:
        """Reviewer completes the reviewed-by block — an audited action (FR-W-061)."""
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        visit = SupervisionVisit.objects.filter(id=visit_id).first()
        if not visit:
            return {"success": False, "message": "Supervision visit not found.", "error_code": "NOT_FOUND"}
        visit.reviewed_by = {"name": reviewed_by.get("name", ""), "designation": reviewed_by.get("designation", ""), "date": reviewed_by.get("date", "")}
        visit.save(update_fields=["reviewed_by", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type="monitoring.SupervisionVisit", entity_id=visit.id, metadata={"reviewed_by": visit.reviewed_by}, ip=ip)
        return {"success": True, "message": "Visit reviewed.", "data": SupervisionVisitService._serialize(visit, detail=True, requester=requester)}

    @staticmethod
    def open_follow_ups(requester, community_id) -> dict:
        """Aggregate open follow-up actions across a community's visits (W-MON-02-020)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        items = []
        for visit in SupervisionVisit.objects.filter(community_id=community_id).order_by("-visit_date"):
            vdate = _iso(visit.visit_date)
            for fa in visit.focus_areas or []:
                if (fa.get("follow_up_action") or "").strip():
                    items.append({"visit": str(visit.id), "visit_date": vdate, "area": fa.get("area"), "follow_up_action": fa.get("follow_up_action")})
        return {"success": True, "message": "Open follow-ups.", "data": items}


# --------------------------------------------------------------------------- #
# MON-04 — Attendance Template (relational rows; web + mobile digital paths)
# --------------------------------------------------------------------------- #
class AttendanceService:
    @staticmethod
    def _serialize_row(row: AttendanceRow, *, duplicate: bool = False) -> dict:
        return {
            "id": str(row.id),
            "full_name": row.full_name,
            "sex": row.sex,
            "special_need": row.special_need,
            "location_community": row.location_community,
            "organization": row.organization,
            "designation": row.designation,
            "phone": row.phone,
            "email": row.email,
            "signature_present": row.signature_present,
            "possible_duplicate": duplicate,
        }

    @staticmethod
    def _serialize(session: AttendanceSession, *, detail: bool = False) -> dict:
        data = {
            "id": str(session.id),
            "community": str(session.community_id) if session.community_id else None,
            "project": str(session.project_id) if session.project_id else None,
            "activity_title": session.activity_title,
            "activity_location": session.activity_location,
            "activity_start": _iso(session.activity_start),
            "activity_end": _iso(session.activity_end),
            "activity_source": session.activity_source,
            "activity_row_id": str(session.activity_row_id) if session.activity_row_id else None,
            "source": session.source,
            "attendee_count": session.attendees.count(),
            "created_at": session.created_at.isoformat(),
        }
        if detail:
            rows = list(session.attendees.all().order_by("created_at"))
            seen: dict[str, int] = {}
            serialized = []
            for r in rows:
                dup = bool(r.dedup_key) and seen.get(r.dedup_key, 0) >= 1
                serialized.append(AttendanceService._serialize_row(r, duplicate=dup))
                seen[r.dedup_key] = seen.get(r.dedup_key, 0) + 1
            data["attendees"] = serialized
        return data

    @staticmethod
    def list_sessions(requester, community_id=None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        # Phase 53: only sessions on the caller's visible projects.
        qs = scope_queryset(requester, AttendanceSession.objects.all(), project_field="project_id")
        if community_id:
            qs = qs.filter(community_id=community_id)
        return {"success": True, "message": "Attendance sessions.", "data": [AttendanceService._serialize(s) for s in qs.order_by("-created_at")]}

    @staticmethod
    def get_session(requester, session_id) -> dict:
        """One attendance session by id — scoped through its community.

        Same phase-29 class as `get_visit`. An attendance session carries attendee
        names, sexes and phone numbers, so an unscoped read of one by uuid is a PII
        read (W-SYS-002, and `view_pii` gates the *fields*, not the row).

        A session with no community is a campaign-day sheet rather than a community
        activity; those are scoped by their DIP day elsewhere, so a null community is
        not treated as "out of scope" here.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        session = AttendanceSession.objects.filter(id=session_id).first()
        if not session:
            return {"success": False, "message": "Attendance session not found.", "error_code": "NOT_FOUND"}
        if session.community_id and _community(requester, session.community_id) is None:
            return {"success": False, "message": "Attendance session not found.", "error_code": "NOT_FOUND"}
        if session.project_id and not can_see_project(requester, session.project_id):
            return project_forbidden("You do not have permission to view this attendance session.")
        return {"success": True, "message": "Attendance session.", "data": AttendanceService._serialize(session, detail=True)}

    @staticmethod
    @transaction.atomic
    def create(requester, data: dict, ip=None, source: str = AttendanceSource.WEB) -> dict:
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        anchor, error = resolve_activity_anchor(
            requester,
            data.get("project"),
            data.get("community"),
            data.get("activity_source"),
            data.get("activity_row_id"),
        )
        if error:
            return error
        session = AttendanceSession.objects.create(
            community_id=data.get("community"),
            project_id=data.get("project"),
            activity_title=data["activity_title"],
            activity_location=data.get("activity_location", ""),
            activity_start=data.get("activity_start") or None,
            activity_end=data.get("activity_end") or None,
            activity_source=anchor["activity_source"],
            activity_row_id=anchor["activity_row_id"],
            source=source,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AttendanceService._replace_rows(session, data.get("attendees") or [], requester)
        meta = {"attendees": session.attendees.count(), "source": source, "activity_source": session.activity_source}
        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="monitoring.AttendanceSession", entity_id=session.id, metadata=meta, ip=ip)
        _announce_session(session, requester)
        return {"success": True, "message": "Attendance session recorded.", "http_status": 201, "data": AttendanceService._serialize(session, detail=True)}

    @staticmethod
    def _replace_rows(session: AttendanceSession, attendees: list, requester) -> None:
        """Rewrite a session's attendee rows. Deliberately permissive — do not add
        `full_clean()` here.

        `AttendanceRow.phone` declares `validate_ng_phone_number` and `objects.create`
        does not run it, which looks like an oversight worth "fixing" in this method.
        It is not, for two reasons that both point the other way:

          * this runs during **materialization**, after ingest accepted the record and
            a reviewer approved it, so raising here drops an approved capture — the
            silent-loss shape of D4/D7. The mobile rule therefore lives at ingest
            (`visit_checks.check_attendance`), where the worker can still fix it.
          * the **Tier-B paper path deliberately allows** an odd number: `extracts`
            flags it and lets the reviewer accept it, because the sheet itself may be
            wrong and that is worth knowing before payment prefill.
        """
        session.attendees.all().delete()
        for a in attendees:
            AttendanceRow.objects.create(
                session=session,
                full_name=a.get("full_name", ""),
                sex=a.get("sex", ""),
                special_need=bool(a.get("special_need", False)),
                location_community=a.get("location_community", ""),
                organization=a.get("organization", ""),
                designation=a.get("designation", ""),
                phone=a.get("phone", ""),
                email=a.get("email", ""),
                signature_present=bool(a.get("signature_present", False)),
                dedup_key=_dedup_key(a.get("full_name", ""), a.get("phone", "")),
                created_by=requester if getattr(requester, "pk", None) else None,
            )

    @staticmethod
    def committed_for_community(requester, community_id) -> dict:
        """Committed sessions for the MOV evidence picker (W-MON-04-020)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = AttendanceSession.objects.filter(community_id=community_id).order_by("-created_at")
        return {"success": True, "message": "Committed sessions.", "data": [AttendanceService._serialize(s) for s in qs]}

    @staticmethod
    def committed_sessions(requester, project_id=None, community_id=None) -> dict:
        """Committed sessions a downstream tool can build on — REP-03's payment-sheet
        source (FR-W-071) and the cross-community MOV evidence picker.

        A session row **is** the commitment: web direct entry, mobile venue capture
        and the Tier-B paper path all create one only when the capture is confirmed
        (W-MON04-100 'commit creates the same AttendanceSession + rows as digital
        capture'), so there is no separate flag to filter on. Sessions with no
        attendee rows are left out — a payment sheet or MOV link over an empty
        session has nothing to reference.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = AttendanceSession.objects.annotate(row_count=Count("attendees")).filter(row_count__gt=0)
        if project_id:
            qs = qs.filter(project_id=project_id)
        if community_id:
            qs = qs.filter(community_id=community_id)
        sessions = list(qs.order_by("-activity_start", "-created_at"))
        names = {}
        for session in sessions:  # community labels for the picker, resolved once
            if session.community_id and str(session.community_id) not in names:
                community = _community(requester, session.community_id)
                names[str(session.community_id)] = community["settlement_name"] if community else ""
        return {
            "success": True,
            "message": "Committed sessions.",
            "data": [{**AttendanceService._serialize(s), "community_name": names.get(str(s.community_id), "")} for s in sessions],
        }

    @staticmethod
    def activity_rows(requester, project_id, community_id=None) -> dict:
        """The plan rows a capture form can anchor to, for one project.

        The authorized front door onto `MonitoringFactsService.activity_row_options`,
        which is a bare seam other services call and therefore checks nothing itself.
        Gated on `MANAGE_MONITORING` because this is the attendance form's picker; the
        rows themselves are already community-scoped underneath (W-SYS-002 twice over,
        which is the intent).
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        if not project_id:
            return {"success": False, "message": "A project is required to list its plan activities.", "error_code": "VALIDATION_ERROR"}
        return {
            "success": True,
            "message": "Plan activities.",
            "data": MonitoringFactsService.activity_row_options(requester, project_id, community_id),
        }

    @staticmethod
    def sessions_for_activity(
        requester,
        community_id,
        activity_source,
        activity_row_id=None,
        activity_title=None,
        start=None,
        end=None,
    ) -> dict:
        """Committed sessions that are *about* one activity — the seam REP-05's facts
        and REP-03's payee matching both read (W-MON-04-040).

        Two matching modes, because the two kinds of activity are identified by
        different things:

          * **planned** — the plan row's id, and nothing else. A row id is exact, so
            a session anchored to it belongs to the activity whatever its dates say;
            an activity that ran a fortnight late is still that activity.
          * **unplanned** — same community, same normalized title, overlapping dates.
            There is no id to match on, so this is inference and is labelled as such
            wherever it surfaces. The date window is optional: omitted, any session
            with that title in that community matches.

        An out-of-scope community reads as an empty list rather than an error: a
        caller asking "which sessions belong to this activity" is asking about
        records, and the honest answer for records it may not see is "none".
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if community_id and _community(requester, community_id) is None:
            return {"success": True, "message": "No sessions for this activity.", "data": []}
        # A session *is* committed once it has rows (`committed_sessions`); an empty
        # one is a header nobody finished, and has no attendees to report or pay.
        qs = AttendanceSession.objects.annotate(row_count=Count("attendees")).filter(row_count__gt=0)
        if community_id:
            qs = qs.filter(community_id=community_id)
        if activity_source in PLANNED_ACTIVITY_SOURCES:
            if not activity_row_id:
                return {"success": True, "message": "No sessions for this activity.", "data": []}
            qs = qs.filter(activity_source=activity_source, activity_row_id=activity_row_id)
            sessions = list(qs.order_by("-activity_start", "-created_at"))
        else:
            wanted = title_key(activity_title)
            if not wanted:
                return {"success": True, "message": "No sessions for this activity.", "data": []}
            qs = qs.filter(activity_source=ActivitySource.UNPLANNED)
            sessions = [
                session
                for session in qs.order_by("-activity_start", "-created_at")
                if title_key(session.activity_title) == wanted and _session_overlaps(session, start, end)
            ]
        return {
            "success": True,
            "message": "Sessions for this activity.",
            "data": [AttendanceService._serialize(s, detail=True) for s in sessions],
        }


def _as_date(value):
    """A `date` from a date, a datetime, or an ISO string — or None.

    The window bounds reach `sessions_for_activity` from three kinds of caller: the
    facts builder hands it `date` objects, `revalidate` hands it model fields, and
    the payment ingest hands it **raw payload strings**, because a JSON body is
    strings. Coercing here rather than at each call site is the difference between
    one conversion and three, and the third one is the one that was missing: a
    `date > str` comparison raises `TypeError`, which inside an ingest handler is a
    500 for the whole batch rather than one rejected record.
    """
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        # An unparseable bound is no bound: better a wider match the caller can see
        # than a crash on a field somebody typed by hand.
        return None


def _session_overlaps(session: AttendanceSession, start, end) -> bool:
    """Does the session's own date span meet `[start, end]`?

    A session with no dates at all falls back to the day it was captured, so an
    undated sheet is not invisible to every window. No window at all means every
    session qualifies — the caller asked about a title, not a period.
    """
    start, end = _as_date(start), _as_date(end)
    if not start and not end:
        return True
    lo = session.activity_start or session.activity_end or (session.created_at.date() if session.created_at else None)
    hi = session.activity_end or session.activity_start or lo
    if lo is None:
        return True
    return not (end and lo > end) and not (start and hi < start)


def _announce_session(session: AttendanceSession, actor) -> None:
    """Tell the higher layers a session was committed (`common/events.py`).

    Attendance is the record other tools *validate against*: REP-03's payment sheets
    are held until the attendance for their activity exists, and `monitoring` may not
    import `reporting` to go and tell it (W-BE-001). So the fact is published and
    whoever cares subscribes — the approval → webhook route, applied downward.

    Deliberately **synchronous and inside the committing transaction**, unlike the
    "subscribers enqueue" guidance: a held payment sheet flipping to `draft` must land
    with the session or not at all, and `publish()` already swallows subscriber
    failures, so a broken subscriber cannot take the session down with it.
    """
    events.publish(
        "attendance.session_committed",
        {
            "session": str(session.id),
            "community": str(session.community_id) if session.community_id else None,
            "project": str(session.project_id) if session.project_id else None,
            "activity_source": session.activity_source,
            "activity_row_id": str(session.activity_row_id) if session.activity_row_id else None,
            "activity_title": session.activity_title,
            "activity_start": _iso(session.activity_start),
            "activity_end": _iso(session.activity_end),
            "source": session.source,
            "attendee_count": session.attendees.count(),
            "committed_by": str(actor.pk) if getattr(actor, "pk", None) else None,
        },
    )


# --------------------------------------------------------------------------- #
# MON-04 path (c) — Tier B paper digitization (W-MON04-100/110, SAD §13)
# --------------------------------------------------------------------------- #
_EXTRACT_ENTITY = "monitoring.AttendanceExtract"


def _extract_contract() -> dict:
    """The column contract handed to the gateway. Built here because the semantics
    are monitoring's: the gateway is told there are nine columns of these types and
    nothing else about them (SAD §5.5)."""
    from ai_gateway.services import table_contract

    return table_contract(
        columns=[dict(column) for column in ATTENDANCE_EXTRACT_COLUMNS],
        header_fields=[dict(field) for field in ATTENDANCE_EXTRACT_HEADER_FIELDS],
        row_label="attendee row",
    )


def _bundle_images(data: dict) -> tuple[list, Optional[dict]]:
    """The page images a capture request is handing in, in order (phase 41).

    Accepts `source_images` (a list, the bundle) **and** `source_image` (one id, what
    every shipped handset sends). Both, on purpose: a device that has not been updated
    must keep working — the alternative is a field officer whose app silently stops
    handing in sheets the day the server deploys.

    Every id is checked for existence and for being an image before anything is
    created, so a bundle with a bad page 9 is refused whole rather than parked with a
    hole in it.
    """
    from media_svc.services import MediaService

    raw = data.get("source_images") or ([data["source_image"]] if data.get("source_image") else [])
    if not raw:
        return [], {"success": False, "message": "A photograph of the sheet is required.", "error_code": "VALIDATION_ERROR", "data": {"path": "source_images"}}

    ids, seen = [], set()
    for position, candidate in enumerate(raw, start=1):
        image = MediaService.describe(candidate)
        if not image["success"]:
            return [], {"success": False, "message": f"Upload the photograph first — the image for page {position} was not found.", "error_code": "VALIDATION_ERROR"}
        if not str(image["data"].get("mime") or "").startswith("image/"):
            return [], {"success": False, "message": f"A photograph of the sheet is required (JPEG, PNG or WebP) — page {position} is not an image.", "error_code": "VALIDATION_ERROR"}
        media_id = str(image["data"]["id"])
        # The same photograph twice is a slip of the capture screen, not a bundle of two
        # pages, and letting it through would double ten payees or ten attendees.
        if media_id in seen:
            return [], {"success": False, "message": f"Page {position} is the same photograph as an earlier page. Remove the duplicate before handing the bundle in.", "error_code": "VALIDATION_ERROR"}
        seen.add(media_id)
        ids.append(media_id)
    return ids, None


def _normalized_sex(value) -> str:
    """A transcribed sex cell → the `sex` option code, or blank.

    Normalization happens **here, at commit**, and never in the transcription: the
    stored cell keeps whatever the page said ("M", "Female", "f") so the reviewer
    compares like with like against the photograph, while the AttendanceRow gets the
    code every other capture path writes. Anything unrecognized commits blank rather
    than guessed — an attendee's sex is not something to infer from a smudge.
    """
    raw = str(value or "").strip().lower()
    if raw in ("m", "male"):
        return "male"
    if raw in ("f", "female"):
        return "female"
    return ""


def _extract_out_of_scope(requester, extract) -> bool:
    """Is this photographed sheet outside the caller's area? (W-SYS-002, phase 50)

    Every by-id read and action on a sheet used to check authentication only, so any
    signed-in user could open — and act on — a sheet from another state by its id.
    An out-of-area sheet now reads as *not found*, the same answer a missing one
    gives, so the check does not confirm that it exists. A sheet parked with no
    community (§7.7 allows it) has no area to be outside of. A user with no area
    assigned is instance-wide, as everywhere else (`scope_queryset`).
    """
    if not extract.community_id:
        return False
    from projects.services import CommunityService

    return not CommunityService.in_scope(requester, extract.community_id)


class AttendanceExtractService:
    """The assisted-transcription pipeline: upload → extract → review → commit.

    Three properties are the whole design, and each is enforced on the server:

      1. **The model never writes programme data.** It writes onto this row; a
         reviewer's commit writes the AttendanceSession, through the same service the
         web grid uses. Nothing downstream can tell the difference except by reading
         `source` and this extract's provenance (W-MON04-100).
      2. **The commit is locked until the sheet has been reviewed** — every row and
         every flag visited (P-ADR-007). Confidence highlights where to look; it never
         decides. The prototype's 0.88-confidence misread is the reason.
      3. **The diff survives.** What the model read and what was committed are both
         kept, so the accuracy question has an answer on real sheets rather than an
         estimate (SAD §13.1's pre-build gate applies after launch too).
    """

    # -- serialization ------------------------------------------------------- #
    @staticmethod
    def _serialize(extract: AttendanceExtract, *, detail: bool = False, requester=None) -> dict:
        rows = extract.cells or []
        flags = extract.flags or []
        unvisited_rows = [row["row_id"] for row in rows if not row.get("visited_at")]
        unvisited_flags = [flag["id"] for flag in flags if not flag.get("visited_at")]
        blocking = [flag["id"] for flag in flags if flag.get("code") == ExtractFlagCode.MISSING_REQUIRED]
        data = {
            "id": str(extract.id),
            "community": str(extract.community_id) if extract.community_id else None,
            "project": str(extract.project_id) if extract.project_id else None,
            "activity_title": extract.activity_title,
            "activity_location": extract.activity_location,
            "activity_start": _iso(extract.activity_start),
            "activity_end": _iso(extract.activity_end),
            "activity_source": extract.activity_source,
            "activity_row_id": str(extract.activity_row_id) if extract.activity_row_id else None,
            "state": extract.state,
            "row_count": len(rows),
            # Annotated by the list query (`_page_count`) so a queue of fifty bundles is
            # one COUNT rather than fifty; the detail read falls back to the relation.
            "page_count": getattr(extract, "_page_count", None) if getattr(extract, "_page_count", None) is not None else extract.pages.count(),
            "flag_count": len(flags),
            "unvisited_row_count": len(unvisited_rows),
            "unvisited_flag_count": len(unvisited_flags),
            # The server's answer to "may I commit?", so the button's disabled state and
            # the endpoint's refusal can never disagree.
            "can_commit": extract.state == ExtractState.READY_FOR_REVIEW and not unvisited_rows and not unvisited_flags and not blocking and bool(rows),
            "model_tag": extract.model_tag,
            "prompt_version": extract.prompt_version,
            "error": extract.error,
            "rejection_reason": extract.rejection_reason,
            "committed_session": str(extract.committed_session_id) if extract.committed_session_id else None,
            "created_at": extract.created_at.isoformat(),
        }
        if detail:
            data.update(
                {
                    "rows": rows,
                    "header": extract.header or {},
                    "flags": flags,
                    "columns": [dict(column) for column in ATTENDANCE_EXTRACT_COLUMNS],
                    "reviewed_by": extract.reviewed_by or {},
                    "commit_diff": extract.commit_diff or {},
                    "preprocessing": extract.preprocessing or {},
                    "review_blockers": blocking,
                    "pages": AttendanceExtractService._pages(extract),
                }
            )
        return data

    @staticmethod
    def _pages(extract: AttendanceExtract) -> list:
        """The bundle's pages, each with a ≤15-min signed GET for its photograph
        (P-ADR-008). Minted per read rather than stored: the review screen needs them,
        a list does not.

        One `resolve_download_urls` call for the whole bundle rather than one per page —
        sixteen round trips to sign sixteen URLs for one screen would be a real cost on
        a real sheet.
        """
        from media_svc.services import MediaService

        pages = list(extract.pages.all())
        if not pages:
            return []
        urls = MediaService.resolve_download_urls([page.source_image_id for page in pages]) or {}
        rows = extract.cells or []
        counts: dict[str, int] = {}
        for row in rows:
            key = str(row.get("page") or "")
            counts[key] = counts.get(key, 0) + 1
        return [
            {
                "id": str(page.id),
                "page_number": page.page_number,
                "state": page.state,
                "state_label": page.get_state_display(),
                "row_count": counts.get(str(page.id), 0),
                "model_tag": page.model_tag,
                "prompt_version": page.prompt_version,
                "error": page.error,
                "source_image_url": urls.get(str(page.source_image_id), ""),
            }
            for page in pages
        ]

    # -- park (device) ------------------------------------------------------- #
    @staticmethod
    def park(requester, data: dict, ip=None) -> dict:
        """A handset leaves a photographed sheet for a reviewer (M-MON04-030, FR-M-042).

        The mobile requirement is that mobile's role **ends at the photo** — the venue
        is not the place to transcribe twenty rows on a 5-inch screen, and the review
        step belongs on a screen big enough to do it honestly. This is the endpoint
        that makes that sentence true, and until now it did not exist: a device could
        upload bytes to media_svc and then had nowhere to put the id. It could not
        reference it from a `mon04_attendance` payload (no media key in the sync record
        envelope, no media widget in any published document), and `request` — the only
        route into the pipeline — demands `MANAGE_MONITORING` and a live Tier B, which
        is a reviewer's permission and an instance feature, not a field worker's.

        Deliberately **not** `request` with softer guards:

          * **No vision gate.** Parking a sheet is an evidence action, not an AI one.
            An instance with Tier B off must still let a worker hand in the paper they
            collected; the digitization is what is optional, not the evidence. A
            parked sheet is transcribed by a reviewer (`save_review`) or read by the
            model (`digitize`) — the same review gate and the same commit either way.
          * **No `MANAGE_MONITORING`.** The person holding the sheet is the person who
            ran the session.
          * **Scope is checked instead**, when a community is named — the same rule
            and the same helper the MON-01 row delta uses. A device may only file
            against communities it could have been given.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        from projects.services import CommunityService

        community_id = data.get("community")
        if community_id and not CommunityService.in_scope(requester, community_id):
            return {"success": False, "message": "That community is outside your assigned area.", "error_code": "FORBIDDEN"}

        # The anchor travels with the photograph, because the worker at the venue is
        # the only person who knows which activity the page was signed for. Resolved
        # here rather than at commit so a wrong pick is refused while they can still
        # fix it, not weeks later on a reviewer's screen.
        anchor, anchor_error = resolve_activity_anchor(
            requester,
            data.get("project"),
            community_id,
            data.get("activity_source"),
            data.get("activity_row_id"),
        )
        if anchor_error:
            return anchor_error

        images, image_error = _bundle_images(data)
        if image_error:
            return image_error

        extract = AttendanceExtract.objects.create(
            community_id=community_id,
            project_id=data.get("project"),
            activity_title=data["activity_title"],
            activity_location=data.get("activity_location", ""),
            activity_start=data.get("activity_start") or None,
            activity_end=data.get("activity_end") or None,
            activity_source=anchor["activity_source"],
            activity_row_id=anchor["activity_row_id"],
            state=ExtractState.UPLOADED,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AttendanceExtractService._create_pages(requester, extract, images)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={
                "source_images": images,
                "page_count": len(images),
                "parked_by_device": True,
                "activity_source": extract.activity_source,
            },
            ip=ip,
        )
        message = "Sheet received. A reviewer will enter it." if len(images) == 1 else f"All {len(images)} pages received. A reviewer will enter them."
        return {"success": True, "message": message, "http_status": 201, "data": AttendanceExtractService._serialize(extract, detail=True)}

    # -- digitize a parked sheet (reviewer, Tier B) --------------------------- #
    @staticmethod
    def digitize(requester, extract_id, ip=None) -> dict:
        """Ask the model to read a sheet that is already parked (W-MON04-100).

        `request` uploads and digitizes in one step, which is right for a reviewer who
        has the photo in front of them. A sheet a device parked is already here, so
        starting extraction has to be its own action — otherwise `UPLOADED` is a state
        with no way out, which is exactly what it was.
        """
        from ai_gateway.services import vision_enabled

        if not vision_enabled():
            return {"success": False, "message": "Paper-sheet digitization is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth

        # **The lock is a short block of its own, and the method is deliberately not
        # `@transaction.atomic`.** Two reasons, and the second is why the obvious fix is
        # the wrong one:
        #
        #   * `select_for_update` outside a transaction raises `TransactionManagementError`.
        #     It did, in this method, from the day it was written — invisible because the
        #     web never called this endpoint until phase 41 wired the button, and because
        #     pytest-django runs every test inside a transaction, so the tests could not
        #     have caught it and still cannot. That is worth knowing before trusting a
        #     green suite about locking.
        #   * wrapping the *whole* method would enqueue the Celery task inside the
        #     transaction. `_enqueue_extraction` calls `.delay()` directly rather than
        #     through `transaction.on_commit`, so a worker can pick the job up before the
        #     `AIDraftJob` row commits and fail to find it. Short lock here, gateway calls
        #     outside it, which is also what keeps a lock off the row for the length of a
        #     model read on a no-broker instance.
        with transaction.atomic():
            extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
            if not extract or _extract_out_of_scope(requester, extract):
                return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
            # A bundle under review may have gained a page (phase 41), and that page has
            # to be readable — otherwise "add page 16" is an action with no way to finish
            # it. `_queue_pages` refuses when nothing is actually unread, so the state
            # check only has to exclude the two terminal states and a read in flight.
            if extract.state in (ExtractState.COMMITTED, ExtractState.REJECTED, ExtractState.EXTRACTING):
                return {"success": False, "message": f"This sheet is {extract.get_state_display().lower()} — it cannot be sent for reading again.", "error_code": "INVALID_TRANSITION"}

        queued = AttendanceExtractService._queue_pages(requester, extract, ip=ip)
        if not queued["success"]:
            # Same rule as `request`: the row stays, carrying the reason. A sheet
            # somebody photographed must not vanish because the sidecar was down.
            extract.refresh_from_db()
            return {**queued, "data": AttendanceExtractService._serialize(extract, detail=True)}

        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={**queued["data"], "from": ExtractState.UPLOADED},
            ip=ip,
        )
        extract.refresh_from_db()
        # The inline fallback (no broker) hands back finished jobs, so land them now.
        AttendanceExtractService._collect(requester, extract)
        extract.refresh_from_db()
        pages = queued["data"]["pages_queued"]
        return {
            "success": True,
            "message": "Reading the sheet." if pages == 1 else f"Reading all {pages} pages.",
            "http_status": 202,
            "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester),
        }

    # -- pages --------------------------------------------------------------- #
    @staticmethod
    def _create_pages(requester, extract: AttendanceExtract, images: list, *, start_at: int = 1) -> list:
        """The bundle's page rows, numbered in the order they were handed in."""
        return AttendanceExtractPage.objects.bulk_create(
            [
                AttendanceExtractPage(
                    extract=extract,
                    page_number=start_at + offset,
                    source_image_id=media_id,
                    state=ExtractPageState.UPLOADED,
                    created_by=requester if getattr(requester, "pk", None) else None,
                )
                for offset, media_id in enumerate(images)
            ]
        )

    @staticmethod
    def _queue_pages(requester, extract: AttendanceExtract, ip=None) -> dict:
        """One vision job **per page** (phase 41).

        A sixteen-page bundle is sixteen small strict-JSON reads rather than one
        impossible one, and that is not only a token budget: a model asked for 160 rows
        in a single response is being asked for the request most likely to be truncated
        halfway down, in the one feature where a silently short answer means people do
        not get paid. Per page, a truncated answer is one page that failed, visibly, and
        it is re-read on its own.

        Pages that fail to queue are marked failed and named; the call succeeds as long
        as **one** page is out, because a bundle with fifteen good pages is worth
        reviewing while page 9 is retried.
        """
        from ai_gateway.services import AIGatewayService

        pages = [page for page in extract.pages.all() if page.state in (ExtractPageState.UPLOADED, ExtractPageState.FAILED)]
        if not pages:
            return {"success": False, "message": "Every page of this bundle has already been read.", "error_code": "INVALID_TRANSITION"}

        contract = _extract_contract()
        queued, failures = [], []
        for page in pages:
            result = AIGatewayService.extract_table(
                requester,
                permission=Permission.MANAGE_MONITORING,
                # The **extract** is the subject, not the page: the reviewable thing is
                # the bundle, and that is what a provenance question is asked about.
                subject_id=extract.id,
                media_id=page.source_image_id,
                contract=contract,
                ip=ip,
            )
            if not result["success"]:
                page.state = ExtractPageState.FAILED
                page.error = result["message"][:500]
                page.save(update_fields=["state", "error", "updated_at"])
                failures.append(result)
                continue
            job = result["data"]
            page.state = ExtractPageState.EXTRACTING
            page.job_id = job["id"]
            page.model_tag = job["model_tag"]
            page.prompt_version = job["prompt_version"]
            page.error = ""
            page.save(update_fields=["state", "job_id", "model_tag", "prompt_version", "error", "updated_at"])
            queued.append(job)

        if not queued:
            first = failures[0]
            AttendanceExtract.objects.filter(id=extract.id).update(state=ExtractState.FAILED, error=first["message"][:500])
            return first

        # A bundle that already holds rows stays **reviewable** while a late page reads.
        # Moving it to `extracting` would lock `save_review` and throw a reviewer out of
        # the fifteen pages they were part-way through to wait for the sixteenth.
        fields = {"job_id": queued[0]["id"], "model_tag": queued[0]["model_tag"], "prompt_version": queued[0]["prompt_version"], "error": ""}
        if not (extract.cells or []):
            fields["state"] = ExtractState.EXTRACTING
        AttendanceExtract.objects.filter(id=extract.id).update(**fields)
        return {
            "success": True,
            "message": "Reading the sheet.",
            "data": {
                "pages_queued": len(queued),
                "pages_failed": len(failures),
                "jobs": [job["id"] for job in queued],
                "model_tag": queued[0]["model_tag"],
                "prompt_version": queued[0]["prompt_version"],
            },
        }

    @staticmethod
    @transaction.atomic
    def add_page(requester, extract_id, data: dict, ip=None) -> dict:
        """Append a page to a bundle already handed in (phase 41).

        The case is ordinary and the reason it has to exist is offline: a handset that
        parked fifteen pages when the signal came back has a sixteenth to add, and a
        worker who finds one more sheet in the folder has somewhere to put it. Numbering
        continues from the last page, never from the paper's own corner — the Dambam
        bundle's handwritten numbers do not agree with the order it was scanned in.

        **Two callers, and the second is why the offline story works at all.** A reviewer
        with `MANAGE_MONITORING` may add a page any time before the bundle is settled. So
        may **the device that parked it**, but only while the bundle is still `uploaded`
        — nobody has begun transcribing. Without that, a handset that got fifteen pages
        up before the signal went could never hand in the sixteenth: `park` deliberately
        needs no monitoring permission, so demanding it to *finish* the same bundle would
        mean the only people who can complete a sheet are the ones who were not there.
        Once a reviewer is working on the bundle the officer is out — a page arriving
        under somebody mid-review changes what they are checking.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        settled = AttendanceExtractService._refuse_if_settled(extract, "add a page to")
        if settled:
            return settled

        owner = bool(getattr(requester, "pk", None)) and extract.created_by_id == requester.pk and extract.state == ExtractState.UPLOADED
        if not owner:
            auth = authorize(requester, Permission.MANAGE_MONITORING)
            if not auth["success"]:
                return auth

        images, image_error = _bundle_images(data)
        if image_error:
            return image_error
        existing = {str(page.source_image_id) for page in extract.pages.all()}
        clash = [media_id for media_id in images if media_id in existing]
        if clash:
            return {"success": False, "message": "That photograph is already a page of this bundle.", "error_code": "VALIDATION_ERROR"}

        last = extract.pages.order_by("-page_number").first()
        AttendanceExtractService._create_pages(requester, extract, images, start_at=(last.page_number + 1) if last else 1)
        AttendanceExtractService._revalidate(extract)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"pages_added": len(images), "source_images": images, "by_device": owner},
            ip=ip,
        )
        extract.refresh_from_db()
        return {
            "success": True,
            "message": f"{len(images)} page(s) added. Send the bundle for reading, or type the new page in.",
            "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester),
        }

    @staticmethod
    @transaction.atomic
    def replace_page_image(requester, extract_id, page_id, data: dict, ip=None) -> dict:
        """Re-photograph one page, keeping every other page's transcription.

        This is the method the whole page table exists for. A thumb over the corner of
        page 7 of sixteen must cost page 7 — not the six pages already reviewed above it
        and the nine below. So the page's own rows are dropped, its state returns to
        `uploaded`, and everybody else's rows and visits are untouched.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        settled = AttendanceExtractService._refuse_if_settled(extract, "re-photograph a page of")
        if settled:
            return settled
        page = extract.pages.filter(id=page_id).first()
        if not page:
            return {"success": False, "message": "That page is not part of this bundle.", "error_code": "NOT_FOUND"}

        images, image_error = _bundle_images(data)
        if image_error:
            return image_error
        if len(images) != 1:
            return {"success": False, "message": "Replacing a page takes exactly one photograph.", "error_code": "VALIDATION_ERROR", "data": {"path": "source_image"}}

        page.source_image_id = images[0]
        page.state = ExtractPageState.UPLOADED
        page.job_id = None
        page.model_tag = ""
        page.prompt_version = ""
        page.preprocessing = {}
        page.error = ""
        page.save(update_fields=["source_image_id", "state", "job_id", "model_tag", "prompt_version", "preprocessing", "error", "updated_at"])
        AttendanceExtractService._drop_page_rows(extract, page)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"page": str(page.id), "page_number": page.page_number, "source_image": images[0], "rephotographed": True},
            ip=ip,
        )
        extract.refresh_from_db()
        return {
            "success": True,
            "message": f"Page {page.page_number} replaced. Send it for reading, or type it in.",
            "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester),
        }

    @staticmethod
    @transaction.atomic
    def remove_page(requester, extract_id, page_id, ip=None) -> dict:
        """Drop a page — the same sheet photographed twice, most often.

        The pages after it are renumbered so the bundle stays 1..n, because the numbers
        are the bundle's own order and a hole in them would read as a missing page to
        every validator and every reviewer.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        settled = AttendanceExtractService._refuse_if_settled(extract, "remove a page from")
        if settled:
            return settled
        page = extract.pages.filter(id=page_id).first()
        if not page:
            return {"success": False, "message": "That page is not part of this bundle.", "error_code": "NOT_FOUND"}
        if extract.pages.count() == 1:
            return {"success": False, "message": "A bundle cannot lose its only page. Reject the sheet instead, so the reason is kept.", "error_code": "VALIDATION_ERROR"}

        number = page.page_number
        AttendanceExtractService._drop_page_rows(extract, page, revalidate=False)
        page.delete()
        # Renumber in two passes: page numbers are unique per extract, so shifting 8→7
        # while 7 still exists would trip the constraint.
        following = list(extract.pages.filter(page_number__gt=number).order_by("page_number"))
        for offset, later in enumerate(following):
            later.page_number = 10_000 + offset
            later.save(update_fields=["page_number", "updated_at"])
        for offset, later in enumerate(following):
            later.page_number = number + offset
            later.save(update_fields=["page_number", "updated_at"])
        AttendanceExtractService._renumber_rows(extract)
        AuditService.record(
            actor=requester,
            verb=AuditVerb.UPDATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"page_removed": str(page_id), "page_number": number, "pages_renumbered": len(following)},
            ip=ip,
        )
        extract.refresh_from_db()
        return {"success": True, "message": f"Page {number} removed.", "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester)}

    @staticmethod
    def _refuse_if_settled(extract: AttendanceExtract, verb: str) -> Optional[dict]:
        """A committed or rejected bundle is history and its pages are its provenance."""
        if extract.state in (ExtractState.COMMITTED, ExtractState.REJECTED):
            return {
                "success": False,
                "message": f"This sheet is {extract.get_state_display().lower()} — you cannot {verb} it.",
                "error_code": "INVALID_TRANSITION",
            }
        return None

    @staticmethod
    def _drop_page_rows(extract: AttendanceExtract, page: AttendanceExtractPage, *, revalidate: bool = True) -> None:
        """Forget one page's rows, keeping every other page's rows and visits."""
        rows = [row for row in (extract.cells or []) if str(row.get("page") or "") != str(page.id)]
        extract.cells = AttendanceExtractService._ordered(rows)
        fields = ["cells", "updated_at"]
        if revalidate:
            extract.flags = extracts.validate(extract.cells, extract.header or {}, previous=extract.flags or [], pages=AttendanceExtractService._page_summaries(extract))
            fields.insert(1, "flags")
        extract.save(update_fields=fields)

    @staticmethod
    def _renumber_rows(extract: AttendanceExtract) -> None:
        """Re-stamp `page_number` on the rows after a page was removed, then re-validate."""
        numbers = {str(page.id): page.page_number for page in extract.pages.all()}
        rows = [{**row, "page_number": numbers.get(str(row.get("page") or ""), row.get("page_number") or 1)} for row in (extract.cells or [])]
        extract.cells = AttendanceExtractService._ordered(rows)
        extract.flags = extracts.validate(extract.cells, extract.header or {}, previous=extract.flags or [], pages=AttendanceExtractService._page_summaries(extract))
        extract.save(update_fields=["cells", "flags", "updated_at"])

    @staticmethod
    def _revalidate(extract: AttendanceExtract) -> None:
        extract.flags = extracts.validate(extract.cells or [], extract.header or {}, previous=extract.flags or [], pages=AttendanceExtractService._page_summaries(extract))
        extract.save(update_fields=["flags", "updated_at"])

    @staticmethod
    def _page_summaries(extract: AttendanceExtract) -> list:
        return [{"page_number": page.page_number, "state": page.state} for page in extract.pages.all()]

    @staticmethod
    def _ordered(rows: list) -> list:
        """The bundle front to back — page order, then the model's order within a page.

        `index` is the **bundle's** display position, so it matches what the reviewer
        counts down the screen and what a flag's message refers to. The position within
        a page is kept separately, because that is what the page rail counts.
        """
        ordered = sorted(rows, key=lambda row: (int(row.get("page_number") or 1), int(row.get("page_row_index") or 0)))
        return [{**row, "index": position} for position, row in enumerate(ordered)]

    # -- request ------------------------------------------------------------- #
    @staticmethod
    def request(requester, data: dict, ip=None) -> dict:
        """Start a digitization from an uploaded photo (FR-W-062 step 1).

        The tier check comes first and is about the instance, not this sheet: an
        instance without Tier B must give the same answer every time rather than
        "your image is invalid" for a feature it does not have (W-MON04-110).
        """
        from ai_gateway.services import vision_enabled

        if not vision_enabled():
            return {"success": False, "message": "Paper-sheet digitization is not enabled on this instance.", "error_code": "SERVICE_UNAVAILABLE"}
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth

        anchor, anchor_error = resolve_activity_anchor(
            requester,
            data.get("project"),
            data.get("community"),
            data.get("activity_source"),
            data.get("activity_row_id"),
        )
        if anchor_error:
            return anchor_error

        images, image_error = _bundle_images(data)
        if image_error:
            return image_error

        extract = AttendanceExtract.objects.create(
            community_id=data.get("community"),
            project_id=data.get("project"),
            activity_title=data["activity_title"],
            activity_location=data.get("activity_location", ""),
            activity_start=data.get("activity_start") or None,
            activity_end=data.get("activity_end") or None,
            activity_source=anchor["activity_source"],
            activity_row_id=anchor["activity_row_id"],
            state=ExtractState.UPLOADED,
            created_by=requester if getattr(requester, "pk", None) else None,
        )
        AttendanceExtractService._create_pages(requester, extract, images)
        queued = AttendanceExtractService._queue_pages(requester, extract, ip=ip)
        if not queued["success"]:
            # The extract row stays, carrying the reason: a sheet somebody photographed
            # must not vanish because the sidecar was down when they pressed the button.
            extract.refresh_from_db()
            return {**queued, "data": AttendanceExtractService._serialize(extract, detail=True)}

        AuditService.record(
            actor=requester,
            verb=AuditVerb.CREATE,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"source_images": images, "page_count": len(images), **queued["data"]},
            ip=ip,
        )
        extract.refresh_from_db()
        # The inline fallback (no broker) hands back a finished job, so land it now
        # rather than making the caller poll for something that already happened.
        AttendanceExtractService._collect(requester, extract)
        extract.refresh_from_db()
        return {"success": True, "message": "Digitizing the sheet.", "http_status": 202, "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester)}

    # -- read + collect ------------------------------------------------------ #
    @staticmethod
    def list_extracts(requester, community_id=None, state: str = "") -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = AttendanceExtract.objects.annotate(_page_count=Count("pages"))
        if community_id:
            qs = qs.filter(community_id=community_id)
        if state:
            qs = qs.filter(state=state)
        # Only sheets in the caller's area (phase 50) — the list was instance-wide.
        from projects.services import CommunityService

        anchored = {str(c) for c in qs.exclude(community_id__isnull=True).values_list("community_id", flat=True).distinct()}
        visible = CommunityService.in_scope_ids(requester, anchored)
        qs = qs.filter(Q(community_id__isnull=True) | Q(community_id__in=visible))
        extracts = list(qs.order_by("-created_at"))
        # The list collects too, not just the detail view. This is where somebody waits
        # for a transcription, so a job that has finished — or failed — has to show it
        # here; otherwise a failed extraction reads as "still reading" forever and the
        # only way to discover the truth is to open a sheet that looks unfinished. Bounded
        # work: only rows still in flight are polled, and there are rarely more than a few.
        # A bundle whose *page* is mid-read counts as in flight even when the bundle
        # itself reads as reviewable (phase 41) — otherwise a late page lands only when
        # somebody happens to open the sheet.
        awaited = set(
            AttendanceExtractPage.objects.filter(
                extract_id__in=[extract.id for extract in extracts],
                state=ExtractPageState.EXTRACTING,
            ).values_list("extract_id", flat=True)
        )
        in_flight = [extract for extract in extracts if extract.state in (ExtractState.UPLOADED, ExtractState.EXTRACTING) or extract.id in awaited]
        if in_flight:
            for extract in in_flight:
                AttendanceExtractService._collect(requester, extract)
            refreshed = {str(e.id): e for e in AttendanceExtract.objects.filter(id__in=[e.id for e in in_flight])}
            extracts = [refreshed.get(str(extract.id), extract) for extract in extracts]
        return {"success": True, "message": "Attendance extracts.", "data": [AttendanceExtractService._serialize(e) for e in extracts]}

    @staticmethod
    def for_activity(requester, community_id, activity_source, activity_row_ids) -> dict:
        """Every attendance sheet *about* one planned activity — photographed bundles in
        any state, plus sessions typed in with no photograph — for the activity's MOV
        gallery (phase 50).

        Community-scoped (W-SYS-002): an out-of-scope community reads as nothing, as
        `sessions_for_activity` does. Each item carries its pages as media ids, never
        URLs — the caller signs what it shows, through the media seam.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        if _community(requester, community_id) is None:
            return {"success": False, "message": "That community is outside your assigned area.", "error_code": "FORBIDDEN"}
        ids = [str(r) for r in (activity_row_ids or []) if r]
        if activity_source not in PLANNED_ACTIVITY_SOURCES or not ids:
            return {"success": True, "message": "No sheets for this activity.", "data": []}
        extracts = list(
            AttendanceExtract.objects.filter(community_id=community_id, activity_source=activity_source, activity_row_id__in=ids).exclude(state=ExtractState.REJECTED).order_by("-created_at")
        )
        in_flight = [e for e in extracts if e.state in (ExtractState.UPLOADED, ExtractState.EXTRACTING)]
        for extract in in_flight:
            if extract.state == ExtractState.EXTRACTING:
                AttendanceExtractService._collect(requester, extract)
                extract.refresh_from_db()
        pages: dict = {}
        for page in AttendanceExtractPage.objects.filter(extract_id__in=[e.id for e in extracts]).order_by("page_number").values("extract_id", "page_number", "source_image_id"):
            pages.setdefault(str(page["extract_id"]), []).append({"page_number": page["page_number"], "media_id": str(page["source_image_id"])})
        items = [
            {
                "kind": "attendance_extract",
                "id": str(e.id),
                "extract_id": str(e.id),
                "session_id": str(e.committed_session_id) if e.committed_session_id else None,
                "activity_title": e.activity_title,
                "date": _iso(e.activity_start),
                "state": e.state,
                "state_label": e.get_state_display(),
                "processed": e.state in (ExtractState.READY_FOR_REVIEW, ExtractState.COMMITTED) or bool(e.cells),
                "row_count": len(e.cells or []),
                "pages": pages.get(str(e.id), []),
                "created_at": e.created_at.isoformat(),
            }
            for e in extracts
        ]
        claimed = {e.committed_session_id for e in extracts if e.committed_session_id}
        typed = AttendanceSession.objects.filter(community_id=community_id, activity_source=activity_source, activity_row_id__in=ids).exclude(id__in=claimed)
        for session in typed.annotate(row_count=Count("attendees")).order_by("-activity_start"):
            items.append(
                {
                    "kind": "attendance_session",
                    "id": str(session.id),
                    "extract_id": str(session.extract_id) if session.extract_id else None,
                    "session_id": str(session.id),
                    "activity_title": session.activity_title,
                    "date": _iso(session.activity_start),
                    "state": "committed",
                    "state_label": "Typed in",
                    "processed": True,
                    "row_count": session.row_count,
                    "pages": [],
                    "created_at": session.created_at.isoformat(),
                }
            )
        return {"success": True, "message": "Attendance sheets for this activity.", "data": items}

    @staticmethod
    def get(requester, extract_id) -> dict:
        """Detail, collecting the transcription if the job has finished since last read
        (the poll the Studio's draft collection established — the gateway sits below
        this module and cannot push)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        extract = AttendanceExtract.objects.filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        AttendanceExtractService._collect(requester, extract)
        extract.refresh_from_db()
        return {"success": True, "message": "Attendance extract.", "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester)}

    @staticmethod
    @transaction.atomic
    def _collect(requester, extract: AttendanceExtract) -> None:
        """Land every finished page job onto the extract row (phase 41).

        Idempotent and silent: called on every read, does nothing unless a page's job
        has moved. Per page rather than per bundle, and that is what makes a partly-read
        bundle useful — fifteen pages that landed are reviewable while page 9 is
        retried, instead of the whole sheet waiting on its worst photograph.

        A page's rows **replace only that page's rows**. Everything else, including the
        reviewer's visits and edits on other pages, is left exactly where it was: this
        is the guarantee that re-reading page 7 of sixteen costs page 7.
        """
        from ai_gateway.enums import DraftStatus
        from ai_gateway.services import AIGatewayService

        # `ready_for_review` is included since phase 41: a bundle under review can have
        # a late page still being read, and its rows have to land like any other.
        if extract.state not in (ExtractState.UPLOADED, ExtractState.EXTRACTING, ExtractState.READY_FOR_REVIEW):
            return
        pending = [page for page in extract.pages.all() if page.state == ExtractPageState.EXTRACTING and page.job_id]
        if pending:
            fetched = AIGatewayService.jobs(requester, permission=Permission.MANAGE_MONITORING, job_ids=[page.job_id for page in pending])
            if not fetched["success"]:
                return
            jobs = {str(job["id"]): job for job in (fetched["data"]["jobs"] or [])}
            locked = AttendanceExtract.objects.select_for_update().filter(id=extract.id).first()
            if not locked:
                return
            landed = False
            for page in pending:
                job = jobs.get(str(page.job_id))
                if not job or job["status"] not in (DraftStatus.DONE, DraftStatus.FAILED):
                    continue
                AttendanceExtractService._land_page(locked, page, job)
                landed = True
            if landed:
                AttendanceExtractService._settle(locked)
            extract.refresh_from_db()
            return
        # No page is out. Settle anyway: a bundle whose last page failed to queue has
        # to stop reading as "extracting", or it waits for a job that will never land.
        if extract.pages.exists() and not extract.pages.filter(state__in=(ExtractPageState.UPLOADED, ExtractPageState.EXTRACTING)).exists():
            AttendanceExtractService._settle(extract)
            extract.refresh_from_db()

    @staticmethod
    def _land_page(extract: AttendanceExtract, page: AttendanceExtractPage, job: dict) -> None:
        """One finished page job → that page's rows on the bundle."""
        from ai_gateway.enums import DraftStatus

        page.preprocessing = job.get("preprocessing") or {}
        page.model_tag = job.get("model_tag") or page.model_tag
        page.prompt_version = job.get("prompt_version") or page.prompt_version
        if job["status"] == DraftStatus.FAILED:
            page.state = ExtractPageState.FAILED
            page.error = (job.get("error") or "The model could not read this image.")[:500]
            page.save(update_fields=["state", "error", "preprocessing", "model_tag", "prompt_version", "updated_at"])
            return

        result = job.get("result") or {}
        fresh = [AttendanceExtractService._row_from_extraction(row, page, position) for position, row in enumerate(result.get("rows") or [])]
        kept = [row for row in (extract.cells or []) if str(row.get("page") or "") != str(page.id)]
        extract.cells = AttendanceExtractService._ordered([*kept, *fresh])
        extract.header = AttendanceExtractService._merge_header(extract.header or {}, result.get("header") or {}, page.page_number)
        page.state = ExtractPageState.EXTRACTED
        page.error = ""
        page.save(update_fields=["state", "error", "preprocessing", "model_tag", "prompt_version", "updated_at"])
        extract.save(update_fields=["cells", "header", "updated_at"])

    @staticmethod
    def _merge_header(current: dict, incoming: dict, page_number: int) -> dict:
        """The bundle's stated totals, gathered across its pages.

        Later pages win, because a continuation sheet that prints a total prints it on
        the last page — the earlier pages either repeat the header blank or carry a
        running figure, and neither is the bundle's total. A page that states nothing
        overwrites nothing. On the Dambam form no page states anything, and this
        correctly leaves the header empty rather than inventing a total to check against.
        """
        merged = dict(current)
        for key, cell in (incoming or {}).items():
            value = (cell or {}).get("value")
            if value in (None, ""):
                continue
            held = merged.get(key) or {}
            if int(held.get("page_number") or 0) > page_number:
                continue
            merged[key] = {**cell, "page_number": page_number}
        return merged

    @staticmethod
    def _row_from_extraction(row: dict, page: AttendanceExtractPage = None, position: int = 0) -> dict:
        """One transcribed row → one review row.

        `extracted` freezes the model's value beside the live one. Every later edit
        overwrites `value` and leaves `extracted` alone, which is what makes the commit
        diff a measurement rather than a guess.

        The page it came off is stamped on it, because that is what the review screen
        needs to put the right photograph in front of a reviewer checking row 137, and
        what the sequence validators need to tell a gap inside a page from a page that
        went missing.
        """
        cells = {}
        for column in ATTENDANCE_EXTRACT_COLUMNS:
            key = column["key"]
            cell = (row.get("cells") or {}).get(key) or {}
            cells[key] = {"value": cell.get("value"), "confidence": cell.get("confidence", 0.0), "extracted": cell.get("value"), "edited": False}
        return {
            "row_id": rowlib_uuid(),
            "index": int(row.get("index") or 0),
            "page": str(page.id) if page else None,
            "page_number": page.page_number if page else 1,
            # The model's own order within the page. `index` is recomputed as the
            # bundle-wide position once every page has landed.
            "page_row_index": int(row.get("index") if row.get("index") is not None else position),
            "cells": cells,
            "visited_at": None,
        }

    @staticmethod
    def _settle(extract: AttendanceExtract) -> None:
        """The bundle's state, derived from its pages' states.

        A bundle is reviewable when nothing is still out and at least one page was read.
        Everything failing is a failed bundle, with the first page's reason on it —
        anything else would leave a reviewer looking at an empty grid with no
        explanation and no button.
        """
        pages = list(extract.pages.all())
        if not pages:
            return
        if any(page.state in (ExtractPageState.UPLOADED, ExtractPageState.EXTRACTING) for page in pages):
            return
        read = [page for page in pages if page.state == ExtractPageState.EXTRACTED]
        if not read:
            failed = next((page for page in pages if page.error), None)
            AttendanceExtract.objects.filter(id=extract.id).update(
                state=ExtractState.FAILED,
                error=(failed.error if failed else "The model could not read this bundle.")[:500],
            )
            return
        first = read[0]
        AttendanceExtract.objects.filter(id=extract.id).update(
            state=ExtractState.READY_FOR_REVIEW,
            cells=extract.cells or [],
            header=extract.header or {},
            flags=extracts.validate(
                extract.cells or [],
                extract.header or {},
                previous=extract.flags or [],
                pages=[{"page_number": page.page_number, "state": page.state} for page in pages],
            ),
            preprocessing=first.preprocessing or {},
            model_tag=first.model_tag or extract.model_tag,
            prompt_version=first.prompt_version or extract.prompt_version,
            error="",
        )

    # -- review -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def save_review(requester, extract_id, data: dict, ip=None) -> dict:
        """Apply the reviewer's corrections and visits (FR-W-062 step 3).

        Rows arrive as the full list in display order: a row the model invented is
        left out, a row it missed is sent without a `row_id`. That is deliberately
        blunt — a photographed sheet is reviewed as a whole page, not patched cell by
        cell, and the row-count validator exists precisely because rows go missing.

        **Editing a cell is a visit.** A reviewer who corrects a flagged cell has
        looked at it, and asking them to also tick it would teach them to tick
        everything. What still needs an explicit visit is the cell they decided to
        leave alone — that is the case P-ADR-007 is about.

        **`UPLOADED` is editable too, and that is what makes a device-parked sheet
        usable.** A sheet a handset parked (`park`) has no transcription at all, so the
        reviewer starts from an empty page and types the rows in from the photograph —
        which on an instance without Tier B is the *only* path, and on one with Tier B
        is still the answer when the model cannot read a sheet. Saving a review moves
        it to `READY_FOR_REVIEW`, so `commit` and its gate stay exactly as they were: a
        hand-typed row counts as visited because every cell on it was edited, and an
        empty one is refused by the same `MISSING_REQUIRED` rule that refuses a
        nameless row the model invented.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        if extract.state not in (ExtractState.READY_FOR_REVIEW, ExtractState.UPLOADED):
            return {"success": False, "message": f"This extract is {extract.get_state_display().lower()} and can no longer be edited.", "error_code": "INVALID_TRANSITION"}

        now = _extract_now()
        existing = {row["row_id"]: row for row in (extract.cells or [])}
        # Which page a hand-typed row belongs to. A reviewer entering a bundle types
        # into a page — the grid is per page even though it reads continuously — and a
        # row that named no page lands on the first one, which is the only page a
        # single-page sheet has.
        pages = {str(page.id): page.page_number for page in extract.pages.all()}
        default_page = next(iter(sorted(pages.items(), key=lambda item: item[1])), (None, 1))
        rows, edited_cells = [], set()
        if "rows" in data:
            # Present means "these are the rows now" — a row the model invented is left
            # out, a row it missed arrives without a `row_id`.
            for index, incoming in enumerate(data.get("rows") or []):
                row_id = str(incoming.get("row_id") or "")
                base = existing.get(row_id)
                row = AttendanceExtractService._apply_row(base, incoming, index, now, edited_cells, pages, default_page)
                rows.append(row)
            # The posted order *is* the display order, so the position within each page
            # is recounted from it rather than re-sorted into it. A reviewer who deleted
            # a row the model invented on page 3 must not watch the rows below reshuffle.
            seen_per_page: dict = {}
            for row in rows:
                key = row.get("page")
                row["page_row_index"] = seen_per_page.get(key, 0)
                seen_per_page[key] = row["page_row_index"] + 1
        else:
            # Absent means "I am not talking about the rows". Treating it as an empty
            # list let a client correcting only the stated total wipe the grid — which
            # on a sixteen-page bundle is 160 transcribed rows. Phase 40 found this on
            # the payment serializer; this one still had it.
            rows = list(extract.cells or [])

        header = dict(extract.header or {})
        if "stated_total" in data:
            total = data.get("stated_total")
            header["stated_total"] = {"value": int(total) if str(total or "").strip().isdigit() else None, "confidence": 1.0, "edited": True}

        # Re-validate from scratch, then restore visits: the rules must be evaluated
        # against what is on the sheet *now*, but a visit already paid for stays paid.
        flags = extracts.validate(rows, header, previous=extract.flags or [], pages=AttendanceExtractService._page_summaries(extract))
        visited_flag_ids = {str(flag_id) for flag_id in (data.get("visited_flags") or [])}
        visited_row_ids = {str(row_id) for row_id in (data.get("visited_rows") or [])}
        for row in rows:
            if row["row_id"] in visited_row_ids and not row.get("visited_at"):
                row["visited_at"] = now
        for flag in flags:
            edited = (flag.get("row_id"), flag.get("column")) in edited_cells
            if flag["id"] in visited_flag_ids or edited or (flag.get("row_id") and flag["row_id"] in visited_row_ids):
                flag["visited_at"] = flag.get("visited_at") or now

        extract.cells = rows
        extract.header = header
        extract.flags = flags
        fields = ["cells", "header", "flags", "updated_at"]
        if extract.state == ExtractState.UPLOADED:
            # A device-parked sheet becomes a reviewable one the moment somebody starts
            # entering it, so `commit` and `_review_gate` need no knowledge of where the
            # rows came from — a hand-typed page and a model-read page reach the lock
            # in the same state.
            extract.state = ExtractState.READY_FOR_REVIEW
            fields.append("state")
        extract.save(update_fields=fields)
        if edited_cells:
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type=_EXTRACT_ENTITY,
                entity_id=extract.id,
                metadata={"cells_edited": len(edited_cells), "rows": len(rows)},
                ip=ip,
            )
        return {"success": True, "message": "Review saved.", "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester)}

    @staticmethod
    def _apply_row(base, incoming: dict, index: int, now: str, edited_cells: set, pages: dict = None, default_page=(None, 1)) -> dict:
        """One row after the reviewer's edits, preserving the model's original values."""
        values = incoming.get("values") or {}
        pages = pages or {}
        # An existing row keeps its page; a new one takes the page it was typed into, or
        # the bundle's first page when the client named none.
        page = str((base or {}).get("page") or incoming.get("page") or default_page[0] or "") or None
        row = {
            "row_id": (base or {}).get("row_id") or rowlib_uuid(),
            "index": index,
            "page": page,
            "page_number": pages.get(page, (base or {}).get("page_number") or default_page[1]),
            # Recounted from the posted order by the caller, once every row is built.
            "page_row_index": (base or {}).get("page_row_index", index),
            "cells": {},
            "visited_at": (base or {}).get("visited_at"),
        }
        for column in ATTENDANCE_EXTRACT_COLUMNS:
            key, kind = column["key"], column["type"]
            cell = dict(((base or {}).get("cells") or {}).get(key) or {"value": None, "confidence": 0.0, "extracted": None, "edited": base is None})
            if key in values:
                new_value = AttendanceExtractService._coerce(values[key], kind)
                if not AttendanceExtractService._same(new_value, cell.get("value"), kind):
                    cell["value"] = new_value
                    cell["edited"] = True
                    edited_cells.add((row["row_id"], key))
                    row["visited_at"] = row.get("visited_at") or now
            row["cells"][key] = cell
        return row

    @staticmethod
    def _coerce(value, kind: str):
        if kind == "boolean":
            return bool(value)
        if kind == "number":
            return int(value) if str(value or "").strip().lstrip("-").isdigit() else None
        return str(value or "").strip()

    @staticmethod
    def _same(new_value, current, kind: str) -> bool:
        """Whether a posted cell actually changed anything.

        Round-tripping the whole grid is the normal case — the review screen posts every
        row on every save — so "changed" has to mean changed *on the page*, not changed
        in representation. An untouched empty cell arrives as `""` where the model left
        `null`, and counting that as an edit would auto-visit every row on the first
        save and quietly unlock the commit. It would also inflate the accuracy diff.
        """
        if kind == "boolean":
            return bool(new_value) == bool(current)
        if kind == "number":
            return new_value == current
        return str(new_value or "").strip() == str(current or "").strip()

    # -- commit -------------------------------------------------------------- #
    @staticmethod
    @transaction.atomic
    def commit(requester, extract_id, ip=None) -> dict:
        """Turn a reviewed transcription into a normal AttendanceSession (FR-W-062 step 4).

        Deliberately **not** a special write path: it calls the same
        `AttendanceService.create` the web grid calls, with `source=paper_extraction`.
        Everything downstream — MOV evidence links, GESI facts, REP-03 payment prefill
        — therefore works because it is the same table and the same rows, not because
        three call sites were each taught about paper sheets.
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        extract = AttendanceExtract.objects.select_for_update().filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        if extract.state == ExtractState.COMMITTED:
            return {"success": False, "message": "This sheet has already been committed.", "error_code": "INVALID_TRANSITION"}
        if extract.state != ExtractState.READY_FOR_REVIEW:
            return {"success": False, "message": "This sheet is not ready for review yet.", "error_code": "INVALID_TRANSITION"}

        rows = extract.cells or []
        if not rows:
            return {"success": False, "message": "This transcription has no rows to commit.", "error_code": "VALIDATION_ERROR"}

        gate = AttendanceExtractService._review_gate(rows, extract.flags or [])
        if gate:
            return gate

        session = AttendanceService.create(
            requester,
            {
                "community": str(extract.community_id) if extract.community_id else None,
                "project": str(extract.project_id) if extract.project_id else None,
                "activity_title": extract.activity_title,
                "activity_location": extract.activity_location,
                "activity_start": _iso(extract.activity_start),
                "activity_end": _iso(extract.activity_end),
                # The anchor the sheet was photographed under, carried through
                # verbatim: which activity a page was signed for is a fact about the
                # venue, not a judgement the reviewer gets to revise.
                "activity_source": extract.activity_source,
                "activity_row_id": str(extract.activity_row_id) if extract.activity_row_id else None,
                "attendees": [AttendanceExtractService._attendee(row) for row in rows],
            },
            ip=ip,
            source=AttendanceSource.PAPER_EXTRACTION,
        )
        if not session["success"]:
            return session

        diff = AttendanceExtractService._commit_diff(rows)
        AttendanceSession.objects.filter(id=session["data"]["id"]).update(extract_id=extract.id)
        extract.state = ExtractState.COMMITTED
        extract.committed_session_id = session["data"]["id"]
        extract.commit_diff = diff
        extract.reviewed_by = {
            "user": str(requester.pk) if getattr(requester, "pk", None) else None,
            "user_name": getattr(requester, "full_name", "") or getattr(requester, "email", "") or "",
            "at": _extract_now(),
        }
        extract.save(update_fields=["state", "committed_session", "commit_diff", "reviewed_by", "updated_at"])
        AuditService.record(
            actor=requester,
            verb=AuditVerb.REVIEW,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            # The full provenance chain P-ADR-007 asks for: every page's image, the
            # model, the instructions, the reviewer, and exactly which cells the human
            # changed. Every page, because on a bundle "which photograph is this row
            # from" is a question somebody will actually ask.
            metadata={
                "committed_session": session["data"]["id"],
                "source_images": [{"page_number": page.page_number, "image": str(page.source_image_id), "job": str(page.job_id) if page.job_id else None} for page in extract.pages.all()],
                "model_tag": extract.model_tag,
                "prompt_version": extract.prompt_version,
                "job": str(extract.job_id) if extract.job_id else None,
                "reviewed_by": extract.reviewed_by,
                "diff": diff,
            },
            ip=ip,
        )
        return {
            "success": True,
            "message": "Attendance session committed.",
            "http_status": 201,
            "data": {"extract": AttendanceExtractService._serialize(extract, detail=True, requester=requester), "session": session["data"]},
        }

    @staticmethod
    def _review_gate(rows: list, flags: list) -> Optional[dict]:
        """The commit lock (P-ADR-007). None means the reviewer may commit.

        Two conditions, and the first is the strong one:

          * **every row visited** — the mandatory full-sheet review. Flags alone are not
            enough, because the failure this feature actually has is a *confident*
            misread: "Ibrahin" at 0.88 carries no flag, so a flag-only lock would wave
            it through. A reviewer who has been down every row has seen it.
          * **every flag visited** — including the low-confidence highlights, which is
            what "highlight, never gate" means in practice: the flag cannot block a
            value the reviewer accepts, but it can insist they look.

        A missing required cell is refused outright: that is a deterministic data rule,
        not a judgement about the reading, and a nameless attendee is not a record.
        """
        unvisited_rows = [row for row in rows if not row.get("visited_at")]
        unvisited_flags = [flag for flag in flags if not flag.get("visited_at")]
        missing = [flag for flag in flags if flag.get("code") == ExtractFlagCode.MISSING_REQUIRED]
        if missing:
            return {
                "success": False,
                "message": f"{len(missing)} row(s) have no name. Type what the page says, or remove the row, before committing.",
                "error_code": "VALIDATION_ERROR",
                "data": {"blocking_flags": [flag["id"] for flag in missing]},
            }
        if unvisited_rows or unvisited_flags:
            parts = []
            if unvisited_rows:
                parts.append(f"{len(unvisited_rows)} row(s) not yet reviewed")
            if unvisited_flags:
                parts.append(f"{len(unvisited_flags)} flagged cell(s) not yet visited")
            return {
                "success": False,
                "message": "Every row and every flagged cell must be checked against the photograph before this sheet can be committed — " + ", ".join(parts) + ".",
                "error_code": "REVIEW_INCOMPLETE",
                "data": {
                    "unvisited_rows": [row["row_id"] for row in unvisited_rows],
                    "unvisited_flags": [flag["id"] for flag in unvisited_flags],
                },
            }
        return None

    @staticmethod
    def _attendee(row: dict) -> dict:
        """One review row → the same attendee dict the web grid posts."""
        cells = row.get("cells") or {}

        def value(key):
            return (cells.get(key) or {}).get("value")

        return {
            "full_name": str(value("full_name") or "").strip(),
            "sex": _normalized_sex(value("sex")),
            "special_need": bool(value("special_need")),
            "location_community": str(value("location_community") or "").strip(),
            "organization": str(value("organization") or "").strip(),
            "designation": str(value("designation") or "").strip(),
            "phone": str(value("phone") or "").strip(),
            "email": str(value("email") or "").strip(),
            "signature_present": bool(value("signature_present")),
        }

    @staticmethod
    def _commit_diff(rows: list) -> dict:
        """What the reviewer changed, cell by cell (W-MON04-100 provenance).

        Kept as data on the extract, not only in the audit metadata, because this is
        the feature's own accuracy measurement: over a few hundred committed sheets,
        `changes` is the answer to "is assisted transcription actually saving anyone
        time on real field sheets" (SAD §13.1).
        """
        changes = []
        for row in rows:
            for column, cell in (row.get("cells") or {}).items():
                original, final = cell.get("extracted"), cell.get("value")
                if cell.get("edited") and original != final:
                    changes.append({"row": row.get("index"), "column": column, "from": original, "to": final})
        return {"rows_committed": len(rows), "cells_edited": len(changes), "changes": changes}

    # -- reject -------------------------------------------------------------- #
    @staticmethod
    def reject(requester, extract_id, reason: str = "", ip=None) -> dict:
        """Refuse an unusable photograph (FR-W-062 alternate flow).

        No session is created, and the row is kept with the reason on it — that record
        *is* the notification: the requester finds the sheet they uploaded in the
        digitization list marked rejected, with what to fix, and a new photograph
        starts a new extract. (There is no notifications subsystem in v1; when one
        lands, this is the event it delivers.)
        """
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        extract = AttendanceExtract.objects.filter(id=extract_id).first()
        if not extract or _extract_out_of_scope(requester, extract):
            return {"success": False, "message": "Attendance extract not found.", "error_code": "NOT_FOUND"}
        if extract.state == ExtractState.COMMITTED:
            return {"success": False, "message": "This sheet has already been committed and cannot be rejected.", "error_code": "INVALID_TRANSITION"}

        extract.state = ExtractState.REJECTED
        extract.rejection_reason = (reason or "The photograph could not be read reliably; please re-photograph the sheet.")[:500]
        extract.reviewed_by = {
            "user": str(requester.pk) if getattr(requester, "pk", None) else None,
            "user_name": getattr(requester, "full_name", "") or getattr(requester, "email", "") or "",
            "at": _extract_now(),
        }
        extract.save(update_fields=["state", "rejection_reason", "reviewed_by", "updated_at"])
        AuditService.record(
            actor=requester,
            verb=AuditVerb.REVIEW,
            entity_type=_EXTRACT_ENTITY,
            entity_id=extract.id,
            metadata={"rejected": True, "reason": extract.rejection_reason, "requested_by": str(extract.created_by_id) if extract.created_by_id else None},
            ip=ip,
        )
        return {"success": True, "message": "Sheet rejected — the requester should re-photograph it.", "data": AttendanceExtractService._serialize(extract, detail=True, requester=requester)}


def _extract_now() -> str:
    from django.utils import timezone

    return timezone.now().isoformat()


# --------------------------------------------------------------------------- #
# Dashboard roll-up (W-DASH monitoring widgets) — read down by reporting
# --------------------------------------------------------------------------- #
class MonitoringDashboardService:
    """Per-project monitoring aggregates for the dashboard. Composed by
    reporting (top layer) via this service — monitoring never imports reporting.
    Scoped to the requester's communities (geo/project scope of projects)."""

    @staticmethod
    def project_summary(requester, project_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from projects.services import CommunityService

        scoped = CommunityService.list_communities(requester, project_id=project_id)
        community_ids = [c["id"] for c in scoped["data"]] if scoped["success"] else []

        # One read of the vocabulary for the whole sweep, not one per tracker.
        from refdata.services import option_code_order

        status_order = option_code_order("plan_activity_status")
        tracker_rollup = {code: 0 for code in status_order}
        for model in (ImplementationTracker, TransitionTracker):
            for tracker in model.objects.filter(community_id__in=community_ids):
                for k, v in _status_rollup(tracker.rows, order=status_order).items():
                    tracker_rollup[k] = tracker_rollup.get(k, 0) + v

        visits = SupervisionVisit.objects.filter(community_id__in=community_ids)
        open_follow_ups = 0
        for v in visits:
            open_follow_ups += len(_open_follow_ups(v.focus_areas))

        sessions = AttendanceSession.objects.filter(community_id__in=community_ids)
        attendees = AttendanceRow.objects.filter(session__community_id__in=community_ids).count()

        return {
            "success": True,
            "message": "Monitoring summary.",
            "data": {
                "tracker_rows": tracker_rollup,
                "supervision_visits": visits.count(),
                "open_follow_ups": open_follow_ups,
                "attendance_sessions": sessions.count(),
                "attendees": attendees,
            },
        }


# --------------------------------------------------------------------------- #
# Facts seam (W-REP-002) — period-windowed, approved-only reads for Reporting
# --------------------------------------------------------------------------- #
# The Reporting component's facts builders need this module's data windowed to a
# report period (ADD-REP §1.2). These are the public read seam — the
# `execution_days_for_project` precedent: raw payloads (no envelope) for a caller
# that has already authorized, scoped to the caller's communities. `reporting`
# sits above `monitoring` and composes them; monitoring never imports reporting.
#
# Everything here is approved-only by construction: living-tracker rows and
# web-entered sessions ARE the official record, and every mobile-captured source
# (MON-02/04, REP-06/07) exists in these tables only because its submission was
# approved — the materializer is the sole writer (§7.5).
def _window_q(date_field: str, period_start, period_end):
    """Is a record inside the report period? It counts on its own activity/visit
    date when it has one, falling back to its capture date so an undated record is
    still attributable to exactly one period."""
    from django.db.models import Q

    return Q(**{f"{date_field}__gte": period_start, f"{date_field}__lte": period_end}) | Q(
        **{f"{date_field}__isnull": True, "created_at__date__gte": period_start, "created_at__date__lte": period_end}
    )


class MonitoringFactsService:
    """Deterministic period slices of the monitoring record set, for the Reporting
    facts builders (W-REP-002). Every method takes the caller (for scope) plus a
    project and an inclusive date window, and returns plain sorted data."""

    @staticmethod
    def _community_names(requester, project_id) -> dict:
        from projects.services import CommunityService

        scoped = CommunityService.list_communities(requester, project_id=project_id)
        return {c["id"]: c["settlement_name"] for c in (scoped["data"] if scoped["success"] else [])}

    @staticmethod
    def _row_date(value):
        """A row's free-text date column as a `date`, or None. Tracker columns are
        JSONB strings a user may leave blank or partially filled."""
        from datetime import date

        text = str(value or "").strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None

    @staticmethod
    def tracker_activities(requester, project_id, period_start, period_end) -> list:
        """MON-01 rows belonging to the period (ADD-REP §1.2 'Activities tables').

        A row counts as in-period when any of these holds:
          * it has a `TrackerRowChange` inside the window — the workbook's
            "updated in period";
          * its own start/end dates overlap the window. Field data is often typed
            up days later, so an activity dated inside the week belongs to that
            week's report even if nobody touched the row during it;
          * it carries no dates at all and its tracker was created in the window
            (freshly seeded rows are that period's plan).

        A row dated outside the window is excluded unless it was actually edited
        inside it — an activity scheduled for September is not this week's news.
        Ordered by community then activity so the document is stable.
        """
        names = MonitoringFactsService._community_names(requester, project_id)
        out = []
        for tracker in ImplementationTracker.objects.filter(community_id__in=list(names)).order_by("community_id", "created_at"):
            seeded_in_period = period_start <= tracker.created_at.date() <= period_end
            changed = set(
                TrackerRowChange.objects.filter(
                    tracker_kind=TrackerKind.IMPLEMENTATION,
                    tracker_id=tracker.id,
                    created_at__date__gte=period_start,
                    created_at__date__lte=period_end,
                ).values_list("row_id", flat=True)
            )
            changed = {str(row_id) for row_id in changed}
            for row in tracker.rows or []:
                start = MonitoringFactsService._row_date(row.get("start_date"))
                end = MonitoringFactsService._row_date(row.get("end_date"))
                if start or end:
                    lo, hi = (start or end), (end or start)
                    dated_in_period = lo <= period_end and hi >= period_start
                else:
                    dated_in_period = seeded_in_period
                if not (dated_in_period or str(row.get("row_id")) in changed):
                    continue
                out.append(
                    {
                        "row_id": str(row.get("row_id") or ""),
                        "community": str(tracker.community_id),
                        "community_name": names.get(str(tracker.community_id), ""),
                        "activity": row.get("activity", ""),
                        "activity_description": row.get("activity_description", ""),
                        "objective": row.get("objective", ""),
                        "start_date": row.get("start_date", ""),
                        "end_date": row.get("end_date", ""),
                        "status": row.get("status", ""),
                        "responsible": row.get("responsible", ""),
                        "mov": row.get("mov", ""),
                        "comments": row.get("comments", ""),
                        "updated_in_period": str(row.get("row_id")) in changed,
                    }
                )
        return sorted(out, key=lambda r: (r["community_name"], r["activity"], r["row_id"]))

    @staticmethod
    def _iter_tracker_rows(requester, project_id):
        """(tracker, row, community_names) for every MON-01 row the caller can see on
        this project. Scoping is by community, so an out-of-scope row is never
        yielded — the basis of both the row lookup and the activity picker."""
        names = MonitoringFactsService._community_names(requester, project_id)
        for tracker in ImplementationTracker.objects.filter(community_id__in=list(names)).order_by("community_id", "created_at"):
            for row in tracker.rows or []:
                yield tracker, row, names

    @staticmethod
    def tracker_row_options(requester, project_id) -> list:
        """Selectable MON-01 activities for the project — the REP-05 activity picker.

        Deliberately unwindowed: an activity report is authored for the activity, and
        the reporting period follows from it rather than filtering it.
        """
        out = [
            {
                "row_id": str(row.get("row_id") or ""),
                "activity": row.get("activity", ""),
                "community": str(tracker.community_id),
                "community_name": names.get(str(tracker.community_id), ""),
                "start_date": row.get("start_date", ""),
                "end_date": row.get("end_date", ""),
                "status": row.get("status", ""),
            }
            for tracker, row, names in MonitoringFactsService._iter_tracker_rows(requester, project_id)
            if row.get("row_id")
        ]
        return sorted(out, key=lambda r: (r["community_name"], r["start_date"] or "", r["activity"], r["row_id"]))

    @staticmethod
    def transition_row_options(requester, project_id) -> list:
        """Selectable MON-03 roadmap activities for the project.

        The counterpart to `tracker_row_options`, and shaped identically so one
        picker can render either list. A roadmap row carries a single
        `activity_date`, which fills both ends of the range rather than leaving the
        picker with a blank column to explain.
        """
        names = MonitoringFactsService._community_names(requester, project_id)
        out = [
            {
                "row_id": str(row.get("row_id") or ""),
                "activity": row.get("activity", ""),
                "community": str(tracker.community_id),
                "community_name": names.get(str(tracker.community_id), ""),
                "start_date": row.get("activity_date", ""),
                "end_date": row.get("activity_date", ""),
                "status": row.get("status", ""),
            }
            for tracker in TransitionTracker.objects.filter(community_id__in=list(names)).order_by("community_id", "created_at")
            for row in tracker.rows or []
            if row.get("row_id")
        ]
        return sorted(out, key=lambda r: (r["community_name"], r["start_date"] or "", r["activity"], r["row_id"]))

    @staticmethod
    def activity_row_options(requester, project_id, community_id=None) -> dict:
        """Both plan vocabularies at once, keyed by `ActivitySource` code — what a
        picker needs to offer "where does this activity come from?".

        Keyed by the source code rather than returned as one flat list because the
        code is what gets *stored*: a caller that had to infer the source from which
        list a row came out of would be re-deriving something the picker already knew.
        `unplanned` is absent by construction — it names no rows.
        """
        options = {
            ActivitySource.ACTION_PLAN.value: MonitoringFactsService.tracker_row_options(requester, project_id),
            ActivitySource.TRANSITION_ROADMAP.value: MonitoringFactsService.transition_row_options(requester, project_id),
        }
        if community_id is not None:
            wanted = str(community_id)
            options = {k: [r for r in v if r["community"] == wanted] for k, v in options.items()}
        return options

    @staticmethod
    def activity_row(requester, project_id, source, row_id) -> Optional[dict]:
        """One plan row by `(source, row_id)` — the anchor lookup, dispatched.

        `unplanned` resolves to None without a query: it names no row, and asking
        either tracker for one would be a lookup whose only honest answer is "there
        was never anything to find".
        """
        if source == ActivitySource.ACTION_PLAN:
            return MonitoringFactsService.tracker_row(requester, project_id, row_id)
        if source == ActivitySource.TRANSITION_ROADMAP:
            return MonitoringFactsService.transition_row(requester, project_id, row_id)
        return None

    @staticmethod
    def tracker_row_ids_for(requester, community_id, activity_source, row_id) -> list:
        """The tracker row ids an activity is anchored by, from either id a caller holds
        (phase 50).

        Evidence is anchored to the **tracker** row (MON-01 / MON-03), but the plan grid
        a manager is looking at holds the **plan** row (MOB-08 / MOB-18), and the two are
        linked by the tracker's `source_link.plan_row_id`. Accepting either means a row
        menu on the plan and one on the tracker open the same gallery. Returns `[]` for an
        out-of-scope community or a row nobody tracks.
        """
        if activity_source not in PLANNED_ACTIVITY_SOURCES or not row_id or _community(requester, community_id) is None:
            return []
        model = ImplementationTracker if activity_source == ActivitySource.ACTION_PLAN else TransitionTracker
        tracker = model.objects.filter(community_id=community_id).first()
        if not tracker:
            return []
        wanted = str(row_id)
        return [
            str(row.get("row_id"))
            for row in (tracker.rows or [])
            if row.get("row_id") and (str(row.get("row_id")) == wanted or str((row.get("source_link") or {}).get("plan_row_id") or "") == wanted)
        ]

    @staticmethod
    def tracker_row(requester, project_id, row_id) -> Optional[dict]:
        """One MON-01 row by `row_id`, with the community context a per-activity
        report headers itself from (REP-05 `activity` → `header`).

        Scoped like every other seam here: the row is only found inside a community
        the caller can see, so an out-of-scope activity reads as missing rather than
        leaking. Returns None when there is no such row.
        """
        target = str(row_id)
        for tracker, row, names in MonitoringFactsService._iter_tracker_rows(requester, project_id):
            if str(row.get("row_id")) == target:
                return {
                    "row_id": target,
                    "tracker": str(tracker.id),
                    "community": str(tracker.community_id),
                    "community_name": names.get(str(tracker.community_id), ""),
                    "activity_location": tracker.activity_location,
                    "organization_name": tracker.organization_name,
                    "activity": row.get("activity", ""),
                    "activity_description": row.get("activity_description", ""),
                    "objective": row.get("objective", ""),
                    "start_date": row.get("start_date", ""),
                    "end_date": row.get("end_date", ""),
                    "status": row.get("status", ""),
                    "frequency_of_reporting": row.get("frequency_of_reporting", ""),
                    "responsible": row.get("responsible", ""),
                    "mov": row.get("mov", ""),
                    "comments": row.get("comments", ""),
                }
        return None

    @staticmethod
    def transition_row(requester, project_id, row_id) -> Optional[dict]:
        """One MON-03 row by `row_id`, shaped like `tracker_row` so a REP-05 report
        anchored to a Transition Road Map activity headers itself the same way
        (W-REP-008). A roadmap row has one date and a month-range timeline rather
        than start/end, so `start_date`/`end_date` both carry `activity_date` and the
        timeline rides alongside. Scoped by community like every read here."""
        target = str(row_id)
        names = MonitoringFactsService._community_names(requester, project_id)
        for tracker in TransitionTracker.objects.filter(community_id__in=list(names)).order_by("community_id", "created_at"):
            for row in tracker.rows or []:
                if str(row.get("row_id")) != target:
                    continue
                return {
                    "row_id": target,
                    "tracker": str(tracker.id),
                    "tracker_kind": "transition",
                    "community": str(tracker.community_id),
                    "community_name": names.get(str(tracker.community_id), ""),
                    "activity": row.get("activity", ""),
                    "activity_date": row.get("activity_date", ""),
                    "start_date": row.get("activity_date", ""),
                    "end_date": row.get("activity_date", ""),
                    "status": row.get("status", ""),
                    "responsible": row.get("responsible", ""),
                    "follow_up_action": row.get("follow_up_action", ""),
                    "timeline": row.get("timeline", ""),
                    "comments": "",
                }
        return None

    @staticmethod
    def transition_deliverables(requester, project_id, community_id=None) -> list:
        """MON-03 transition-tracker rows as handover deliverables (REP-04
        `deliverables`, ADD-REP §1.2 "MON-03 transition tracker completed activities").

        Deliberately **not** period-windowed: a handover closes a transition phase,
        so the deliverable list is everything the tracker holds, with `completed`
        marked. The report's grid decides what to show; filtering to a month here
        would silently drop deliverables handed over earlier.

        MOB-18 roadmap rows already seed these trackers (the MON-03 prefill path), so
        reading the tracker covers both sources the spec names.
        """
        names = MonitoringFactsService._community_names(requester, project_id)
        if community_id is not None:
            names = {k: v for k, v in names.items() if k == str(community_id)}
        out = []
        for tracker in TransitionTracker.objects.filter(community_id__in=list(names)).order_by("community_id", "created_at"):
            for row in tracker.rows or []:
                activity = (row.get("activity") or "").strip()
                if not activity:
                    continue
                out.append(
                    {
                        "row_id": str(row.get("row_id") or ""),
                        "community": str(tracker.community_id),
                        "community_name": names.get(str(tracker.community_id), ""),
                        "deliverable": activity,
                        "activity_date": row.get("activity_date", ""),
                        "status": row.get("status", ""),
                        "completed": (row.get("status") or "").strip().lower() == "completed",
                        "responsible": row.get("responsible", ""),
                        "follow_up_action": row.get("follow_up_action", ""),
                        "timeline": row.get("timeline", ""),
                    }
                )
        # Dated deliverables read as a timeline; undated ones trail rather than
        # leading, which is what an empty string would otherwise do.
        return sorted(out, key=lambda r: (r["community_name"], not r["activity_date"], r["activity_date"], r["deliverable"], r["row_id"]))

    @staticmethod
    def _sheet_pages(session_qs) -> dict:
        """`{extract_id: [{page_number, media_id}, …]}` for the sessions in `qs`.

        Soft references only — the page rows hold `source_image_id`, never the bytes
        (P-ADR-008) — so this stays a cheap id lookup and the reader that needs the
        image resolves it through the media seam when it actually prints one.
        """
        extract_ids = [e for e in session_qs.values_list("extract_id", flat=True) if e]
        if not extract_ids:
            return {}
        pages: dict = {}
        for page in AttendanceExtractPage.objects.filter(extract_id__in=extract_ids).order_by("page_number", "created_at").values("extract_id", "page_number", "source_image_id"):
            pages.setdefault(str(page["extract_id"]), []).append({"page_number": page["page_number"], "media_id": str(page["source_image_id"])})
        return pages

    @staticmethod
    def attendance_facts(requester, project_id, period_start, period_end, community_id=None, session_ids=None) -> dict:
        """AttendanceRow GESI aggregates for the period (ADD-REP §1.2 'Participants
        & GESI counts'): total, by sex, special-need vs not — plus the sessions
        themselves as MOV evidence candidates.

        Each session carries its **own** splits as well as the project totals, so a
        caller narrowing to one community (a community-scoped weekly report) can
        re-aggregate real GESI figures instead of losing them.

        `community_id` restricts the whole aggregate to one community — REP-05's GESI
        block counts the participants of a single activity, not the project's.

        `session_ids` replaces the date window with an explicit list, which is what an
        **anchored** activity report needs: its sessions are the ones filed against
        its plan row (W-MON-04-040), and a session that ran a fortnight late is still
        its session. Community scoping still applies, so naming an id the caller may
        not see buys nothing.
        """
        from django.db.models import Q

        names = MonitoringFactsService._community_names(requester, project_id)
        if community_id is not None:
            # An out-of-scope community must read as empty, never as the project.
            names = {k: v for k, v in names.items() if k == str(community_id)}
            qs = AttendanceSession.objects.filter(community_id__in=list(names))
        else:
            # A session whose community reference never resolved still belongs to its
            # project, so it must not vanish from the project's participant counts.
            qs = AttendanceSession.objects.filter(Q(community_id__in=list(names)) | Q(community_id__isnull=True, project_id=project_id))
        if session_ids is None:
            qs = qs.filter(_window_q("activity_start", period_start, period_end))
        else:
            qs = qs.filter(id__in=list(session_ids))
        # The photographed pages each session was digitized from (phase 41: a CoMM-R
        # register is a bundle, not a photograph). Batched into one query rather than
        # read per session: the Dambam bundle is sixteen pages for one activity, and a
        # project-wide weekly report walks every session in its period.
        sheet_pages = MonitoringFactsService._sheet_pages(qs)
        sessions, by_sex = [], {"female": 0, "male": 0, "unspecified": 0}
        # The REP-05 workbook's 2×2 (W-REP-008): special-need × sex.
        matrix = {"non_disability": {"female": 0, "male": 0, "unspecified": 0}, "disability": {"female": 0, "male": 0, "unspecified": 0}}
        total = special_need = 0
        for session in qs.order_by("activity_start", "created_at", "id"):
            rows = list(session.attendees.all())
            session_by_sex = {"female": 0, "male": 0, "unspecified": 0}
            session_special_need = 0
            for row in rows:
                key = row.sex if row.sex in session_by_sex else "unspecified"
                session_by_sex[key] += 1
                session_special_need += 1 if row.special_need else 0
                matrix["disability" if row.special_need else "non_disability"][key] += 1
            total += len(rows)
            special_need += session_special_need
            for key, count in session_by_sex.items():
                by_sex[key] += count
            sessions.append(
                {
                    "id": str(session.id),
                    "activity_title": session.activity_title,
                    "activity_location": session.activity_location,
                    "activity_start": _iso(session.activity_start),
                    "community": str(session.community_id) if session.community_id else None,
                    "community_name": names.get(str(session.community_id), ""),
                    "attendees": len(rows),
                    "by_sex": session_by_sex,
                    "special_need": session_special_need,
                    "source": session.source,
                    "activity_source": session.activity_source,
                    "activity_row_id": str(session.activity_row_id) if session.activity_row_id else None,
                    # The attendee roster, so the MOV table in the Word/PDF export
                    # prints from the immutable facts document rather than querying
                    # attendance at render time with a requester it does not have.
                    # The sheet itself, beside the roster read off it: a cited MOV
                    # prints as the photographed page as well as the transcription,
                    # so a reader can check the one against the other.
                    "sheet_images": sheet_pages.get(str(session.extract_id), []) if session.extract_id else [],
                    "attendee_rows": [
                        {
                            "full_name": row.full_name,
                            "sex": row.sex,
                            "designation": row.designation,
                            "organization": row.organization,
                            "phone": row.phone,
                            "signature_present": row.signature_present,
                        }
                        for row in rows
                    ],
                }
            )
        return {
            "sessions": sessions,
            "session_count": len(sessions),
            "total": total,
            "by_sex": by_sex,
            "special_need": special_need,
            "without_special_need": total - special_need,
            "matrix": matrix,
        }

    @staticmethod
    def supervision_facts(requester, project_id, period_start, period_end) -> dict:
        """MON-02 rows for the period, split into the two prose sources the weekly
        template needs: community feedback and challenges/mitigations (ADD-REP
        §1.2 'Community feedback / challenges')."""
        names = MonitoringFactsService._community_names(requester, project_id)
        qs = SupervisionVisit.objects.filter(community_id__in=list(names)).filter(_window_q("visit_date", period_start, period_end))
        feedback, challenges, visits = [], [], []
        for visit in qs.order_by("visit_date", "created_at", "id"):
            visits.append(
                {
                    "id": str(visit.id),
                    "visit_date": _iso(visit.visit_date),
                    "community": str(visit.community_id),
                    "community_name": names.get(str(visit.community_id), ""),
                    "supervisors": visit.supervisors,
                    "general_comments": visit.general_comments,
                }
            )
            for fa in visit.focus_areas or []:
                note = {
                    "visit": str(visit.id),
                    "visit_date": _iso(visit.visit_date),
                    "community_name": names.get(str(visit.community_id), ""),
                    "area": fa.get("area", ""),
                    "label": fa.get("label", ""),
                    "status": fa.get("status", ""),
                    "observations": (fa.get("observations") or "").strip(),
                    "follow_up_action": (fa.get("follow_up_action") or "").strip(),
                }
                if not (note["observations"] or note["follow_up_action"]):
                    continue
                if fa.get("area") in ("challenges_encountered", "mitigations"):
                    challenges.append(note)
                elif fa.get("area") == "community_feedback_captured":
                    feedback.append(note)
        return {"visits": visits, "visit_count": len(visits), "feedback": feedback, "challenges": challenges}

    @staticmethod
    def campaign_facts(requester, project_id, period_start, period_end) -> dict:
        """Approved REP-07 tally actuals for the period — the 'achieved' side of
        planned-target-vs-achieved (ADD-REP §1.2). Unapproved tallies do not exist
        as rows, so this is approved-only by construction."""
        qs = _scoped_campaign(requester, TallySheet.objects.filter(project_id=project_id, implementation_date__gte=period_start, implementation_date__lte=period_end))
        tallies = list(qs.order_by("implementation_date", "created_at", "id"))
        households = children_u5 = immunized = vials_used = 0
        for tally in tallies:
            totals = _tally_totals(tally)
            households += totals["households_visited"]
            children_u5 += totals["children_u5"]
            immunized += totals["children_immunized"]
            vials_used += sum(_n(v.get("vials_used")) for v in (tally.vaccine_accountability or []))
        return {
            "tally_count": len(tallies),
            "households_visited": households,
            "children_u5": children_u5,
            "children_immunized": immunized,
            "vials_used": vials_used,
            "coverage_rate": round(immunized / children_u5, 4) if children_u5 else None,
            "dip_days": sorted({str(t.dip_day_id) for t in tallies}),
        }


# --------------------------------------------------------------------------- #
# REP-07 tally + REP-06 non-compliance — campaign execution (W-REP-007)
# --------------------------------------------------------------------------- #
# These two tools close the DIP execution loop the Mobilization component deferred
# (W-MOB13-040). They are mobile-captured only: the *materializer is the sole
# writer* of TallySheet/NonComplianceRecord, so a row's existence is its approval
# and every aggregate below is approved-only by construction (§7.5). The web owns
# the review surfaces (cross-check panels, plan-vs-actual, sign-offs).
def _n(value) -> int:
    """A counter as a non-negative-ish int; unparseable/absent → 0 (aggregation
    must never blow up on a payload the cross-checks already accepted)."""
    if isinstance(value, bool) or value is None or value == "":
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _day_context(day_id) -> dict:
    """DIP day identifiers + plan targets, read down via mobilization's service."""
    from mobilization.services import DIPService

    return DIPService.day_context(day_id) or {}


def _scoped_campaign(requester, qs):
    """Geo/project-scope a tally/non-compliance queryset through its DIP day's
    plan (the day plan carries the geo anchors; `project` is denormalized here)."""
    return scope_queryset(
        requester,
        qs,
        state_field="dip_day__dip__state_id",
        lga_field="dip_day__dip__lga_id",
        ward_field="dip_day__dip__ward_id",
        project_field="project_id",
    )


def _tally_payload(tally: TallySheet) -> dict:
    """The tally as its capture payload — what the cross-checks run against, so
    the review panel re-derives exactly what the device and the sync path saw."""
    payload = {
        "households": tally.households or [],
        "surveillance": tally.surveillance or {},
        "vaccine_accountability": tally.vaccine_accountability or [],
    }
    if (tally.form_version or 1) >= 2:
        payload["out_of_house_sites"] = tally.out_of_house_sites or []
        payload["revisits"] = tally.revisits or []
    else:
        payload["out_of_house"] = tally.out_of_house or {}
        payload["zero_dose"] = tally.zero_dose or {}
    return payload


# Household-card keys that only exist from REP-07 v2 on (phase 47).
_V2_HOUSEHOLD_KEYS = ("zero_dose_0_11", "zero_dose_12_59", "children_absent", "children_noncompliant")
# v1 captured five fixed out-of-house counters; the report's marks-by-site row speaks
# the v2 `out_of_house_site_types` codes, so the v1 keys are read under them.
_V1_SITE_KEYS = {"streets": "street", "parks": "motor_park", "schools": "school", "water_points": "water_point", "social_events": "social_event"}


def _is_v2_payload(payload: dict) -> bool:
    """A payload captured under the v2 document: the door-side collections exist,
    or a household card carries a v2 counter."""
    payload = payload or {}
    if "out_of_house_sites" in payload or "revisits" in payload:
        return True
    return any(isinstance(h, dict) and any(k in h for k in _V2_HOUSEHOLD_KEYS) for h in payload.get("households") or [])


def _derive_zero_dose(households: list) -> dict:
    return {
        "months_0_11": sum(_n(h.get("zero_dose_0_11")) for h in households),
        "months_12_59": sum(_n(h.get("zero_dose_12_59")) for h in households),
    }


def _derive_out_of_house(sites: list) -> dict:
    """{site_type: Σ children_immunized} — the shape every v1 reader already sums."""
    out: dict[str, int] = {}
    for site in sites or []:
        code = str((site or {}).get("site_type") or "other")
        out[code] = out.get(code, 0) + _n((site or {}).get("children_immunized"))
    return out


def _marks_by_site(tally: TallySheet) -> dict:
    """The paper's marks row keyed by `out_of_house_site_types` code, whichever
    document version the tally was captured under."""
    out: dict[str, int] = {}
    for key, value in (tally.out_of_house or {}).items():
        code = _V1_SITE_KEYS.get(key, key) if (tally.form_version or 1) < 2 else key
        out[code] = out.get(code, 0) + _n(value)
    return out


def _tally_totals(tally: TallySheet) -> dict:
    """Household roll-ups + the derived coverage rate (immunized / under-5). Zero-dose
    and out-of-house read the stored groups, which v2 derives from the cards and the
    sites on approval, so one function serves both document versions."""
    households = tally.households or []
    u5 = sum(_n(h.get("children_u5")) for h in households)
    immunized = sum(_n(h.get("children_immunized")) for h in households)
    out_of_house = sum(_n(v) for v in (tally.out_of_house or {}).values())
    zero_dose = tally.zero_dose or {}
    return {
        "households_visited": len(households),
        "children_u5": u5,
        "children_immunized": immunized,
        "coverage_rate": round(immunized / u5, 4) if u5 else None,
        "out_of_house_total": out_of_house,
        "zero_dose_total": _n(zero_dose.get("months_0_11")) + _n(zero_dose.get("months_12_59")),
        "zero_dose_0_11": _n(zero_dose.get("months_0_11")),
        "zero_dose_12_59": _n(zero_dose.get("months_12_59")),
        "children_absent": sum(_n(h.get("children_absent")) for h in households),
        "children_noncompliant": sum(_n(h.get("children_noncompliant")) for h in households),
        "sites_visited": len(tally.out_of_house_sites or []),
    }


def _user_name(user) -> str:
    if user is None:
        return ""
    name = getattr(user, "get_full_name", None)
    return (name() if callable(name) else "") or getattr(user, "email", "") or ""


def _household_key(row: dict) -> str:
    return str((row or {}).get("household_number") or "").strip().lower()


_REVISIT_OUTCOME_KEYS = ("revisited", "revisit_date", "children_immunized_on_revisit", "children_not_immunized", "who_intervened", "who_intervened_code")


def _merge_household_rows(rows: list) -> list:
    """One entry per household across every non-compliance record of a day.

    A v2 tally derives a record from its household cards, and the REP-06 revisit tool
    files the same household again the next day with the outcome — the two must count
    as ONE household identified, and the later revisit must win. Counts take the
    larger figure, reasons and names fill in where blank, and a revisit outcome
    replaces an earlier "no". Rows with no household number cannot be matched and
    stay separate. Order is first-seen, so the derived (door-side) row leads."""
    merged: dict[str, dict] = {}
    loose: list[dict] = []
    for row in rows:
        row = dict(row or {})
        key = _household_key(row)
        if not key:
            loose.append(row)
            continue
        if key not in merged:
            merged[key] = row
            continue
        target = merged[key]
        for counter in ("children_absent_count", "children_noncompliant_count"):
            target[counter] = max(_n(target.get(counter)), _n(row.get(counter)))
        for field in ("settlement", "head_name", "location_street", "reason_code", "absent_reason_code", "noncompliance_reason_code", "reason_other", "origin_tally_household_n"):
            if not target.get(field) and row.get(field):
                target[field] = row[field]
        if crosschecks.is_yes(row.get("revisited")) or not crosschecks.is_yes(target.get("revisited")):
            for field in _REVISIT_OUTCOME_KEYS:
                if row.get(field) not in (None, ""):
                    target[field] = row[field]
    return list(merged.values()) + loose


def _household_rows_for_days(day_ids) -> dict:
    """{dip_day_id (str): merged non-compliance rows} across the days' approved records."""
    ids = [str(d) for d in day_ids if d]
    grouped: dict[str, list] = {i: [] for i in ids}
    if not ids:
        return grouped
    for record in NonComplianceRecord.objects.filter(dip_day_id__in=ids).order_by("created_at"):
        grouped.setdefault(str(record.dip_day_id), []).extend(record.rows or [])
    return {day: _merge_household_rows(rows) for day, rows in grouped.items()}


def _resolved(row: dict) -> bool:
    """Revisited with at least one child immunized on the revisit (phase 18's rule)."""
    return crosschecks.is_yes(row.get("revisited")) and _n(row.get("children_immunized_on_revisit")) > 0


def _revisit_by_kind(rows: list) -> dict:
    """The paper's *Revisit Strategy* block: child-absent and non-compliance households
    and children — identified, revisited and resolved, pending. A household with both
    kinds of missed children counts under both; its children are attributed by kind."""
    out = {kind: {"households": 0, "children": 0, "resolved_households": 0, "resolved_children": 0, "pending_households": 0} for kind in ("child_absent", "noncompliance")}
    for row in rows:
        for kind, counter in (("child_absent", "children_absent_count"), ("noncompliance", "children_noncompliant_count")):
            children = _n(row.get(counter))
            if children <= 0:
                continue
            bucket = out[kind]
            bucket["households"] += 1
            bucket["children"] += children
            if _resolved(row):
                bucket["resolved_households"] += 1
                bucket["resolved_children"] += children
    for bucket in out.values():
        bucket["pending_households"] = max(bucket["households"] - bucket["resolved_households"], 0)
    return out


def _revisit_headline(rows: list) -> dict:
    identified = len(rows)
    resolved = sum(1 for r in rows if _resolved(r))
    return {"identified": identified, "revisited_resolved": resolved, "pending": max(identified - resolved, 0)}


def _vaccine_balance(tally: TallySheet) -> list:
    """The vials arithmetic the reviewer sees (W-REP-007 cross-check panel):
    received − (used + returned) per vaccine, with the rule's verdict."""
    panel = []
    for row in tally.vaccine_accountability or []:
        code = row.get("vaccine") or ""
        received, used, returned = _n(row.get("vials_received")), _n(row.get("vials_used")), _n(row.get("vials_returned"))
        panel.append(
            {
                "vaccine": code,
                "label": crosschecks.VACCINE_LABELS.get(code, code),
                "vials_received": received,
                "vials_used": used,
                "vials_returned": returned,
                "balance": received - used - returned,
                "ok": used + returned <= received,
            }
        )
    return panel


def _revisit_summary_for_day(dip_day_id) -> dict:
    """Deterministic revisit summary for a DIP day from its approved non-compliance
    rows (ADD-REP REP-07 `revisit_summary`): households identified, revisited-and-
    resolved (revisited = Yes with at least one child immunized on the revisit), and
    the remainder pending. Household-keyed since phase 47: a household flagged on the
    tally and revisited through REP-06 the next day is one household, not two."""
    return _revisit_headline(_household_rows_for_days([dip_day_id]).get(str(dip_day_id), []))


def _refresh_revisit_summary(tally: TallySheet, *, save: bool = True) -> None:
    """Recompute the tally's revisit summary. A reviewer's manual override keeps
    the headline numbers but the deterministic value is ALWAYS retained under
    `computed`, so the audit trail never loses what the data said."""
    computed = _revisit_summary_for_day(tally.dip_day_id)
    current = tally.revisit_summary or {}
    if current.get("edited"):
        headline = {key: current.get(key, computed[key]) for key in computed}
    else:
        headline = dict(computed)
    tally.revisit_summary = {**headline, "computed": computed, "edited": bool(current.get("edited"))}
    if save:
        tally.save(update_fields=["revisit_summary", "updated_at"])


_TALLY_FILTER_FIELDS = {
    "project": "project_id",
    "dip_day": "dip_day_id",
    "tally": "id",
    "state": "dip_day__dip__state_id",
    "lga": "dip_day__dip__lga_id",
    "ward": "dip_day__dip__ward_id",
    "team_code": "team_code",
    "field_user": "field_user_id",
    "date_from": "implementation_date__gte",
    "date_to": "implementation_date__lte",
}


def _apply_tally_filters(qs, filters: dict):
    """The tally report's filter vocabulary (W-REP-007.1): project, DIP day, one
    tally, state / LGA / ward through the plan, team, one field user, a date range.
    Blank values are "no filter"; scope is applied by the caller afterwards."""
    for key, lookup in _TALLY_FILTER_FIELDS.items():
        value = (filters or {}).get(key)
        if value not in (None, ""):
            qs = qs.filter(**{lookup: value})
    return qs


class TallyService:
    """REP-07 review + read surfaces. No create path: a tally arrives only through
    capture → sync → review → approve (FR-M-050)."""

    @staticmethod
    def _serialize(tally: TallySheet, *, detail: bool = False, requester=None) -> dict:
        data = {
            "id": str(tally.id),
            "dip_day": str(tally.dip_day_id),
            "project": str(tally.project_id) if tally.project_id else None,
            "implementation_date": _iso(tally.implementation_date),
            "form_version": tally.form_version or 1,
            "team_code": tally.team_code or (tally.identifiers or {}).get("team_code", ""),
            "field_user": {"id": str(tally.field_user_id), "name": _user_name(tally.field_user)} if tally.field_user_id else None,
            "identifiers": tally.identifiers or {},
            "totals": _tally_totals(tally),
            "marks_by_site": _marks_by_site(tally),
            "revisit_summary": tally.revisit_summary or {},
            "sign_offs": tally.sign_offs or [],
            "created_at": tally.created_at.isoformat(),
        }
        if detail:
            merged = _household_rows_for_days([tally.dip_day_id]).get(str(tally.dip_day_id), [])
            revisit_by_household = {_household_key(r): r for r in merged}
            data["households"] = [
                {**h, "mark": crosschecks.household_mark(h, revisit_by_household.get(str(h.get("n", "")).strip().lower()))} for h in (tally.households or [])
            ]
            data["out_of_house"] = tally.out_of_house or {}
            data["out_of_house_sites"] = tally.out_of_house_sites or []
            data["zero_dose"] = tally.zero_dose or {}
            data["revisits"] = tally.revisits or []
            data["revisit_by_kind"] = _revisit_by_kind(merged)
            data["surveillance"] = tally.surveillance or {}
            data["vaccine_accountability"] = tally.vaccine_accountability or []
            data["supervisor_visits"] = tally.supervisor_visits or []
            data["cross_checks"] = {
                "violations": crosschecks.check_tally(_tally_payload(tally)),
                "vaccine_balance": _vaccine_balance(tally),
                "households_flagged": [
                    {"n": h.get("n"), "children_u5": _n(h.get("children_u5")), "children_immunized": _n(h.get("children_immunized"))}
                    for h in tally.households or []
                    if _n(h.get("children_immunized")) > _n(h.get("children_u5"))
                ],
            }
            data["plan_vs_actual"] = _plan_vs_actual_row(_day_context(tally.dip_day_id), [tally])
        return data

    @staticmethod
    def list_tallies(requester, filters: Optional[dict] = None) -> dict:
        """Approved tallies in the caller's scope (the review-surface list), narrowed
        by the same filters the tally report takes (W-REP-007.1)."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        qs = _apply_tally_filters(TallySheet.objects.select_related("dip_day", "field_user"), filters or {})
        qs = _scoped_campaign(requester, qs)
        return {"success": True, "message": "Tally sheets.", "data": [TallyService._serialize(t) for t in qs]}

    @staticmethod
    def get_tally(requester, tally_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        tally = _scoped_campaign(requester, TallySheet.objects.filter(id=tally_id)).first()
        if not tally:
            return {"success": False, "message": "Tally sheet not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Tally sheet.", "data": TallyService._serialize(tally, detail=True, requester=requester)}

    @staticmethod
    @transaction.atomic
    def record_sign_off(requester, tally_id, role: str, ip=None) -> dict:
        """Record a tally sign-off as a review action (ADD-REP REP-07 `sign_offs`,
        the MOB-13 pattern): data (role, user, timestamp), audited, never images."""
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        if role not in TallySignOffRole.values:
            return {"success": False, "message": "Unknown sign-off role.", "error_code": "VALIDATION_ERROR"}
        tally = _scoped_campaign(requester, TallySheet.objects.select_for_update().filter(id=tally_id)).first()
        if not tally:
            return {"success": False, "message": "Tally sheet not found.", "error_code": "NOT_FOUND"}
        from django.utils import timezone

        now = timezone.now()
        tally.sign_offs = (tally.sign_offs or []) + [
            {
                "role": role,
                "user": str(requester.pk) if getattr(requester, "pk", None) else None,
                "user_name": getattr(requester, "full_name", "") or getattr(requester, "email", "") or "",
                "at": now.isoformat(),
            }
        ]
        tally.save(update_fields=["sign_offs", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type="monitoring.TallySheet", entity_id=tally.id, metadata={"role": role, "signed_off_at": now.isoformat()}, ip=ip)
        return {"success": True, "message": "Sign-off recorded.", "data": TallyService._serialize(tally, detail=True, requester=requester)}

    @staticmethod
    @transaction.atomic
    def edit_revisit_summary(requester, tally_id, values: dict, ip=None) -> dict:
        """Override the computed revisit summary (it is 'computed + editable').
        The deterministic value stays under `computed` and keeps refreshing as
        REP-06 records land — the override only moves the headline numbers."""
        auth = authorize(requester, Permission.MANAGE_MONITORING)
        if not auth["success"]:
            return auth
        tally = _scoped_campaign(requester, TallySheet.objects.select_for_update().filter(id=tally_id)).first()
        if not tally:
            return {"success": False, "message": "Tally sheet not found.", "error_code": "NOT_FOUND"}
        computed = _revisit_summary_for_day(tally.dip_day_id)
        current = tally.revisit_summary or {}
        headline = {key: _n(values.get(key, current.get(key, computed[key]))) for key in computed}
        tally.revisit_summary = {**headline, "computed": computed, "edited": True}
        tally.save(update_fields=["revisit_summary", "updated_at"])
        AuditService.record(actor=requester, verb=AuditVerb.UPDATE, entity_type="monitoring.TallySheet", entity_id=tally.id, metadata={"revisit_summary": tally.revisit_summary}, ip=ip)
        return {"success": True, "message": "Revisit summary updated.", "data": TallyService._serialize(tally, detail=True, requester=requester)}


class NonComplianceService:
    """REP-06 review + read surfaces (same materializer-only write path)."""

    @staticmethod
    def _aggregates(record: NonComplianceRecord) -> dict:
        rows = record.rows or []
        resolved = sum(1 for r in rows if _resolved(r))
        by_reason: dict[str, int] = {}
        by_absent: dict[str, int] = {}
        by_noncompliance: dict[str, int] = {}
        for row in rows:
            # v1 rows carry one `reason_code`; v2 rows (and derived tally rows) carry the
            # NC-1 form's two columns. `by_reason` keeps the v1 shape for its readers.
            code = row.get("reason_code") or row.get("noncompliance_reason_code") or row.get("absent_reason_code") or "unspecified"
            by_reason[code] = by_reason.get(code, 0) + 1
            if row.get("absent_reason_code"):
                by_absent[row["absent_reason_code"]] = by_absent.get(row["absent_reason_code"], 0) + 1
            if row.get("noncompliance_reason_code"):
                by_noncompliance[row["noncompliance_reason_code"]] = by_noncompliance.get(row["noncompliance_reason_code"], 0) + 1
        return {
            "households": len(rows),
            "children_absent": sum(_n(r.get("children_absent_count")) for r in rows),
            "children_noncompliant": sum(_n(r.get("children_noncompliant_count")) for r in rows),
            "revisited_resolved": resolved,
            "pending": max(len(rows) - resolved, 0),
            "children_immunized_on_revisit": sum(_n(r.get("children_immunized_on_revisit")) for r in rows),
            "by_reason": [{"reason_code": code, "households": count} for code, count in sorted(by_reason.items())],
            "by_absent_reason": [{"reason_code": code, "households": count} for code, count in sorted(by_absent.items())],
            "by_noncompliance_reason": [{"reason_code": code, "households": count} for code, count in sorted(by_noncompliance.items())],
        }

    @staticmethod
    def _serialize(record: NonComplianceRecord, *, detail: bool = False) -> dict:
        data = {
            "id": str(record.id),
            "dip_day": str(record.dip_day_id),
            "project": str(record.project_id) if record.project_id else None,
            "implementation_date": _iso(record.implementation_date),
            "derived_from_tally": str(record.tally_id) if record.tally_id else None,
            "aggregates": NonComplianceService._aggregates(record),
            "created_at": record.created_at.isoformat(),
        }
        if detail:
            data["rows"] = record.rows or []
            data["cross_checks"] = {"violations": crosschecks.check_noncompliance({"rows": record.rows or []})}
        return data

    @staticmethod
    def list_records(requester, filters: Optional[dict] = None) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        filters = filters or {}
        qs = NonComplianceRecord.objects.select_related("dip_day")
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        if filters.get("dip_day"):
            qs = qs.filter(dip_day_id=filters["dip_day"])
        qs = _scoped_campaign(requester, qs)
        return {"success": True, "message": "Non-compliance records.", "data": [NonComplianceService._serialize(r) for r in qs]}

    @staticmethod
    def get_record(requester, record_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        record = _scoped_campaign(requester, NonComplianceRecord.objects.filter(id=record_id)).first()
        if not record:
            return {"success": False, "message": "Non-compliance record not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Non-compliance record.", "data": NonComplianceService._serialize(record, detail=True)}


def _iso_day(value) -> Optional[dt.date]:
    """A grid cell's date (typed as a string in the JSONB rows), or None."""
    try:
        return dt.date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


class MonitoringIndicatorService:
    """What monitoring contributes to the CoMM-R indicator push (phase 58).

    Facts are `{fact, community_id, date, category, value}` in this module's own
    vocabulary (`IndicatorFact`); `reporting.IndicatorService` maps them to indicator
    codes. Every source here is the official pool: attendance sessions and
    supervision visits exist on the web or because a submission was approved, and
    the implementation tracker is the living record of the FINAL MOB-08 plan.
    Records with no community cannot be placed on an org unit and are skipped.

    Internal composition helper — the caller authorizes and scopes;
    `community_ids=None` means every community.
    """

    @staticmethod
    def approved_facts(date_from, date_to, community_ids=None) -> list[dict]:
        def scoped(qs):
            qs = qs.filter(community_id__isnull=False)
            return qs if community_ids is None else qs.filter(community_id__in=list(community_ids))

        facts: list[dict] = []

        def add(fact, community_id, day):
            if day is not None and date_from <= day <= date_to:
                facts.append({"fact": fact, "community_id": str(community_id), "date": day, "category": "", "value": 1})

        # MON-04 — one meeting per attendance session, on the day it started.
        dated = Q(activity_start__gte=date_from, activity_start__lte=date_to) | Q(activity_start__isnull=True, created_at__date__gte=date_from, created_at__date__lte=date_to)
        for s in scoped(AttendanceSession.objects.filter(dated)).values("community_id", "activity_start", "created_at"):
            add(IndicatorFact.COMMUNITY_MEETING, s["community_id"], s["activity_start"] or timezone.localdate(s["created_at"]))

        # MON-01 — tracked by planned start; completed by end date (start date if none).
        for tracker in scoped(ImplementationTracker.objects.all()).only("community_id", "rows"):
            for row in tracker.rows or []:
                if not isinstance(row, dict):
                    continue
                start = _iso_day(row.get("start_date"))
                add(IndicatorFact.ACTIVITY_TRACKED, tracker.community_id, start)
                if row.get("status") == TrackerRowStatus.COMPLETED:
                    add(IndicatorFact.ACTIVITY_COMPLETED, tracker.community_id, _iso_day(row.get("end_date")) or start)

        # MON-02 — supervision visits on the visit date.
        for v in scoped(SupervisionVisit.objects.filter(visit_date__gte=date_from, visit_date__lte=date_to)).values("community_id", "visit_date"):
            add(IndicatorFact.SUPERVISION_VISIT, v["community_id"], v["visit_date"])

        return facts

    @staticmethod
    def approved_campaign_facts(date_from, date_to, requester=None) -> list[dict]:
        """The campaign-execution facts (phase 61): children immunized from REP-07
        tallies, and absent / non-compliant children from the day's merged REP-06
        households, read exactly as the campaign aggregate and the review panel read
        them (`_tally_totals`, `_household_rows_for_days`, `_revisit_by_kind`).

        Tallies and non-compliance records carry no community — they hang off a DIP
        day — so each fact carries a `place` instead: the DIP's state / LGA / ward
        codes and the day's settlement name (`DIPService.day_org_units`), plus its
        project. Both tables are approved by construction (rows exist only once a
        submission is approved), so there is no state filter to apply.

        `requester=None` is the system read (the scheduled push); a requester cuts
        both tables to its geo and project scope (W-SYS-002).
        """
        from mobilization.services import DIPService

        tallies = TallySheet.objects.filter(implementation_date__gte=date_from, implementation_date__lte=date_to)
        records = NonComplianceRecord.objects.filter(implementation_date__gte=date_from, implementation_date__lte=date_to)
        if requester is not None:
            tallies, records = _scoped_campaign(requester, tallies), _scoped_campaign(requester, records)
        tallies = list(tallies.select_related("dip_day__dip"))
        days: dict[str, dict] = {}
        for record in records.select_related("dip_day__dip").order_by("implementation_date"):
            days.setdefault(str(record.dip_day_id), {"date": record.implementation_date, "project_id": record.project_id or record.dip_day.dip.project_id})
        places = DIPService.day_org_units({str(t.dip_day_id) for t in tallies} | set(days))

        facts: list[dict] = []

        def add(fact, day_id, project_id, day, value, category=""):
            if value and day_id in places:
                facts.append({"fact": fact, "place": places[day_id], "project_id": str(project_id) if project_id else "", "date": day, "category": category, "value": value})

        for tally in tallies:
            totals = _tally_totals(tally)
            project_id = tally.project_id or tally.dip_day.dip.project_id
            day_id = str(tally.dip_day_id)
            add(IndicatorFact.CHILDREN_IMMUNIZED, day_id, project_id, tally.implementation_date, totals["children_immunized"], "in_house")
            add(IndicatorFact.CHILDREN_IMMUNIZED, day_id, project_id, tally.implementation_date, totals["out_of_house_total"], "out_of_house")

        for day_id, rows in _household_rows_for_days(days).items():
            meta = days[day_id]
            kinds = _revisit_by_kind(rows)
            absent, noncompliant = kinds["child_absent"], kinds["noncompliance"]
            add(IndicatorFact.CHILDREN_NONCOMPLIANT, day_id, meta["project_id"], meta["date"], noncompliant["children"])
            add(IndicatorFact.CHILDREN_ABSENT, day_id, meta["project_id"], meta["date"], absent["children"])
            add(IndicatorFact.CHILDREN_ABSENT_RESOLVED, day_id, meta["project_id"], meta["date"], absent["resolved_children"])
            add(IndicatorFact.CHILDREN_ABSENT_PENDING, day_id, meta["project_id"], meta["date"], max(absent["children"] - absent["resolved_children"], 0))
        return facts


class CampaignAggregateService:
    """Approved campaign actuals, shaped for a `dataValueSets` consumer (phase 24,
    ADD-REP §6: "DHIS2 aggregate mapping should target approved tally aggregates
    first").

    "Shaped" is a deliberately narrow promise: periods are ISO-normalized to the
    DHIS2 period identifiers (`yyyyMMdd` / `yyyyWn` / `yyyyMM`) and org units carry
    the geo hierarchy's stable **codes**, not display names. Which data element each
    figure becomes, and how our codes map to DHIS2 org-unit UIDs, is the middleware's
    mapping catalogue (I-ADR-008) — inventing that here would put the crosswalk in
    two places.

    Approved-only needs no filter: a TallySheet row exists only because a submission
    was approved (§7.5), and the same is true of the non-compliance rows folded in.
    """

    #: DHIS2 period identifiers. Bucketing is by the tally's implementation date —
    #: the day the work happened, never the day it was reviewed.
    @staticmethod
    def _period(day, period_type: str) -> tuple:
        """(period_id, period_start, period_end) for a date at the given granularity."""
        from datetime import timedelta

        if period_type == PeriodType.MONTHLY:
            start = day.replace(day=1)
            end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            return f"{start.year}{start.month:02d}", start, end
        if period_type == PeriodType.WEEKLY:
            iso_year, iso_week, iso_weekday = day.isocalendar()
            start = day - timedelta(days=iso_weekday - 1)
            return f"{iso_year}W{iso_week}", start, start + timedelta(days=6)
        return f"{day.year}{day.month:02d}{day.day:02d}", day, day

    @staticmethod
    def approved_aggregates(requester, *, project_id=None, period_type: str = PeriodType.DAILY, date_from=None, date_to=None) -> dict:
        """Approved tally + non-compliance actuals grouped by (org unit, period)."""
        auth = authorize(requester, Permission.VIEW_DASHBOARDS)
        if not auth["success"]:
            return auth
        if period_type not in PeriodType.values:
            return {"success": False, "message": "Unknown period type.", "error_code": "VALIDATION_ERROR"}

        qs = TallySheet.objects.filter(implementation_date__isnull=False)
        nc_qs = NonComplianceRecord.objects.filter(implementation_date__isnull=False)
        if project_id:
            qs, nc_qs = qs.filter(project_id=project_id), nc_qs.filter(project_id=project_id)
        if date_from:
            qs, nc_qs = qs.filter(implementation_date__gte=date_from), nc_qs.filter(implementation_date__gte=date_from)
        if date_to:
            qs, nc_qs = qs.filter(implementation_date__lte=date_to), nc_qs.filter(implementation_date__lte=date_to)
        tallies = list(_scoped_campaign(requester, qs))
        records = list(_scoped_campaign(requester, nc_qs))

        from mobilization.services import DIPService

        org_units = DIPService.day_org_units({t.dip_day_id for t in tallies} | {r.dip_day_id for r in records})

        buckets: dict = {}

        def bucket(day_id, when):
            org = org_units.get(str(day_id)) or {}
            period, start, end = CampaignAggregateService._period(when, period_type)
            key = (org.get("code", ""), period)
            if key not in buckets:
                buckets[key] = {
                    "org_unit": org,
                    "period": period,
                    "period_type": period_type,
                    "period_start": str(start),
                    "period_end": str(end),
                    "tally_count": 0,
                    "values": dict.fromkeys(
                        (
                            "households_visited",
                            "children_u5",
                            "children_immunized",
                            "out_of_house_total",
                            "zero_dose_total",
                            "vials_received",
                            "vials_used",
                            "vials_returned",
                            "noncompliant_households",
                            "children_absent",
                            "revisited_resolved",
                        ),
                        0,
                    ),
                    "dip_days": set(),
                }
            entry = buckets[key]
            entry["dip_days"].add(str(day_id))
            return entry

        for tally in tallies:
            entry = bucket(tally.dip_day_id, tally.implementation_date)
            entry["tally_count"] += 1
            totals = _tally_totals(tally)
            for key in ("households_visited", "children_u5", "children_immunized", "out_of_house_total", "zero_dose_total"):
                entry["values"][key] += totals[key]
            for vaccine in tally.vaccine_accountability or []:
                entry["values"]["vials_received"] += _n(vaccine.get("vials_received"))
                entry["values"]["vials_used"] += _n(vaccine.get("vials_used"))
                entry["values"]["vials_returned"] += _n(vaccine.get("vials_returned"))

        # Non-compliance is counted per HOUSEHOLD per day, merged across the day's
        # records (a tally-derived row and a REP-06 revisit of the same household are
        # one household, phase 47). The bucket's period is the earliest record's date.
        record_day: dict[str, object] = {}
        for record in sorted(records, key=lambda r: (r.implementation_date, r.created_at)):
            record_day.setdefault(str(record.dip_day_id), record.implementation_date)
        for day_id, rows in _household_rows_for_days(record_day.keys()).items():
            entry = bucket(day_id, record_day[day_id])
            entry["values"]["noncompliant_households"] += len(rows)
            entry["values"]["children_absent"] += sum(_n(r.get("children_absent_count")) for r in rows)
            entry["values"]["revisited_resolved"] += sum(1 for r in rows if _resolved(r))

        items = []
        for (_code, _period), entry in sorted(buckets.items()):
            u5, immunized = entry["values"]["children_u5"], entry["values"]["children_immunized"]
            entry["values"]["coverage_rate"] = round(immunized / u5, 4) if u5 else None
            entry["dip_days"] = sorted(entry["dip_days"])
            items.append(entry)
        return {"success": True, "message": "Approved campaign aggregates.", "data": items}


def _day_status_counts(rows: list) -> dict:
    """{planned, achieved, partially_achieved, not_achieved, not_reported, upcoming}
    over plan-vs-actual rows — the "days achieved" tile's figures."""
    counts = {"planned": len(rows), "achieved": 0, "partially_achieved": 0, "not_achieved": 0, "not_reported": 0, "upcoming": 0}
    for row in rows:
        key = row.get("implementation_status") or ""
        if key in counts:
            counts[key] += 1
    return counts


def _plan_vs_actual_row(day: dict, tallies: list) -> dict:
    """One DIP day's plan targets against its APPROVED tally actuals (the panel of
    W-REP-007 / ADD-REP §3 'MOB-08 / DIP day targets vs approved REP-07 tally
    aggregates'). Several approved tallies for a day sum."""
    targets = (day or {}).get("targets") or {}
    households = sum(len(t.households or []) for t in tallies)
    immunized = sum(_tally_totals(t)["children_immunized"] for t in tallies)
    vials_used = sum(_n(v.get("vials_used")) for t in tallies for v in (t.vaccine_accountability or []))
    planned = _n(targets.get("households_planned"))
    return {
        "dip_day": (day or {}).get("dip_day"),
        "day_date": (day or {}).get("day_date"),
        "settlement": ((day or {}).get("identifiers") or {}).get("settlement", ""),
        "team_code": ((day or {}).get("identifiers") or {}).get("team_code", ""),
        "households_planned": planned,
        "households_visited": households,
        "households_variance": households - planned,
        "vaccine_doses_required": _n(targets.get("vaccine_doses_required")),
        "children_immunized": immunized,
        "vials_given": _n(targets.get("vials_given")),
        "vials_used": vials_used,
        "tally_count": len(tallies),
        # W-MOB13-060: what the team recorded about the day, read through the DIP
        # seam so this table and the planner agree. `tally_count` stays as the
        # execution cross-check beside it — a day marked achieved with no approved
        # tally is exactly the row a manager wants to see.
        "outcome": (day or {}).get("outcome") or {},
        "implementation_status": (day or {}).get("implementation_status") or "",
    }


class CampaignService:
    """Per-DIP-day campaign detail — the review surface that pairs one day's plan
    with its approved execution (W-REP-007)."""

    @staticmethod
    def dip_day_detail(requester, day_id) -> dict:
        from mobilization.services import DIPService

        day = DIPService.execution_day(requester, day_id)
        if not day["success"]:
            return day
        tallies = list(_scoped_campaign(requester, TallySheet.objects.filter(dip_day_id=day_id)))
        records = list(_scoped_campaign(requester, NonComplianceRecord.objects.filter(dip_day_id=day_id)))
        data = {
            "day": day["data"],
            "tallies": [TallyService._serialize(t, detail=True, requester=requester) for t in tallies],
            "noncompliance_records": [NonComplianceService._serialize(r, detail=True) for r in records],
            "plan_vs_actual": _plan_vs_actual_row(day["data"], tallies),
            "revisit_summary_computed": _revisit_summary_for_day(day_id),
        }
        return {"success": True, "message": "Campaign day detail.", "data": data}


class CampaignDashboardService:
    """Approved-only campaign aggregates for a project (W-REP-007) — the dataset
    the DHIS2 middleware seam (phase 24) shapes first (SAD §4.2). Composed by
    reporting.DashboardService, which owns the VIEW_DASHBOARDS gate; this method
    only geo/project-scopes. Counts and sums only — no PII, donor-safe."""

    @staticmethod
    def project_summary(requester, project_id) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from mobilization.services import DIPService

        tallies = list(_scoped_campaign(requester, TallySheet.objects.filter(project_id=project_id).select_related("dip_day")))
        records = list(_scoped_campaign(requester, NonComplianceRecord.objects.filter(project_id=project_id)))

        totals = {"households_visited": 0, "children_u5": 0, "children_immunized": 0, "out_of_house_total": 0}
        zero_dose = {"months_0_11": 0, "months_12_59": 0}
        surveillance = {"afp_cases_seen": 0, "guinea_worm_reports": 0}
        vials = {code: {"vials_received": 0, "vials_used": 0, "vials_returned": 0} for code in VACCINE_CODES}
        by_day: dict[str, dict] = {}
        by_settlement: dict[str, dict] = {}
        by_team: dict[str, dict] = {}

        def _bucket(store: dict, key: str, label_field: str) -> dict:
            if key not in store:
                store[key] = {label_field: key, "tallies": 0, "households_visited": 0, "children_u5": 0, "children_immunized": 0, "children_absent": 0, "children_noncompliant": 0}
            return store[key]

        for tally in tallies:
            t = _tally_totals(tally)
            for key in totals:
                totals[key] += t[key]
            zd = tally.zero_dose or {}
            zero_dose["months_0_11"] += _n(zd.get("months_0_11"))
            zero_dose["months_12_59"] += _n(zd.get("months_12_59"))
            sv = tally.surveillance or {}
            surveillance["afp_cases_seen"] += _n(sv.get("afp_cases_seen"))
            surveillance["guinea_worm_reports"] += 1 if crosschecks.is_yes(sv.get("guinea_worm_seen")) else 0
            for row in tally.vaccine_accountability or []:
                code = row.get("vaccine")
                if code in vials:
                    for field in ("vials_received", "vials_used", "vials_returned"):
                        vials[code][field] += _n(row.get(field))
            identifiers = tally.identifiers or {}
            for store, key, label in (
                (by_day, _iso(tally.implementation_date) or "unknown", "date"),
                (by_settlement, identifiers.get("settlement") or "unknown", "settlement"),
                (by_team, identifiers.get("team_code") or "unknown", "team_code"),
            ):
                bucket = _bucket(store, key, label)
                bucket["tallies"] += 1
                bucket["households_visited"] += t["households_visited"]
                bucket["children_u5"] += t["children_u5"]
                bucket["children_immunized"] += t["children_immunized"]
                bucket["children_absent"] += t["children_absent"]
                bucket["children_noncompliant"] += t["children_noncompliant"]

        # Households, not rows: merged per day across tally-derived and REP-06 records
        # (phase 47), so a household revisited the next day is counted once.
        merged_rows = [row for rows in _household_rows_for_days({r.dip_day_id for r in records}).values() for row in rows]
        revisit = _revisit_headline(merged_rows)
        noncompliance = {
            "records": len(records),
            "households": len(merged_rows),
            "children_absent": sum(_n(r.get("children_absent_count")) for r in merged_rows),
            "children_noncompliant": sum(_n(r.get("children_noncompliant_count")) for r in merged_rows),
            "children_immunized_on_revisit": sum(_n(r.get("children_immunized_on_revisit")) for r in merged_rows),
        }
        by_reason: dict[str, int] = {}
        for row in merged_rows:
            code = row.get("reason_code") or row.get("noncompliance_reason_code") or row.get("absent_reason_code") or "unspecified"
            by_reason[code] = by_reason.get(code, 0) + 1
        noncompliance["by_reason"] = [{"reason_code": code, "households": count} for code, count in sorted(by_reason.items())]

        # Plan-vs-actual: every approved DIP day in scope, whether or not it has a
        # tally yet (a planned day with no execution is exactly what a manager
        # needs to see).
        tallies_by_day: dict[str, list] = {}
        for tally in tallies:
            tallies_by_day.setdefault(str(tally.dip_day_id), []).append(tally)
        plan_vs_actual = [_plan_vs_actual_row(day, tallies_by_day.get(day["dip_day"], [])) for day in DIPService.execution_days_for_project(requester, project_id)]

        coverage = round(totals["children_immunized"] / totals["children_u5"], 4) if totals["children_u5"] else None
        return {
            "success": True,
            "message": "Campaign summary.",
            "data": {
                "tally_count": len(tallies),
                "totals": {**totals, "coverage_rate": coverage},
                "zero_dose": {**zero_dose, "total": zero_dose["months_0_11"] + zero_dose["months_12_59"]},
                "surveillance": surveillance,
                "vaccine_accountability": [
                    {"vaccine": code, "label": crosschecks.VACCINE_LABELS.get(code, code), **values, "balance": values["vials_received"] - values["vials_used"] - values["vials_returned"]}
                    for code, values in vials.items()
                ],
                "by_day": sorted(by_day.values(), key=lambda r: r["date"]),
                "by_settlement": sorted(by_settlement.values(), key=lambda r: r["settlement"]),
                "by_team": sorted(by_team.values(), key=lambda r: r["team_code"]),
                "revisit": revisit,
                "revisit_by_kind": _revisit_by_kind(merged_rows),
                "noncompliance": noncompliance,
                "plan_vs_actual": plan_vs_actual,
                # Days planned vs what became of them (W-MOB13-060). Same rows as
                # plan_vs_actual, so the denominator is every approved DIP day in scope.
                "days": _day_status_counts(plan_vs_actual),
                "meta": {"approved_only": True},
            },
        }


class TallyReportService:
    """The tally report (W-REP-007.1): approved tallies consolidated over whatever the
    filter selects — a state, an LGA, a ward, a team, one field user, a date range —
    in the blocks of eHA's paper OPV tally sheet, plus one row per tally. When the
    filter resolves to exactly ONE tally the household grid, the sites and the
    revisits ride along, so the Excel export can print the paper facsimile.

    Approved-only by construction (a TallySheet row *is* an approval, §7.5); scope is
    the caller's geo/project scope through the plan (`_scoped_campaign`)."""

    @staticmethod
    def _tally_row(tally: TallySheet, merged_rows: list) -> dict:
        totals = _tally_totals(tally)
        identifiers = tally.identifiers or {}
        return {
            "id": str(tally.id),
            "dip_day": str(tally.dip_day_id),
            "implementation_date": _iso(tally.implementation_date),
            "form_version": tally.form_version or 1,
            "state": identifiers.get("state", ""),
            "lga": identifiers.get("lga", ""),
            "ward": identifiers.get("ward", ""),
            "settlement": identifiers.get("settlement", ""),
            "team_code": tally.team_code or identifiers.get("team_code", ""),
            "field_user": {"id": str(tally.field_user_id), "name": _user_name(tally.field_user)} if tally.field_user_id else None,
            "vaccinator_names": identifiers.get("vaccinator_names", ""),
            "recorder_name": identifiers.get("recorder_name", ""),
            "first_household_landmark": identifiers.get("first_household_landmark", ""),
            "last_household_landmark": identifiers.get("last_household_landmark", ""),
            **totals,
            "marks_by_site": _marks_by_site(tally),
            "afp_cases_seen": _n((tally.surveillance or {}).get("afp_cases_seen")),
            "guinea_worm_seen": crosschecks.is_yes((tally.surveillance or {}).get("guinea_worm_seen")),
            "vaccine_accountability": _vaccine_balance(tally),
            "supervisor_visits": len(tally.supervisor_visits or []),
            "revisit": _revisit_headline(merged_rows),
            "revisit_by_kind": _revisit_by_kind(merged_rows),
            "sign_offs": [s.get("role") for s in (tally.sign_offs or [])],
        }

    @staticmethod
    def _with_rows(row: dict, tally: TallySheet, merged_rows: list) -> dict:
        """The per-tally collections the Excel's Households / Sites / Revisits sheets
        print — attached only on request, the JSON report stays a summary."""
        by_household = {_household_key(r): r for r in merged_rows}
        row["households"] = [{**h, "mark": crosschecks.household_mark(h, by_household.get(str(h.get("n", "")).strip().lower()))} for h in (tally.households or [])]
        row["sites"] = list(tally.out_of_house_sites or [])
        row["noncompliance_rows"] = list(merged_rows)
        row["supervisor_visit_rows"] = list(tally.supervisor_visits or [])
        row["sign_off_rows"] = list(tally.sign_offs or [])
        return row

    @staticmethod
    def consolidated(requester, filters: Optional[dict] = None, *, with_rows: bool = False) -> dict:
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        filters = {k: v for k, v in (filters or {}).items() if v not in (None, "")}
        qs = _apply_tally_filters(TallySheet.objects.select_related("dip_day", "field_user"), filters)
        tallies = list(_scoped_campaign(requester, qs).order_by("implementation_date", "created_at"))
        rows_by_day = _household_rows_for_days({t.dip_day_id for t in tallies})
        # Revisit maths are per DIP day; a day appearing under several tallies (a
        # duplicate capture, phase 18's deliberate non-uniqueness) is counted once.
        merged_rows = [row for rows in rows_by_day.values() for row in rows]

        tally_rows = [TallyReportService._tally_row(t, rows_by_day.get(str(t.dip_day_id), [])) for t in tallies]
        if with_rows:
            for row, tally in zip(tally_rows, tallies):
                TallyReportService._with_rows(row, tally, rows_by_day.get(str(tally.dip_day_id), []))
        summary = {
            key: sum(_n(r.get(key)) for r in tally_rows)
            for key in (
                "households_visited",
                "children_u5",
                "children_immunized",
                "out_of_house_total",
                "zero_dose_total",
                "zero_dose_0_11",
                "zero_dose_12_59",
                "children_absent",
                "children_noncompliant",
                "sites_visited",
                "afp_cases_seen",
                "supervisor_visits",
            )
        }
        summary["coverage_rate"] = round(summary["children_immunized"] / summary["children_u5"], 4) if summary["children_u5"] else None
        summary["guinea_worm_reports"] = sum(1 for r in tally_rows if r["guinea_worm_seen"])
        marks: dict[str, int] = {}
        for r in tally_rows:
            for code, value in r["marks_by_site"].items():
                marks[code] = marks.get(code, 0) + value
        summary["marks_by_site"] = [{"site_type": code, "label": crosschecks.SITE_TYPE_LABELS.get(code, code), "children_immunized": value} for code, value in sorted(marks.items())]
        vials = {code: {"vials_received": 0, "vials_used": 0, "vials_returned": 0} for code in VACCINE_CODES}
        for t in tallies:
            for row in t.vaccine_accountability or []:
                code = row.get("vaccine")
                if code in vials:
                    for field in vials[code]:
                        vials[code][field] += _n(row.get(field))
        summary["vaccine_accountability"] = [
            {"vaccine": code, "label": crosschecks.VACCINE_LABELS.get(code, code), **values, "balance": values["vials_received"] - values["vials_used"] - values["vials_returned"]}
            for code, values in vials.items()
        ]
        summary["revisit"] = _revisit_headline(merged_rows)
        summary["revisit_by_kind"] = _revisit_by_kind(merged_rows)
        sign_offs: dict[str, int] = {}
        for r in tally_rows:
            for role in r["sign_offs"]:
                sign_offs[role] = sign_offs.get(role, 0) + 1
        summary["sign_offs_by_role"] = sign_offs

        def distinct(key):
            return sorted({r[key] for r in tally_rows if r.get(key)})

        scope = {
            **{k: filters.get(k) for k in _TALLY_FILTER_FIELDS},
            "states": distinct("state"),
            "lgas": distinct("lga"),
            "wards": distinct("ward"),
            "settlements": distinct("settlement"),
            "teams": distinct("team_code"),
            "workers": sorted({(r["field_user"] or {}).get("name", "") for r in tally_rows if r.get("field_user")}),
            "date_from": min((r["implementation_date"] for r in tally_rows if r["implementation_date"]), default=filters.get("date_from")),
            "date_to": max((r["implementation_date"] for r in tally_rows if r["implementation_date"]), default=filters.get("date_to")),
            "tally_count": len(tallies),
            "approved_only": True,
        }
        data = {"scope": scope, "summary": summary, "tallies": tally_rows, "detail": None}
        if len(tallies) == 1:
            data["detail"] = TallyService._serialize(tallies[0], detail=True, requester=requester)
        return {"success": True, "message": "Tally report.", "data": data}

    @staticmethod
    def filter_options(requester, filters: Optional[dict] = None) -> dict:
        """The teams and field users with an approved tally in scope — what the report
        page's Team and Worker selects offer."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        narrow = {k: v for k, v in (filters or {}).items() if k in ("project", "state", "lga", "ward") and v not in (None, "")}
        qs = _scoped_campaign(requester, _apply_tally_filters(TallySheet.objects.select_related("field_user"), narrow))
        teams = sorted({t.team_code for t in qs if t.team_code})
        workers = {str(t.field_user_id): _user_name(t.field_user) for t in qs if t.field_user_id}
        return {
            "success": True,
            "message": "Tally report filters.",
            "data": {"teams": teams, "workers": [{"id": uid, "name": name} for uid, name in sorted(workers.items(), key=lambda kv: kv[1])]},
        }


# --------------------------------------------------------------------------- #
# Mobile row-delta handler (W-MON-001, M-MON01-030) — registered in apps.ready()
# --------------------------------------------------------------------------- #
def _tracker_inbox_payload(requester, *, model, kind: str, since_ts=None, since_id: str = "", limit=None) -> tuple:
    """Living-tracker rows in the device-user's scope, for one inbox slot.

    Shared by MON-01's `tracker_rows` and MON-03's `transition_rows`. The device edits
    them offline and syncs row deltas back; scoping reuses the community scope of the
    tracker, and it is the same scope `_apply_row_delta` requires on the way back in.

    **Each kind gets its own top-level slot, never a shared array.** Folding a second
    kind into `tracker_rows` would be a change to what an existing key *means*: a
    shipped handset reads that array with no discriminator, so transition rows would
    appear inside its Implementation Plan — correctly titled and status-chipped, since
    `activity` and `status` exist on both kinds, so nothing would look wrong — and an
    edit would be pushed back under MON-01's tool_code and refused `NOT_FOUND` with a
    reason the worker cannot act on. Sync contract §7.8 settled the shape: a new
    top-level key, which an older client ignores, and not a widened enum, which it
    switches on.

    Returns `(items, complete)`. `limit` counts **trackers**, not rows: one tracker
    fans out to one item per row and the shared inbox cursor is keyed on the tracker's
    id, so a page boundary drawn mid-tracker would let the cursor advance past rows
    that were never sent. A row count therefore cannot tell the caller whether the page
    was full, so this reports it.

    **Every row in scope, not only the caller's own.** M-MON01-010 asks for rows
    "where the user is (or their team is) responsible", and this deliberately does not
    filter on that — `responsible` is a free-text column, not a user reference, and
    there is no Team model on this instance (see docs/plan/phase-12-dip.md: a device's
    "team" is its user's geo/project scope). Guessing at a name match here would hide a
    row from the person who owns it, which on a handset reads exactly like data loss. So
    the server delivers the honest set and the device offers "mine" as a filter over it.
    """
    from common.cursors import delta_q
    from projects.services import CommunityService

    # Communities visible to this device-user; the tracker rides community scope.
    scoped = CommunityService.list_communities(requester)
    if not scoped["success"]:
        return [], True
    community_ids = [c["id"] for c in scoped["data"]]
    if not community_ids:
        return [], True
    qs = model.objects.filter(community_id__in=community_ids).filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")
    trackers = list(qs[: limit + 1] if limit is not None else qs)
    complete = limit is None or len(trackers) <= limit
    trackers = trackers[:limit] if limit is not None else trackers
    items = []
    for tracker in trackers:
        for row in tracker.rows or []:
            items.append(
                {
                    # `kind` says *this is a tracker row*; `tracker_kind` says which
                    # tracker. The first was a constant before a second kind existed,
                    # and widening it would have been the enum change §7.8 forbids —
                    # so the distinction rides a new key, in a new slot.
                    "kind": "tracker_row",
                    "tracker_kind": kind,
                    "tracker": str(tracker.id),
                    "tool_code": ROW_UPDATE_TOOLS[kind],
                    "community": str(tracker.community_id),
                    "row_id": row.get("row_id"),
                    "row_version": row.get("row_version"),
                    "row": row,
                    "id": str(tracker.id),
                    "updated_at": tracker.updated_at.isoformat() if tracker.updated_at else None,
                }
            )
    return items, complete


def _apply_row_delta(submission, *, model, kind: str) -> dict:
    """Delta handler body for a living-tracker row update on the sync batch.

    Shared by `mon01_row_update` (MON-01) and `mon03_row_update` (MON-03), which
    differ only in the model a `tracker` uuid belongs to and the kind whose editable
    columns apply. The payload is {tracker, row_id, row_version, changes}. A clean
    apply mutates the tracker inside the batch transaction and reports success
    (workflow auto-approves the carrier); a stale row_version reports failure with the
    current server row, which workflow surfaces as a rejected record so the device can
    re-apply (M-MON01-030, M-MON03-030). This must not mutate anything on a failure
    path.

    **The two handlers do not accept each other's ids, and that is a feature.** A
    `TransitionTracker` uuid is not an `ImplementationTracker` uuid, so a delta sent
    under the wrong tool_code is refused `NOT_FOUND` rather than applied to whatever
    happened to match. It is the reason a second tool_code exists instead of a `kind`
    inside one payload.
    """
    from projects.services import CommunityService

    payload = submission.payload or {}
    tracker = model.objects.select_for_update().filter(id=payload.get("tracker")).first()
    if not tracker:
        return {"success": False, "message": "Tracker not found.", "error_code": "NOT_FOUND"}
    actor = submission.created_by
    # A device may write back only rows it could have been given (W-SYS-002).
    #
    # These are the tool_codes that do not land in a review queue: the delta is
    # applied and auto-approved inside the batch transaction, so it mutates a live
    # document with no human between the wire and the row. Every other capture is a
    # *proposal*, which is why `create_submission` authorizes nothing beyond
    # authentication — and that reasoning does not carry here. Without this check a
    # tracker uuid plus a row uuid is a write capability over any community on the
    # instance, for any authenticated device.
    #
    # The gate is scope, not `MANAGE_MONITORING` as on the web path
    # (`patch_row`): a living tracker on a handset is a field worker's own activity
    # list by requirement (M-MON01-010/020, M-MON03-010/020), and that role does not
    # hold the permission. Scope is the honest line, and it is exactly the scope
    # `inbox_payload` filters on — so the rule is symmetrical: what a device can be
    # handed is what it can write back.
    if not CommunityService.in_scope(actor, tracker.community_id):
        return {"success": False, "message": "This tracker is outside your assigned area.", "error_code": "FORBIDDEN"}
    result = rowlib.apply_row_patch(
        tracker,
        kind,
        payload.get("row_id"),
        payload.get("row_version"),
        payload.get("changes") or {},
        actor,
        source="sync",
    )
    if result["success"]:
        result["reason_code"] = REASON_AUTO_APPLIED_ROW_DELTA
    return result


def _apply_mon01_row_delta(submission) -> dict:
    """MON-01's row delta — see `_apply_row_delta`."""
    return _apply_row_delta(submission, model=ImplementationTracker, kind=TrackerKind.IMPLEMENTATION)


def _apply_mon03_row_delta(submission) -> dict:
    """MON-03's row delta — see `_apply_row_delta`."""
    return _apply_row_delta(submission, model=TransitionTracker, kind=TrackerKind.TRANSITION)


# --------------------------------------------------------------------------- #
# Materializers — approved mobile submission → typed rows (registered in ready())
# --------------------------------------------------------------------------- #
def materialize_supervision_visit(submission) -> None:
    """Promote an approved MON-02 submission into a SupervisionVisit (idempotent)."""
    payload = submission.payload or {}
    visit = SupervisionVisit.objects.filter(source_submission_id=submission.id).first() or SupervisionVisit(source_submission_id=submission.id, created_by=submission.created_by)
    visit.community_id = payload.get("community") or submission.community_id
    visit.project_id = submission.project_id
    visit.organization_name = payload.get("organization_name", "")
    visit.visit_date = payload.get("visit_date") or None
    visit.supervisors = payload.get("supervisors", "")
    visit.focus_areas = _normalize_focus_areas(payload.get("focus_areas"))
    visit.general_comments = payload.get("general_comments", "")
    visit.prepared_by = payload.get("prepared_by") or {}
    try:
        # Savepoint + explicit check: Django's FKs are deferred, so an unresolved
        # community would otherwise surface at COMMIT and take the reviewer's whole
        # approval with it (common/db.py).
        with transaction.atomic():
            visit.save()
            assert_constraints()
    except IntegrityError:
        # A MON-02 visit *is* a visit to a community — `SupervisionVisit.community`
        # is NOT NULL, so there is no degraded row to keep. Skip it, exactly as
        # `projects.materialize_community` does, and leave the record visible as an
        # unmaterialized approved submission rather than inventing a visit to
        # nowhere. (The previous fallback nulled the column; it was unreachable, and
        # would have hit the NOT NULL constraint if it ever ran.)
        logger.warning("SupervisionVisit for submission %s not materialised (unresolved community reference)", submission.id)
        return


def materialize_attendance(submission) -> None:
    """Promote an approved MON-04 submission into an AttendanceSession + rows (idempotent)."""
    payload = submission.payload or {}
    session = AttendanceSession.objects.filter(source_submission_id=submission.id).first()
    if session is None:
        session = AttendanceSession(source_submission_id=submission.id, created_by=submission.created_by, source=AttendanceSource.MOBILE)
    session.community_id = payload.get("community") or submission.community_id
    session.project_id = submission.project_id
    session.activity_title = payload.get("activity_title", "")
    session.activity_location = payload.get("activity_location", "")
    session.activity_start = payload.get("activity_start") or None
    session.activity_end = payload.get("activity_end") or None
    # v1 documents carry neither key and every session they filed was about an
    # activity nobody planned, as far as the payload can say — so the enum's default
    # is also the honest reading of an older handset's record. `ingest_attendance_anchor`
    # has already refused anything that does not resolve, so this is a copy.
    session.activity_source = payload.get("activity_source_kind") or ActivitySource.UNPLANNED
    session.activity_row_id = payload.get("activity_source_id") or None
    try:
        with transaction.atomic():
            session.save()
            assert_constraints()
    except IntegrityError:
        session.community_id = None
        session.save()
        logger.warning("AttendanceSession %s materialised without community (unresolved reference)", submission.id)
    AttendanceService._replace_rows(session, payload.get("attendees") or [], submission.created_by)
    meta = {"attendees": session.attendees.count(), "source": AttendanceSource.MOBILE, "activity_source": session.activity_source}
    AuditService.record(actor=submission.created_by, verb=AuditVerb.CREATE, entity_type="monitoring.AttendanceSession", entity_id=session.id, metadata=meta)
    _announce_session(session, submission.created_by)


def ingest_attendance_anchor(submission) -> dict:
    """Refuse a MON-04 record whose activity anchor does not resolve, at push time.

    An ingest handler and not a materializer check, for a reason worth stating: a
    materializer runs *after* a supervisor approves the record, returns `None`, and
    cannot reject anything — so a session naming a plan row this server does not hold
    would either be filed against nothing or drop an approved capture silently. Here
    the refusal is the record's own `rejected` result inside its own savepoint, the
    batch still commits, and the worker sees which field is wrong while they can
    still fix it.

    Unlike a field report's handler this registers **no surface owner**: MON-04 is
    still reviewed in the generic queue. All this handler does is check.
    """
    payload = submission.payload or {}
    _, error = resolve_activity_anchor(
        submission.created_by,
        str(submission.project_id) if submission.project_id else None,
        payload.get("community") or (str(submission.community_id) if submission.community_id else None),
        payload.get("activity_source_kind"),
        payload.get("activity_source_id"),
    )
    return error or {"success": True}


def materialize_tally(submission) -> None:
    """Promote an approved REP-07 submission into a TallySheet (idempotent).

    Identifiers are re-derived from the DIP day rather than trusted from the
    device payload (the plan is the authority); `revisit_summary` is computed from
    the day's approved REP-06 records at this moment and refreshed again whenever
    one of those records lands later (order-independent)."""
    payload = submission.payload or {}
    day = _day_context(payload.get("dip_day"))
    if not day:
        logger.warning("REP-07 submission %s references an unknown DIP day %s — not materialized", submission.id, payload.get("dip_day"))
        return
    tally = TallySheet.objects.filter(source_submission_id=submission.id).first() or TallySheet(source_submission_id=submission.id, created_by=submission.created_by)
    v2 = _is_v2_payload(payload) or (getattr(submission, "form_version", 1) or 1) >= 2
    tally.form_version = 2 if v2 else 1
    tally.dip_day_id = day["dip_day"]
    tally.project_id = day["project"] or submission.project_id
    tally.implementation_date = payload.get("implementation_date") or day.get("day_date") or None
    tally.identifiers = {**day["identifiers"], **{k: v for k, v in (payload.get("identifiers") or {}).items() if k not in day["identifiers"] or v}}
    # The team and the field user come from the plan (phase 46: every day has an
    # owner); a legacy ownerless day falls back to whoever captured the tally.
    tally.team_code = day["identifiers"].get("team_code") or ""
    tally.field_user_id = day.get("owner") or (getattr(submission.created_by, "pk", None) if submission.created_by else None)
    tally.households = payload.get("households") or []
    tally.surveillance = payload.get("surveillance") or {}
    tally.vaccine_accountability = payload.get("vaccine_accountability") or []
    tally.supervisor_visits = payload.get("supervisor_visits") or []
    if v2:
        # v2 captures at the door; the end-of-day groups v1 typed are DERIVED here so
        # every reader of `zero_dose` / `out_of_house` sees one shape (phase 47).
        tally.out_of_house_sites = payload.get("out_of_house_sites") or []
        tally.revisits = payload.get("revisits") or []
        tally.out_of_house = _derive_out_of_house(tally.out_of_house_sites)
        tally.zero_dose = _derive_zero_dose(tally.households)
    else:
        tally.out_of_house_sites, tally.revisits = [], []
        tally.out_of_house = payload.get("out_of_house") or {}
        tally.zero_dose = payload.get("zero_dose") or {}
    tally.save()
    if v2:
        _upsert_derived_noncompliance(tally, submission)
    _refresh_revisit_summary(tally)
    AuditService.record(
        actor=submission.created_by,
        verb=AuditVerb.CREATE,
        entity_type="monitoring.TallySheet",
        entity_id=tally.id,
        metadata={"dip_day": str(tally.dip_day_id), "households": len(tally.households), **_tally_totals(tally)},
    )
    # A tally row exists only once its submission is approved, so materialization
    # *is* the approval event (phase 24 webhook registry). Publishing the totals,
    # not the household sequence: a notification says what changed and where to
    # fetch it, never carries the record.
    events.publish(
        "tally.approved",
        {
            "tally": str(tally.id),
            "submission": str(submission.id),
            "dip_day": str(tally.dip_day_id),
            "project": str(tally.project_id) if tally.project_id else None,
            "implementation_date": str(tally.implementation_date) if tally.implementation_date else None,
            **_tally_totals(tally),
        },
    )


def _derived_noncompliance_rows(tally: TallySheet) -> list:
    """The NC-1 rows a v2 tally implies: every household card with a child missed,
    merged with the same-day `revisits` outcome for that household number."""
    revisits = {_household_key(r): r for r in (tally.revisits or []) if _household_key(r)}
    settlement = (tally.identifiers or {}).get("settlement", "")
    rows = []
    for index, h in enumerate(tally.households or []):
        h = h or {}
        absent, noncompliant = _n(h.get("children_absent")), _n(h.get("children_noncompliant"))
        if absent + noncompliant <= 0:
            continue
        number = str(h.get("n") if h.get("n") not in (None, "") else index + 1)
        row = {
            "settlement": settlement,
            "household_number": number,
            "origin_tally_household_n": _n(h.get("n")) or index + 1,
            "head_name": h.get("head_name") or "",
            "location_street": h.get("location_street") or "",
            "children_absent_count": absent,
            "children_noncompliant_count": noncompliant,
            "absent_reason_code": h.get("absent_reason_code") or "",
            "noncompliance_reason_code": h.get("noncompliance_reason_code") or "",
            "reason_other": h.get("reason_other") or "",
            "revisited": "no",
        }
        outcome = revisits.get(number.strip().lower()) or {}
        for key in _REVISIT_OUTCOME_KEYS:
            if outcome.get(key) not in (None, ""):
                row[key] = outcome[key]
        rows.append(row)
    return rows


def _upsert_derived_noncompliance(tally: TallySheet, submission) -> None:
    """Keep the tally-derived NonComplianceRecord in step with the tally (idempotent
    on replay; removed when the tally flags nothing). Sharing the tally submission's
    id as `source_submission_id` is what makes the upsert find its own row."""
    rows = _derived_noncompliance_rows(tally)
    existing = NonComplianceRecord.objects.filter(source_submission_id=submission.id).first()
    if not rows:
        if existing:
            existing.delete()
        return
    record = existing or NonComplianceRecord(source_submission_id=submission.id, created_by=submission.created_by)
    record.tally = tally
    record.dip_day_id = tally.dip_day_id
    record.project_id = tally.project_id
    record.implementation_date = tally.implementation_date
    record.rows = rows
    record.save()


def materialize_noncompliance(submission) -> None:
    """Promote an approved REP-06 submission into a NonComplianceRecord
    (idempotent), then refresh the day's tally revisit summary so the two tools
    stay consistent regardless of which is approved first."""
    payload = submission.payload or {}
    day = _day_context(payload.get("dip_day"))
    if not day:
        logger.warning("REP-06 submission %s references an unknown DIP day %s — not materialized", submission.id, payload.get("dip_day"))
        return
    record = NonComplianceRecord.objects.filter(source_submission_id=submission.id).first() or NonComplianceRecord(source_submission_id=submission.id, created_by=submission.created_by)
    record.dip_day_id = day["dip_day"]
    record.project_id = day["project"] or submission.project_id
    record.implementation_date = payload.get("implementation_date") or day.get("day_date") or None
    record.rows = payload.get("rows") or []
    record.save()
    for tally in TallySheet.objects.filter(dip_day_id=record.dip_day_id):
        _refresh_revisit_summary(tally)
    AuditService.record(
        actor=submission.created_by,
        verb=AuditVerb.CREATE,
        entity_type="monitoring.NonComplianceRecord",
        entity_id=record.id,
        metadata={"dip_day": str(record.dip_day_id), **NonComplianceService._aggregates(record)},
    )


def resolve_campaign_anchors(payload: dict) -> dict:
    """REP-06/07 envelope anchors from the referenced DIP day.

    A tally's project is a property of the plan it executed, not something the
    device should have to restate — and if it arrives blank the record is
    invisible in the project-scoped review queue and can never be approved.
    Resolved server-side at ingest so the plan stays the authority.
    """
    day = _day_context((payload or {}).get("dip_day"))
    return {"project": day.get("project")} if day else {}


def register_monitoring_handlers() -> None:
    """Register the MON-01 row-delta handler, the MON-02/04 + REP-06/07
    materializers, the REP-06/07 cross-check validators (M-REP-002) and their
    envelope-anchor resolver."""
    from workflow.services import register_anchor_resolver, register_delta_handler, register_ingest_handler, register_materializer, register_validator

    register_delta_handler(MON01_ROW_UPDATE_TOOL, _apply_mon01_row_delta)
    register_delta_handler(MON03_ROW_UPDATE_TOOL, _apply_mon03_row_delta)
    register_materializer(MON02_SUPERVISION_TOOL, materialize_supervision_visit)
    register_materializer(MON04_ATTENDANCE_TOOL, materialize_attendance)
    register_materializer(REP07_TALLY_TOOL, materialize_tally)
    register_materializer(REP06_NONCOMPLIANCE_TOOL, materialize_noncompliance)
    register_validator(REP07_TALLY_TOOL, crosschecks.check_tally)
    register_validator(REP06_NONCOMPLIANCE_TOOL, crosschecks.check_noncompliance)
    # MON-02/MON-04 carry rules their JSON Schema cannot state — an *answered* focus
    # area, and a phone the model claimed to validate and never did (visit_checks).
    register_validator(MON02_SUPERVISION_TOOL, visit_checks.check_supervision)
    register_validator(MON04_ATTENDANCE_TOOL, visit_checks.check_attendance)
    register_anchor_resolver(REP07_TALLY_TOOL, resolve_campaign_anchors)
    register_anchor_resolver(REP06_NONCOMPLIANCE_TOOL, resolve_campaign_anchors)
    # MON-04 v2's activity anchor, checked at push. No surface owner: the record is
    # still reviewed in the generic queue, and all the handler does is refuse a plan
    # row the server cannot resolve to the community the session names.
    register_ingest_handler(MON04_ATTENDANCE_TOOL, ingest_attendance_anchor)
    events.subscribe("plan.approved", _on_plan_approved)


#: The plans a living tracker is seeded from, by `plan.approved`'s `kind`.
_TRACKER_FOR_PLAN = {"action": ImplementationTrackerService, "transition": TransitionTrackerService}


def _on_plan_approved(payload: dict) -> None:
    """An approved Action Plan or Transition Road Map changed → its tracker follows it.

    Runs inside the approving transaction, so a savepoint: `publish()` swallows a
    subscriber's exception, but a database error it raised would still have poisoned
    the outer transaction and failed the approval at its next query.
    """
    service = _TRACKER_FOR_PLAN.get(payload.get("kind"))
    community_id = payload.get("community")
    if service is None or not community_id:
        return
    with transaction.atomic():
        service.follow_approved_plan(payload.get("actor"), community_id)
