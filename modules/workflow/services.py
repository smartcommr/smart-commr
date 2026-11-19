"""
Workflow service layer — the module's public interface (W-BE-001).

Owns the submission review state machine (architecture §7.5). Transitions are
validated against a fixed graph (state machine wins; illegal transitions
rejected); review actions require `review_submissions`, carry a reason code, and
are audited. Queues are geo/project-scoped via identity.scope_queryset. On
approval, a per-tool materializer (registered by that tool's phase) may promote
the JSONB payload into typed rows — the "only approved records feed downstream"
gate lives here.
"""

import logging
from typing import Any, Callable, Optional
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit.services import AuditService, AuditVerb
from common import events
from common.db import assert_constraints
from forms_engine.services import FormsEngineService
from identity.enums import Permission
from identity.services import authorize, scope_queryset

from .enums import REASON_SUPERSEDED_BY_CORRECTION, ReviewAction, SubmissionState
from .models import Submission

logger = logging.getLogger(__name__)

# Legal transitions (architecture §7.5). captured → queued → synced → under_review → terminal.
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    SubmissionState.CAPTURED: {SubmissionState.QUEUED},
    SubmissionState.QUEUED: {SubmissionState.SYNCED},
    # A delivered record may still be replaced by a correction from the same device,
    # but only until a supervisor claims it — see `_apply_supersede`.
    SubmissionState.SYNCED: {SubmissionState.UNDER_REVIEW, SubmissionState.SUPERSEDED},
    SubmissionState.UNDER_REVIEW: {SubmissionState.APPROVED, SubmissionState.REJECTED, SubmissionState.REDO_REQUESTED},
    SubmissionState.APPROVED: set(),
    SubmissionState.REJECTED: set(),
    SubmissionState.REDO_REQUESTED: set(),
    SubmissionState.SUPERSEDED: set(),
}
# Deliberately unchanged by the supersede work: `list_queue` filters on this set, so a
# superseded record leaves the review queue by construction rather than by a filter
# somebody has to remember to add. Same reason it can never materialize — only approved
# records do, and this state has no edge to approved.
REVIEWABLE_STATES = {SubmissionState.SYNCED, SubmissionState.UNDER_REVIEW}
# States a device is told about via the inbox stream: claimed-for-review + verdicts, plus
# `superseded` so the device converges on the old record's fate even if it never saw the
# batch response that replaced it.
OUTBOUND_STATES = {
    SubmissionState.UNDER_REVIEW,
    SubmissionState.APPROVED,
    SubmissionState.REJECTED,
    SubmissionState.REDO_REQUESTED,
    SubmissionState.SUPERSEDED,
}
#: Review-queue page size (W-NFR-001 server pagination). 50 is roughly a screenful
#: at the reviewer's zoom level; the ceiling keeps a hand-rolled `?limit=100000`
#: from re-creating the unbounded read the pagination exists to prevent.
QUEUE_PAGE_SIZE = 50
MAX_QUEUE_PAGE_SIZE = 200

_ACTION_TARGET = {
    ReviewAction.APPROVE: SubmissionState.APPROVED,
    ReviewAction.REJECT: SubmissionState.REJECTED,
    ReviewAction.REQUEST_REDO: SubmissionState.REDO_REQUESTED,
}

# Per-tool materializers, registered by each tool's phase: fn(submission) -> None.
_MATERIALIZERS: dict[str, Callable[[Submission], None]] = {}

# Per-tool row-delta handlers (W-MON-001). A living-tracker row update rides the
# ordinary sync batch; instead of queueing for review it is applied in the batch
# transaction and the carrier submission is auto-approved (live documents have no
# draft/current split). fn(submission) -> service-style dict:
#   {"success": True, "reason_code": "..."}                       → auto-approve
#   {"success": False, "error_code": "...", "message": "...",
#    "data": {"current_row": {...}}}                              → reject (device re-applies)
# The handler must not mutate anything on the failure path.
_DELTA_HANDLERS: dict[str, Callable[[Submission], dict]] = {}


# Per-tool semantic validators, registered by each tool's phase. JSON Schema
# cannot express cross-field arithmetic (REP-07's immunized ≤ under-5, vials
# used+returned ≤ received — M-REP-002), so a tool may register a checker that
# runs immediately after schema validation on every path (sync batch and direct
# create alike). fn(payload) -> list[{"code", "path", "message"}]; a non-empty
# list rejects the record with the violations as its errors.
_VALIDATORS: dict[str, Callable[[dict], list[dict]]] = {}


def register_validator(tool_code: str, fn: Callable[[dict], list[dict]]) -> None:
    """Register a tool's cross-field validator (its phase owns the rules)."""
    _VALIDATORS[tool_code] = fn


# Per-tool envelope-anchor resolvers. The review queue and every scoped read
# filter on the submission's own project/community columns, so a tool whose
# anchor is implicit in its payload (REP-06/07 reference a DIP day, which owns
# the project) would otherwise sync into a queue nobody can find it in. A
# resolver derives those anchors server-side: fn(payload) -> {"project": id|None,
# "community": id|None}. Only fields the device left blank are filled.
_ANCHOR_RESOLVERS: dict[str, Callable[[dict], dict]] = {}


def register_anchor_resolver(tool_code: str, fn: Callable[[dict], dict]) -> None:
    """Register how a tool derives its project/community anchors from its payload."""
    _ANCHOR_RESOLVERS[tool_code] = fn


# Per-tool ingest handlers (W-REP-008). Two kinds of tool register one:
#
#   * a tool **reviewed on a surface of its own** rather than in the generic queue —
#     a field report becomes a Reports Studio instance the moment it lands, and a
#     REP-03 payment sheet becomes a finance record held against its attendance;
#   * a tool that merely needs a **check the capturer's own scope can answer**, which
#     a materializer cannot do because it runs after approval and cannot refuse
#     anything (MON-04's activity anchor).
#
# The two are independent: registering a handler does not make a tool surface-owned.
# The handler runs inside the record's savepoint, *after* the row exists and any
# superseded record has been retired, and returns a service-style dict:
#   {"success": True}                                             → record accepted, stays `synced`
#   {"success": False, "error_code": "...", "message": "..."}      → record rejected, savepoint rolled back
# Unlike a delta handler it never approves anything: the owning surface decides
# the verdict later (see `advance_owned_submission`). It must not enqueue work
# directly — the enclosing batch transaction has not committed; use
# `transaction.on_commit`.
_INGEST_HANDLERS: dict[str, Callable[[Submission], dict]] = {}

# tool_code → surface name, for tools whose review lives elsewhere. The generic
# queue hides them and `review()` refuses them, so a reviewer is pointed at the
# one place the record can actually be acted on. Only tools registered here may be
# moved by `advance_owned_submission`.
_SURFACE_OWNED: dict[str, str] = {}


def register_ingest_handler(tool_code: str, fn: Callable[[Submission], dict]) -> None:
    """Register what happens to a tool's record the moment it is accepted."""
    _INGEST_HANDLERS[tool_code] = fn


def register_surface_owner(tool_code: str, surface: str) -> None:
    """Declare that `surface` (e.g. "reporting") reviews this tool, not the generic queue."""
    _SURFACE_OWNED[tool_code] = surface


def surface_owner(tool_code: str) -> str:
    """The surface that reviews `tool_code`, or "" for the generic queue."""
    return _SURFACE_OWNED.get(tool_code, "")


def _violation_reason(violations: list[dict], limit: int = 3) -> str:
    """The rejection reason a device shows the field worker: the specific rules in
    plain language, capped so one bad batch record can't produce a wall of text
    (FR-M-050 'submit blocked with the specific rule in plain language')."""
    shown = [v.get("message", "") for v in violations[:limit]]
    extra = len(violations) - len(shown)
    reason = " ".join(m for m in shown if m)
    return f"{reason} (+{extra} more cross-check issue{'s' if extra > 1 else ''})" if extra > 0 else reason


def resolve_deferred_community(community_id):
    """A community reference the device could only name by client_uuid.

    Returns `(community_id_or_None, deferred: bool)`.

    A handset mints its own UUIDs, so a community mapped in the field is named
    by a client_uuid for as long as the device has nothing better — and it has
    nothing better for a long time. `Community` rows are created by
    `materialize_community` on **approval**, so between capture and review the
    id the device holds is the only one that exists anywhere.

    That makes the ordinary field sequence unfileable: map a community, then
    assess it in the same visit with no signal. Both records queue, both push
    together, the MOB-04 is accepted, and the MOB-09 naming it is refused with
    UNKNOWN_REFERENCE — because `community_id` is a foreign key and that value
    is not one. Retrying cannot help; nor can the worker, who has nothing to
    edit. Reported from the field 2026-08-17, costing a completed needs
    assessment.

    Resolution cannot happen at ingest, because there is genuinely nothing to
    resolve to yet. So the reference is **deferred**: the record is accepted
    with a null anchor and the client_uuid stays in its payload, where
    `backfill_deferred_communities` picks it up the moment the community is
    materialized. Nothing is lost and nothing is guessed — the anchor is simply
    filled in when it becomes knowable.

    Only a reference this instance can vouch for is deferred. A value matching
    no submission on record is a genuinely dangling reference and still fails
    loudly, because silently nulling it would file a record against nothing and
    report success.
    """
    if not community_id:
        return community_id, False
    # Through `projects.services`, never `projects.models` — another module's
    # models are private and import-linter enforces it (W-BE-001).
    from projects.services import CommunityService

    if CommunityService.exists(community_id):
        return community_id, False

    # The client_uuid of a mob04 whose community has since been materialized:
    # resolvable now, and the common case once review has caught up.
    source = Submission.objects.filter(client_uuid=community_id, tool_code="mob04_community").first()
    if source is None:
        return community_id, False  # nothing on record — let the FK refuse it
    materialized = CommunityService.id_for_source_submission(source.id)
    if materialized is not None:
        return materialized, False
    return None, True


def backfill_deferred_communities(community_id, source_client_uuid, *, exclude_submission_id=None) -> int:
    """Link records that named a community before it existed (W-SYS-026).

    Runs when `projects` publishes `community.materialized` — the first moment
    the anchor these records were waiting for can be known. Matches on the
    payload the device sent: the client_uuid is still in there, untouched,
    because `resolve_deferred_community` nulls only the column and never edits a
    worker's answers.

    Takes plain ids rather than model instances because it is reached across an
    event boundary, where a payload is a dict of strings and `projects` cannot
    hand over one of its objects (it is the lower layer — W-BE-001).

    Returns how many were linked, for the subscriber's log: a silent back-fill
    and a back-fill that never ran look identical from the outside, and telling
    them apart is the whole reason the count is recorded.
    """
    if not source_client_uuid:
        # Materialization is also driven from web paths and from fixtures that
        # pass a stand-in with no client_uuid. Nothing was captured by a handset,
        # so nothing can be waiting on it.
        return 0

    pending = Submission.objects.filter(
        community__isnull=True,
        payload__community=str(source_client_uuid),
    )
    if exclude_submission_id:
        pending = pending.exclude(id=exclude_submission_id)
    return pending.update(community_id=community_id)


def _on_community_materialized(payload: dict) -> None:
    """`community.materialized` subscriber — the higher half of W-SYS-026.

    Registered from `WorkflowConfig.ready()`. `common.events.publish` swallows
    whatever this raises, which is the property the back-fill needs and states
    plainly: a supervisor's approval must never fail over bookkeeping that can
    be repaired later. A record left unanchored is visible and fixable; an
    approval that will not go through is neither.
    """
    linked = backfill_deferred_communities(
        payload.get("community"),
        payload.get("source_client_uuid"),
        exclude_submission_id=payload.get("source_submission"),
    )
    if linked:
        logger.info(
            "Linked %s deferred submission(s) to community %s (source %s)",
            linked,
            payload.get("community"),
            payload.get("source_submission"),
        )


def _refuse_out_of_scope(requester, project_id, tool_code: str, payload: dict) -> Optional[dict]:
    """Refuse a record filed against a project the capturer is not assigned to
    (W-SYS-024), or — for MOB-04 — into a state that project does not cover
    (W-SYS-023). Returns a refusal dict, or None to proceed.

    The gate keys on the capturer *having* assignments at all. Mobile sessions
    always do, because login refuses without one (W-SYS-025). Web *visibility*
    is project-scoped too since phase 53 (`identity.scope_to_projects`); this
    gate stays the push-time check, and still lets an unassigned web caller's
    own submissions through rather than inventing a project for them.

    Push time is the right place for both checks: it is the last moment the
    person who captured the record is still holding the handset. The same
    mistake caught at review is a message to somebody who cannot fix it, and
    caught at materialization is approved work that has to be unpicked.
    """
    from identity.services import assigned_project_ids

    # A community can be mapped once per project (phase 52). Refused here, at push,
    # where the worker can still act on it — the same reasoning as the state check.
    if tool_code == "mob04_community" and project_id:
        from projects.services import CommunityService

        duplicate = CommunityService.duplicate_refusal(project_id, payload.get("state"), payload.get("lga"), payload.get("ward"), payload.get("settlement_name"))
        if duplicate:
            return {"success": False, "message": duplicate["message"], "error_code": "DUPLICATE"}

    assignments = assigned_project_ids(requester)
    if not assignments:
        return None

    if project_id and UUID(str(project_id)) not in assignments:
        return {
            "success": False,
            "message": "You are not assigned to the project this record was captured for.",
            "error_code": "FORBIDDEN",
        }

    if tool_code == "mob04_community" and project_id:
        from projects.services import CommunityService

        out_of_scope = CommunityService.state_out_of_scope(project_id, payload.get("state"))
        if out_of_scope:
            return {"success": False, "message": out_of_scope["message"], "error_code": "VALIDATION_ERROR"}
    return None


class _DeltaRejected(Exception):
    """Raised inside the create savepoint to roll back a rejected row delta."""

    def __init__(self, result: dict):
        self.result = result
        super().__init__(result.get("message", "Row delta rejected."))


class _IngestRejected(Exception):
    """Raised inside the create savepoint to roll back a record its surface refused."""

    def __init__(self, result: dict):
        self.result = result
        super().__init__(result.get("message", "Record refused."))


# --------------------------------------------------------------------------- #
# Pre-approval corrections (M-MOB05-040, M-DATA-003, contract §7.6)
# --------------------------------------------------------------------------- #
# A field worker who notices a mistake after the batch has gone should not have to
# choose between a duplicate and silence. The device mints a fresh client_uuid for the
# corrected record and points `supersedes` at the original; the server links the pair
# and retires the original.
#
# The window closes when a supervisor claims the record. That is narrower than
# M-MOB05-040's literal "until approved", and deliberately so: pulling a record out from
# under a reviewer mid-review costs somebody real work and makes the review audit read
# like the record changed under their hands. M-DATA-003's single-owner stance is the
# tie-breaker, and eHA should confirm it.
def _resolve_supersede_target(data: dict, tool_code: str) -> tuple[Optional[Submission], Optional[dict]]:
    """`(target, None)` when the reference is usable, `(None, refusal)` when it is not.

    The reference is a **client_uuid scoped to the sending device** — the same
    cross-reference convention the contract uses everywhere else (§2's `id_map`), and it
    means a device can only ever replace its own record: single-owner capture, M-SYS-005.
    """
    reference = data.get("supersedes")
    if not reference:
        return None, None

    target = Submission.objects.filter(device_id=data["device_id"], client_uuid=reference).first()
    if not target:
        return None, {
            "success": False,
            "message": "The record this correction replaces was never received by the server. Send it as a new record instead.",
            "error_code": "VALIDATION_ERROR",
        }
    if target.tool_code != tool_code:
        return None, {
            "success": False,
            "message": f"A {tool_code} record cannot replace a {target.tool_code} record.",
            "error_code": "VALIDATION_ERROR",
        }
    if target.state == SubmissionState.APPROVED:
        return None, {
            "success": False,
            "message": "That record has already been approved and is now official. A correction has to be made by a supervisor on the web.",
            "error_code": "INVALID_TRANSITION",
        }
    if target.state == SubmissionState.UNDER_REVIEW:
        return None, {
            "success": False,
            "message": "A supervisor is reviewing that record right now. Wait for their verdict, then send your correction.",
            "error_code": "INVALID_TRANSITION",
        }
    return target, None


def _retire_superseded(target: Submission, replacement: Submission) -> None:
    """Take the replaced record out of the review flow.

    Only a `synced` record changes state. A `rejected` or `redo_requested` target is
    already terminal and already out of every queue, so it is linked and left alone —
    which is also the after-rejection versioning the contract has promised since v1
    (§4) and nothing had implemented.

    Idempotent: a record already retired for this same replacement is left as it is, so a
    raced retry cannot double-transition it.
    """
    if target.state == SubmissionState.SUPERSEDED:
        return
    if target.state != SubmissionState.SYNCED:
        return
    target.state = SubmissionState.SUPERSEDED
    target.reason_code = REASON_SUPERSEDED_BY_CORRECTION
    target.reason = f"Replaced by a corrected record from the same device ({replacement.client_uuid})."
    target.save(update_fields=["state", "reason_code", "reason", "updated_at"])


def submission_labels(ids) -> dict:
    """{id: label} for submissions another submission references (MOB-10 names a
    MOB-09 assessment). Registered with `forms_engine.display`, which sits below
    this module and cannot import it."""
    wanted = list(dict.fromkeys(str(i) for i in (ids or []) if i))
    if not wanted:
        return {}
    labels = {}
    for row in Submission.objects.filter(id__in=wanted).select_related("community").only("id", "tool_code", "created_at", "community__settlement_name"):
        community = row.community.settlement_name if row.community_id else ""
        stamp = row.created_at.date().isoformat()
        labels[str(row.id)] = f"{community} · {stamp}" if community else f"{row.tool_code} · {stamp}"
    return labels


def register_workflow_display_resolvers() -> None:
    """Teach forms_engine how to name a referenced submission (called from ready())."""
    from forms_engine.display import register_entity_resolver

    register_entity_resolver("submission", submission_labels)


def purge_device_submissions(device_id: str, *, project_id=None) -> int:
    """Delete every record a (seed) device pushed — the demo reset's half of
    `seed_demo_reporting --purge`. Returns how many rows went. Not a service verb:
    real devices never have their records deleted, only superseded."""
    qs = Submission.objects.filter(device_id=device_id)
    if project_id:
        qs = qs.filter(project_id=project_id)
    return qs.delete()[0]


def register_materializer(tool_code: str, fn: Callable[[Submission], None]) -> None:
    """Register how an approved submission's payload becomes typed rows (its phase owns this)."""
    _MATERIALIZERS[tool_code] = fn


def register_delta_handler(tool_code: str, fn: Callable[[Submission], dict]) -> None:
    """Register how a row-delta submission is applied + auto-approved (its phase owns this)."""
    _DELTA_HANDLERS[tool_code] = fn


def _authenticated(user: Any) -> bool:
    return user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False)


def _bounded(value, *, default: int, low: int, high: Optional[int]) -> int:
    """A query-string integer, clamped. Junk falls back to the default rather than
    500-ing — a paginated list must survive `?limit=all`."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    number = max(low, number)
    return min(number, high) if high is not None else number


def _submitter_label(user) -> Optional[str]:
    if not user:
        return None
    # created_by is an ORM relation to the user model — no cross-module model import.
    full = user.get_full_name() if hasattr(user, "get_full_name") else ""
    return full or getattr(user, "email", None)


def _serialize(s: Submission, *, detail: bool = False, titles: Optional[dict] = None) -> dict:
    tool_name = titles.get(s.tool_code) if titles is not None else FormsEngineService.title_for(s.tool_code)
    data = {
        "id": str(s.id),
        "tool_code": s.tool_code,
        "tool_name": tool_name or s.tool_code,
        "form_version": s.form_version,
        "state": s.state,
        "project": str(s.project_id) if s.project_id else None,
        "community": str(s.community_id) if s.community_id else None,
        "community_name": s.community.settlement_name if s.community_id else None,
        "submitted_by": _submitter_label(s.created_by),
        "reason_code": s.reason_code,
        "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
        "created_at": s.created_at.isoformat(),
    }
    if detail:
        data["payload"] = s.payload
        # The same answers, resolved against the document this submission was
        # captured under: the tool's sections and labels, option codes and entity
        # ids turned into names (FR-W-040 §2). `payload` stays verbatim beside it —
        # the reviewer keeps a raw view, and the machine consumers of this shape
        # are unaffected.
        data["display"] = FormsEngineService.describe_payload(s.tool_code, s.form_version, s.payload or {})
        data["reason"] = s.reason
        data["captured_at"] = s.captured_at.isoformat() if s.captured_at else None
        data["device_id"] = s.device_id
    return data


class WorkflowService:
    @staticmethod
    def create_submission(requester, data: dict) -> dict:
        """Validate a payload against its captured schema version and record the submission."""
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}

        tool_code = data["tool_code"]
        form_version = int(data.get("form_version", 1))
        payload = data.get("payload", {})

        if not FormsEngineService.has_published(tool_code, form_version):
            return {"success": False, "message": f"No published schema for {tool_code} v{form_version}.", "error_code": "VALIDATION_ERROR"}
        validation = FormsEngineService.validate(tool_code, form_version, payload)
        if not validation["success"]:
            return {"success": False, "message": validation["message"], "error_code": "VALIDATION_ERROR", "data": {"errors": validation["errors"]}}

        # Cross-field checks the schema can't express (server mirrors the device).
        validator = _VALIDATORS.get(tool_code)
        if validator:
            violations = validator(payload)
            if violations:
                return {"success": False, "message": _violation_reason(violations), "error_code": "VALIDATION_ERROR", "data": {"errors": violations}}

        # Idempotency (P-QA-2): a repeat (device_id, client_uuid) returns the existing record.
        #
        # Note what this does *not* do: it never applies the incoming payload to the
        # existing row. That is what makes a retried batch safe, and it is exactly why a
        # correction cannot be sent by re-pushing the same client_uuid — the device mints a
        # new one and points `supersedes` at the old record instead (contract §7.6).
        existing = Submission.objects.filter(device_id=data["device_id"], client_uuid=data["client_uuid"]).first()
        if existing:
            return {"success": True, "message": "Submission already recorded.", "data": _serialize(existing, detail=True)}

        # Pre-approval correction (M-MOB05-040, contract §7.6): resolve the record this one
        # replaces before creating anything, so a bad reference costs one rejected record
        # rather than an orphaned submission.
        superseded, refusal = _resolve_supersede_target(data, tool_code)
        if refusal:
            return refusal

        # Fill anchors the device didn't send but the payload implies, so the
        # record lands in the right scoped queue (see _ANCHOR_RESOLVERS).
        project_id, community_id = data.get("project"), data.get("community")
        resolver = _ANCHOR_RESOLVERS.get(tool_code)
        if resolver and not (project_id and community_id):
            anchors = resolver(payload) or {}
            project_id = project_id or anchors.get("project")
            community_id = community_id or anchors.get("community")

        # A community the device could only name by client_uuid: resolved if the
        # community has since been materialized, deferred if it has not, and
        # left alone if this instance has never heard of it (see
        # `resolve_deferred_community`).
        community_id, community_deferred = resolve_deferred_community(community_id)

        refusal = _refuse_out_of_scope(requester, project_id, tool_code, payload)
        if refusal:
            return refusal

        delta_handler = _DELTA_HANDLERS.get(tool_code)
        ingest_handler = _INGEST_HANDLERS.get(tool_code)
        try:
            # Savepoint so a bad FK — or a rejected row delta — rolls back only this
            # record, never poisoning the enclosing batch transaction (the sync
            # batch commits one atomic for the whole batch).
            with transaction.atomic():
                submission = Submission.objects.create(
                    device_id=data["device_id"],
                    client_uuid=data["client_uuid"],
                    tool_code=tool_code,
                    form_version=form_version,
                    project_id=project_id,
                    community_id=community_id,
                    payload=payload,
                    state=data.get("state", SubmissionState.SYNCED),
                    captured_at=data.get("captured_at"),
                    supersedes=superseded,
                    created_by=requester if getattr(requester, "pk", None) else None,
                )
                if superseded is not None:
                    # Inside the same savepoint as the create: the pair moves together or
                    # not at all, so a failure can never leave a correction stored with the
                    # record it replaced still sitting in a supervisor's queue.
                    _retire_superseded(superseded, submission)
                if delta_handler:
                    # Living-tracker row update (W-MON-001): apply in-transaction and
                    # auto-approve, or roll the carrier back and reject it.
                    outcome = delta_handler(submission)
                    if not outcome.get("success"):
                        raise _DeltaRejected(outcome)
                    submission.state = SubmissionState.APPROVED
                    submission.reason_code = outcome.get("reason_code", "")
                    submission.reviewed_by = requester if getattr(requester, "pk", None) else None
                    submission.reviewed_at = timezone.now()
                    submission.save(update_fields=["state", "reason_code", "reviewed_by", "reviewed_at", "updated_at"])
                if ingest_handler:
                    # Surface-owned tool (W-REP-008): let the owning surface build its
                    # own record now, or refuse this one cleanly. The submission stays
                    # `synced`; its verdict arrives through `advance_owned_submission`.
                    outcome = ingest_handler(submission)
                    if not outcome.get("success"):
                        raise _IngestRejected(outcome)
                # Force the DEFERRED foreign keys to be checked HERE, inside this
                # record's savepoint, so the `except IntegrityError` below actually
                # catches a bad `project`/`community`/`supersedes` reference.
                #
                # Without this the savepoint and the handler are both decoration:
                # Django creates FKs `DEFERRABLE INITIALLY DEFERRED`, so the row
                # saves happily and the violation is raised at the *enclosing*
                # COMMIT — which for a sync push is `SyncapiService.push_batch`'s
                # single atomic for the whole batch. A device sent a `project` id
                # for a project that had been recreated server-side under a new id,
                # and the result was a **500** for the entire batch instead of one
                # rejected record (2026-07-30). A 500 is a transport failure by
                # contract, so the handset retried the identical bytes forever;
                # because an in-flight batch holds the head of its outbox queue,
                # that one stale reference stopped the device syncing anything at
                # all. Up to 200 healthy captures went down with it each time.
                #
                # See `common/db.py`, which was written for exactly this class of
                # bug and names this exact failure mode.
                assert_constraints()
        except _DeltaRejected as exc:
            r = exc.result
            detail = r.get("data") or {}
            errors = detail.get("errors")
            if not isinstance(errors, list):
                # The one-error case: flatten `data` onto the entry so a stale
                # row_version carries its `current_row` where the device looks for it.
                error = {"error_code": r.get("error_code", "VALIDATION_ERROR")}
                error.update(detail)
                errors = [error]
            # …and when the handler already produced an `errors` list (a coded column
            # refused against its option list), pass it through rather than wrapping it,
            # or the device reads `errors[0].errors` and finds nothing it branches on.
            return {"success": False, "message": r.get("message", "Row delta rejected."), "error_code": r.get("error_code", "VALIDATION_ERROR"), "data": {"errors": errors}}
        except _IngestRejected as exc:
            r = exc.result
            detail = r.get("data") or {}
            errors = detail.get("errors")
            if not isinstance(errors, list):
                errors = [{"code": r.get("error_code", "VALIDATION_ERROR"), "path": detail.get("path", ""), "message": r.get("message", "")}]
            return {"success": False, "message": r.get("message", "Record refused."), "error_code": r.get("error_code", "VALIDATION_ERROR"), "data": {"errors": errors}}
        except IntegrityError:
            # Deliberately not naming which reference: telling them apart would mean
            # querying another module's models, and the worker's next step is the
            # same either way — this record points at something the server does not
            # have, and a supervisor has to look. `errors[]` carries the machine
            # code so a client can be specific if it wants to be.
            return {
                "success": False,
                "message": "This record refers to a project or community that no longer exists on the server.",
                "error_code": "VALIDATION_ERROR",
                "data": {"errors": [{"code": "UNKNOWN_REFERENCE", "path": "project", "message": "Unknown project or community reference."}]},
            }

        AuditService.record(actor=requester, verb=AuditVerb.CREATE, entity_type="workflow.Submission", entity_id=submission.id, metadata={"tool": tool_code, "state": submission.state})
        if superseded is not None:
            # Audited on the *old* row too: "why did this record stop mid-review" has to be
            # answerable from the retired record's own trail, not only from its replacement.
            AuditService.record(
                actor=requester,
                verb=AuditVerb.UPDATE,
                entity_type="workflow.Submission",
                entity_id=superseded.id,
                metadata={"superseded_by": str(submission.id), "superseded_by_client_uuid": str(submission.client_uuid), "to": superseded.state},
            )
        if delta_handler:
            meta = {"to": submission.state, "reason_code": submission.reason_code}
            AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type="workflow.Submission", entity_id=submission.id, metadata=meta)
        if submission.state == SubmissionState.SYNCED and not _SURFACE_OWNED.get(tool_code):
            # A record is waiting in the generic review queue (phase 56: reviewers'
            # notifications). Surface-owned tools announce themselves from their own
            # surface — a field report arrives as a report, not as a queue row.
            events.publish(
                "submission.received",
                {
                    "submission": str(submission.id),
                    "tool_code": tool_code,
                    "project": str(project_id) if project_id else None,
                    "community": str(community_id) if community_id else None,
                    "actor": str(requester.pk) if getattr(requester, "pk", None) else None,
                },
            )
        return {"success": True, "message": "Submission recorded.", "http_status": 201, "data": _serialize(submission, detail=True)}

    @staticmethod
    @transaction.atomic
    def transition(requester, submission: Submission, target: str, *, reason_code: str = "", reason: str = "", ip=None) -> dict:
        """Move a submission to `target` if the edge is legal; review edges require permission + audit."""
        if target not in ALLOWED_TRANSITIONS.get(submission.state, set()):
            return {"success": False, "message": f"Illegal transition {submission.state} → {target}.", "error_code": "INVALID_TRANSITION"}

        is_review_edge = target in {SubmissionState.APPROVED, SubmissionState.REJECTED, SubmissionState.REDO_REQUESTED} or submission.state == SubmissionState.SYNCED
        if is_review_edge:
            auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
            if not auth["success"]:
                return auth

        return WorkflowService._finalize_transition(requester, submission, target, reason_code=reason_code, reason=reason, ip=ip)

    @staticmethod
    def _finalize_transition(
        requester, submission: Submission, target: str, *, reason_code: str = "", reason: str = "", ip=None, metadata: Optional[dict] = None
    ) -> dict:
        """The part of `transition` after the edge and the permission have been checked:
        stamp, audit, materialize on approval, and tell the bus. Shared with
        `advance_owned_submission`, whose permission check happened on another surface."""
        submission.state = target
        update_fields = ["state", "updated_at"]
        if target in {SubmissionState.APPROVED, SubmissionState.REJECTED, SubmissionState.REDO_REQUESTED}:
            submission.reviewed_by = requester if getattr(requester, "pk", None) else None
            submission.reviewed_at = timezone.now()
            submission.reason_code = reason_code
            submission.reason = reason
            update_fields += ["reviewed_by", "reviewed_at", "reason_code", "reason"]
        submission.save(update_fields=update_fields)

        audit_meta = {"to": target, "reason_code": reason_code, **(metadata or {})}
        AuditService.record(actor=requester, verb=AuditVerb.REVIEW, entity_type="workflow.Submission", entity_id=submission.id, metadata=audit_meta, ip=ip)

        if target in {SubmissionState.APPROVED, SubmissionState.REJECTED, SubmissionState.REDO_REQUESTED} and not _SURFACE_OWNED.get(submission.tool_code):
            # The verdict, for whoever filed the record (phase 56). Separate from
            # `submission.approved` below, which is a frozen webhook contract and is
            # only about approvals.
            events.publish(
                "submission.reviewed",
                {
                    "submission": str(submission.id),
                    "tool_code": submission.tool_code,
                    "state": target,
                    "reason": reason,
                    "project": str(submission.project_id) if submission.project_id else None,
                    "submitter": str(submission.created_by_id) if submission.created_by_id else None,
                    "actor": str(requester.pk) if getattr(requester, "pk", None) else None,
                },
            )
        if target == SubmissionState.APPROVED:
            materializer = _MATERIALIZERS.get(submission.tool_code)
            if materializer:
                materializer(submission)  # promote JSONB → typed rows (per-tool)
            # Tell whoever is listening (phase 24: outbound webhooks) that a record
            # became publishable. `publish` swallows subscriber failures, and this
            # runs after the materializer so a subscriber never sees a half-promoted
            # record — a dead endpoint can never block an approval.
            events.publish(
                "submission.approved",
                {
                    "submission": str(submission.id),
                    "tool_code": submission.tool_code,
                    "form_version": submission.form_version,
                    "project": str(submission.project_id) if submission.project_id else None,
                    "community": str(submission.community_id) if submission.community_id else None,
                    "approved_at": submission.reviewed_at.isoformat() if submission.reviewed_at else None,
                },
            )

        return {"success": True, "message": f"Submission moved to {target}.", "data": _serialize(submission)}

    @staticmethod
    def review(requester, submission_id, action: str, reason_code: str = "", reason: str = "", ip=None) -> dict:
        """Supervisor review action (approve/reject/request_redo) with a reason (W-SYS-040)."""
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        target = _ACTION_TARGET.get(action)
        if not target:
            return {"success": False, "message": "Unknown review action.", "error_code": "VALIDATION_ERROR"}
        if action in (ReviewAction.REJECT, ReviewAction.REQUEST_REDO) and not (reason_code or reason):
            return {"success": False, "message": "A reason is required to reject or request a redo.", "error_code": "VALIDATION_ERROR"}

        submission = Submission.objects.filter(id=submission_id).first()
        if not submission:
            return {"success": False, "message": "Submission not found.", "error_code": "NOT_FOUND"}
        owner = _SURFACE_OWNED.get(submission.tool_code)
        if owner:
            return {"success": False, "message": f"This record is reviewed in {owner.replace('_', ' ')} (Reports Studio), not from the review queue.", "error_code": "INVALID_TRANSITION"}
        if submission.state not in REVIEWABLE_STATES:
            return {"success": False, "message": f"Submission in state '{submission.state}' is not reviewable.", "error_code": "INVALID_TRANSITION"}

        # A synced submission is claimed into review first, then resolved — both edges are legal.
        if submission.state == SubmissionState.SYNCED:
            claimed = WorkflowService.transition(requester, submission, SubmissionState.UNDER_REVIEW, ip=ip)
            if not claimed["success"]:
                return claimed
        return WorkflowService.transition(requester, submission, target, reason_code=reason_code, reason=reason, ip=ip)

    @staticmethod
    @transaction.atomic
    def advance_owned_submission(
        actor, submission_id, target: str, *, reason_code: str = "", reason: str = "", ip=None, surface_ref: Optional[dict] = None
    ) -> dict:
        """Move a **surface-owned** submission to `under_review`, `approved` or
        `rejected` on behalf of the surface that reviews it (W-REP-008).

        There is deliberately no `authorize()` here, and that is not a gap: the owning
        surface has already authorized its own verb — `ReportService.approve` checks
        `approve_reports` before calling this — and asking for `review_submissions` as
        well would make a report approver need a permission for a queue they never see.
        What keeps this from being a generic bypass is the ownership check: a tool not
        registered with `register_surface_owner` is refused outright, so an ordinary
        `mob02_screening` can never be approved through it (W-SYS-002 is satisfied at
        the calling service, and the audit row names the surface and the report).

        Idempotent — a submission already at `target` is a success — and it walks the
        legal edges (`synced → under_review → approved|rejected`) rather than jumping
        them, so the state machine stays the only source of truth about what may
        follow what.

        `rejected` is here for a verdict the surface reaches on its own evidence
        rather than a reviewer's judgement: a REP-03 payment sheet held for its
        attendance, whose attendance then arrives naming people the sheet does not
        pay, is refused by a rule and nobody is in the room. It carries a reason for
        the same reason the queue's rejection does — the worker reads it in their
        outcomes and re-files — so a rejection without one is refused here.
        """
        if target not in {SubmissionState.UNDER_REVIEW, SubmissionState.APPROVED, SubmissionState.REJECTED}:
            return {"success": False, "message": f"A surface may only claim, approve or reject a record, not move it to '{target}'.", "error_code": "INVALID_TRANSITION"}
        if target == SubmissionState.REJECTED and not (reason_code or reason):
            return {"success": False, "message": "A reason is required to reject a record.", "error_code": "VALIDATION_ERROR"}
        submission = Submission.objects.select_for_update().filter(id=submission_id).first()
        if not submission:
            return {"success": False, "message": "Submission not found.", "error_code": "NOT_FOUND"}
        surface = _SURFACE_OWNED.get(submission.tool_code)
        if not surface:
            return {"success": False, "message": f"{submission.tool_code} is reviewed from the review queue, not by a surface.", "error_code": "FORBIDDEN"}
        if submission.state == target:
            return {"success": True, "message": f"Submission already {target}.", "data": _serialize(submission)}

        path = []
        if submission.state == SubmissionState.SYNCED:
            path.append(SubmissionState.UNDER_REVIEW)
        if target in (SubmissionState.APPROVED, SubmissionState.REJECTED) and (submission.state in (SubmissionState.SYNCED, SubmissionState.UNDER_REVIEW)):
            path.append(target)
        if not path or path[-1] != target:
            return {"success": False, "message": f"Illegal transition {submission.state} → {target}.", "error_code": "INVALID_TRANSITION"}

        metadata = {"surface": surface, "via": "advance_owned_submission", **(surface_ref or {})}
        result = None
        for step in path:
            if step not in ALLOWED_TRANSITIONS.get(submission.state, set()):
                return {"success": False, "message": f"Illegal transition {submission.state} → {step}.", "error_code": "INVALID_TRANSITION"}
            result = WorkflowService._finalize_transition(actor, submission, step, reason_code=reason_code, reason=reason, ip=ip, metadata=metadata)
        return result

    @staticmethod
    def submission_state(submission_id) -> Optional[str]:
        """The bare state of one submission, for a surface that mirrors it (a report
        detail shows what the handset will be told). A state string discloses nothing
        scoped, so this is intentionally unauthenticated at the service layer."""
        if not submission_id:
            return None
        return Submission.objects.filter(id=submission_id).values_list("state", flat=True).first()

    @staticmethod
    def submission_for_client(requester, client_uuid) -> Optional[str]:
        """The id of the submission *this user* filed under a device `client_uuid`, or
        None. Evidence handed in beside a push record (an activity's photographs, phase
        49) names its record the only way a device can — and a client_uuid is unique per
        device, not per instance, so it is narrowed to the requester's own filings."""
        if not client_uuid or not getattr(requester, "pk", None):
            return None
        found = Submission.objects.filter(client_uuid=client_uuid, created_by=requester).order_by("-created_at").values_list("id", flat=True).first()
        return str(found) if found else None

    @staticmethod
    def submission_lineage(submission_id) -> list:
        """A submission and every earlier version it replaced (M-DATA-003, §7.6),
        newest first. A corrected report keeps the pictures its first version was filed
        with — the device does not photograph the meeting twice."""
        ids, seen = [], set()
        current = str(submission_id) if submission_id else ""
        while current and current not in seen:
            seen.add(current)
            ids.append(current)
            parent = Submission.objects.filter(id=current).values_list("supersedes_id", flat=True).first()
            current = str(parent) if parent else ""
        return ids

    @staticmethod
    def list_queue(requester, filters: Optional[dict] = None) -> dict:
        """One page of the review queue, newest first.

        Paginated on the server (W-NFR-001): the queue is the busiest screen in the
        product and grows without bound between review sessions, so materializing all
        of it was the one read that missed its p95 target at scale — measured at 550 ms
        for 50k submissions in `perf_bench`, against a 500 ms budget. A page keeps it
        flat regardless of backlog, and `count` still tells the reviewer how much work
        is waiting.
        """
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        filters = filters or {}
        qs = Submission.objects.select_related("created_by", "community")
        if _SURFACE_OWNED:
            # Field reports and their kin are reviewed on their own surface (W-REP-008);
            # showing them here would offer a verdict `review()` then refuses.
            qs = qs.exclude(tool_code__in=list(_SURFACE_OWNED))
        state = filters.get("state")
        qs = qs.filter(state=state) if state else qs.filter(state__in=list(REVIEWABLE_STATES))
        if filters.get("tool_code"):
            qs = qs.filter(tool_code=filters["tool_code"])
        if filters.get("project"):
            qs = qs.filter(project_id=filters["project"])
        qs = scope_queryset(requester, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")

        limit = _bounded(filters.get("limit"), default=QUEUE_PAGE_SIZE, low=1, high=MAX_QUEUE_PAGE_SIZE)
        offset = _bounded(filters.get("offset"), default=0, low=0, high=None)
        total = qs.count()
        # `-created_at, -id`: Submission.Meta orders by created_at alone, and UUIDv7
        # ids are time-ordered, so the tiebreak keeps a page boundary stable when two
        # records share a timestamp (a sync batch commits many in the same instant).
        rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
        titles = FormsEngineService.titles_for([s.tool_code for s in rows])
        return {
            "success": True,
            "message": "Review queue.",
            "data": {
                "items": [_serialize(s, titles=titles) for s in rows],
                "count": total,
                "limit": limit,
                "offset": offset,
            },
        }

    @staticmethod
    def in_review_scope(user, submission_id) -> bool:
        """Would this record appear in `user`'s review queue? (phase 56)

        The notifications module asks this before telling a reviewer about a record,
        so a reviewer is told about exactly the records their queue shows them — the
        same `scope_queryset` call, not a second reading of the scope rules.
        """
        if not _authenticated(user) or not submission_id:
            return False
        qs = Submission.objects.filter(id=submission_id)
        qs = scope_queryset(user, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")
        return qs.exists()

    @staticmethod
    def get_submission(requester, submission_id) -> dict:
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        # Scoped like the queue it is opened from. Detail was unscoped until the
        # payload started resolving to names: a reviewer outside the record's
        # geography could always fetch it by id, but a wall of UUIDs disclosed
        # nothing readable — "Rurum ward, Kano" does (W-SYS-002).
        qs = Submission.objects.select_related("created_by", "community")
        qs = scope_queryset(requester, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")
        submission = qs.filter(id=submission_id).first()
        if not submission:
            return {"success": False, "message": "Submission not found.", "error_code": "NOT_FOUND"}
        return {"success": True, "message": "Submission retrieved.", "data": _serialize(submission, detail=True)}

    @staticmethod
    def list_device_outcomes(requester, device_id: str, since_ts=None, since_id: str = "", limit: int = 500) -> dict:
        """Review outcomes for a device's own submissions — the /sync/inbox stream source (M-DATA-002).

        Delivers state transitions the device cares about (claimed for review through
        the terminal verdicts), cursored on (updated_at, id) so a resumed pull returns
        only deltas. The device owner reads its own records; no review permission needed.
        """
        if not _authenticated(requester):
            return {"success": False, "message": "Authentication required.", "error_code": "UNAUTHORIZED"}
        from common.cursors import delta_q

        qs = Submission.objects.filter(device_id=device_id, state__in=list(OUTBOUND_STATES)).filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")[:limit]
        outcomes = []
        for s in qs:
            outcomes.append(
                {
                    "server_id": str(s.id),
                    "client_uuid": str(s.client_uuid),
                    "tool_code": s.tool_code,
                    "state": s.state,
                    "reason_code": s.reason_code,
                    "reason": s.reason,
                    "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
                    "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                    "id": str(s.id),
                }
            )
        return {"success": True, "message": "Device review outcomes retrieved.", "data": outcomes}

    @staticmethod
    def approved_delta(requester, *, since_ts=None, since_id: str = "", limit: int = 200, tool_code: str = "", project=None) -> dict:
        """**Approved** submissions after the (updated_at, id) cursor — the public
        API's Fetch-Connector diet (SAD §6.6, phase 24).

        Approved-only is a property of this method, not of its caller: the filter is
        written here, next to the state machine that owns the word "approved" (§7.5),
        so no integration surface can accidentally publish the operational pool
        nationally. The ordering is the same total order the sync streams use, so a
        re-fetch from a stored cursor yields neither gaps nor duplicates.

        `payload` is included: the middleware transforms raw answers into DHIS2 data
        values, and the point of the seam is that it does that work, not us.
        """
        auth = authorize(requester, Permission.REVIEW_SUBMISSIONS)
        if not auth["success"]:
            return auth
        from common.cursors import delta_q

        qs = Submission.objects.select_related("community", "community__state", "community__lga", "community__ward").filter(state=SubmissionState.APPROVED)
        if tool_code:
            qs = qs.filter(tool_code=tool_code)
        if project:
            qs = qs.filter(project_id=project)
        qs = scope_queryset(requester, qs, state_field="community__state_id", lga_field="community__lga_id", ward_field="community__ward_id", project_field="project_id")
        rows = list(qs.filter(delta_q(since_ts, since_id)).order_by("updated_at", "id")[: max(1, min(int(limit or 200), 500))])
        titles = FormsEngineService.titles_for([s.tool_code for s in rows])
        items = [
            {
                "id": str(s.id),
                "tool_code": s.tool_code,
                "tool_name": titles.get(s.tool_code, s.tool_code),
                "form_version": s.form_version,
                "project": str(s.project_id) if s.project_id else None,
                "community": str(s.community_id) if s.community_id else None,
                "community_name": s.community.settlement_name if s.community_id else "",
                # Geo codes, not names: the middleware crosswalks codes to DHIS2 org units.
                "org_unit": (
                    {
                        "state_code": s.community.state.code if s.community_id else "",
                        "lga_code": s.community.lga.code if s.community_id else "",
                        "ward_code": s.community.ward.code if s.community_id else "",
                    }
                    if s.community_id
                    else {}
                ),
                "payload": s.payload,
                "captured_at": s.captured_at.isoformat() if s.captured_at else None,
                "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }
            for s in rows
        ]
        return {"success": True, "message": "Approved submissions.", "data": items}

    @staticmethod
    def id_map_for_device(device_id: str) -> dict[str, str]:
        """client_uuid → server_id map for a device's submissions (M-DATA-004 cross-tool remap).

        Internal composition helper for the sync batch response; the caller has already
        authorized the request and enforced device binding.
        """
        return {str(client_uuid): str(sid) for sid, client_uuid in Submission.objects.filter(device_id=device_id).values_list("id", "client_uuid")}


# --------------------------------------------------------------------------- #
# refdata reference-count: a submission's reference fields hold geo/registry ids
# --------------------------------------------------------------------------- #
#: The refdata rows a form's `reference` widget can store (rendering.REFERENCE_ENTITIES).
_REFERENCED_REFDATA = ("State", "LGA", "Ward", "Settlement", "ExternalOrganization", "HealthFacility")


def submissions_referencing(obj: Any) -> int:
    """Submissions whose payload carries `obj`'s id anywhere (a text match on the JSON).

    A reference field stores the id inside variable JSON, so no FK protects it. The
    scan is too slow for every listed row, so refdata runs it only before a delete.
    """
    return Submission.objects.filter(payload__icontains=str(obj.id)).count()


def register_refdata_reference_checkers() -> None:
    from refdata.services import register_reference_checker

    for model_name in _REFERENCED_REFDATA:
        register_reference_checker(model_name, submissions_referencing, deep=True)
