"""
A payment sheet filed from the field (W-REP-013, M-REP-008, sync contract §7.13).

REP-03 was web-only: finance picked a committed attendance session and the sheet was
prefilled from its attendees, so it was correct by construction. A worker at the
venue has the opposite problem — they know who they paid, and the attendance for that
activity may not have reached the server yet.

So a `rep03_payment` record takes one of three routes, and which one depends on
whether the attendance for its activity exists:

  * **the attendance is here and covers the payees** → a `draft` sheet with each row
    linked to the attendee it pays, and finance completes the bank details as always;
  * **the attendance is here and does *not* cover the payees** → the record is
    **rejected**, naming the rows. Nothing is written. A sheet paying somebody who
    was never there is the failure this whole leg exists to prevent, and the worker
    is the only person who can say what really happened;
  * **the attendance is not here yet** → the sheet is **held** as
    `awaiting_attendance`, and `attendance.session_committed` validates it the moment
    the session lands. Held rather than refused because the two uploads are racing
    each other, and making a worker re-file over that order is punishing them for it.

Why an ingest handler and not a materializer: a materializer runs after a supervisor
approves the record in the generic queue, returns nothing, and cannot refuse
anything — so it can express none of the three routes. It would also put bank details
in front of reviewers who are not finance. `register_surface_owner` therefore hides
the tool from the queue and makes the *payments* tool its review surface, the same
shape field reports use for the Studio (§7.12).

W-SYS-002 at this seam: the push path has already authenticated the worker and
enforced their project assignment, and this handler is the trusted seam that follows
— the `ingest_field_report` precedent. It grants no read: the officer who files a
sheet cannot open it afterwards, because every `PaymentService` read still demands
`manage_payments` or `manage_reports`.
"""

import logging
from typing import Any, Optional

from django.db import transaction

from audit.services import AuditService, AuditVerb
from common import events
from workflow.services import register_ingest_handler, register_surface_owner, register_validator

from . import payment_checks
from .enums import PaymentSheetSource, PaymentSheetStatus, REP03_PAYMENT_TOOL, SESSION_ALREADY_PAID
from .models import PaymentRow, PaymentSheet

logger = logging.getLogger(__name__)

SURFACE = "payments"
_PAYMENT_ENTITY = "reporting.PaymentSheet"


def register_payment_handlers() -> None:
    """Called from `ReportingConfig.ready()`."""
    register_ingest_handler(REP03_PAYMENT_TOOL, ingest_payment_sheet)
    register_surface_owner(REP03_PAYMENT_TOOL, SURFACE)
    register_validator(REP03_PAYMENT_TOOL, payment_checks.check_payment)
    events.subscribe("attendance.session_committed", on_session_committed)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _refuse(message: str, error_code: str = "VALIDATION_ERROR", path: str = "", errors: Optional[list] = None) -> dict:
    """The refusal shape `workflow._IngestRejected` turns into the record's own
    `rejected` result — one `errors[]` entry per problem, so the device can point at
    the card rather than showing a wall of text."""
    data: dict = {"path": path}
    if errors:
        data["errors"] = errors
    return {"success": False, "message": message, "error_code": error_code, "data": data}


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _payee_rows(sheet: PaymentSheet, payees: list, actor, matches: Optional[list] = None) -> None:
    """Write the sheet's rows, linking each to its attendee where one was matched.

    `full_name` and `designation` are stored **as the worker typed them**, not
    overwritten from the attendee they matched. REP-03's field spec says those come
    from the session, and for a web sheet they do; a field sheet is a record of what
    somebody filed, and quietly rewriting a name would make the sheet disagree with
    the paper it was copied from. The link (`attendee_id`) is what ties the two
    together, and it is exact.
    """
    by_index = {m["index"]: m for m in (matches or [])}
    PaymentRow.objects.bulk_create(
        [
            PaymentRow(
                sheet=sheet,
                attendee_id=(by_index.get(index) or {}).get("attendee_id"),
                position=index,
                full_name=_text(payee.get("full_name")),
                designation=_text(payee.get("designation")),
                phone=_text(payee.get("phone")),
                account_name=_text(payee.get("account_name")),
                account_number=_text(payee.get("account_number")),
                bank_name=_text(payee.get("bank_name")),
                amount=int(payee.get("amount") or 0),
                signature_present=bool(payee.get("signature_present")),
                created_by=actor if getattr(actor, "pk", None) else None,
            )
            for index, payee in enumerate(payees)
        ]
    )


def _audit_created(sheet: PaymentSheet, submission, rows: int) -> None:
    """The financial-PII audit class (W-REP-006) applies to a field sheet too.

    The metadata names the record, the tool and the outcome and **never a value**: an
    audit log that quotes an account number has copied the PII it exists to protect.
    """
    AuditService.record(
        actor=submission.created_by,
        verb=AuditVerb.CREATE,
        entity_type=_PAYMENT_ENTITY,
        entity_id=sheet.id,
        metadata={
            "source": PaymentSheetSource.FIELD,
            "tool": submission.tool_code,
            "submission": str(submission.id),
            "client_uuid": str(submission.client_uuid),
            "rows": rows,
            "status": sheet.status,
            "attendance_session": str(sheet.attendance_session_id) if sheet.attendance_session_id else None,
            "activity_source": sheet.activity_source,
        },
    )


# --------------------------------------------------------------------------- #
# ingest
# --------------------------------------------------------------------------- #
def ingest_payment_sheet(submission) -> dict:
    """Turn an accepted `rep03_payment` record into a payment sheet, or refuse it.

    Runs inside the record's savepoint, so a refusal rolls back cleanly and comes
    back as the ordinary `rejected` batch result — the batch still commits and every
    other record in it lands.
    """
    from monitoring.services import AttendanceService, resolve_activity_anchor

    from .services import PaymentService

    payload = submission.payload or {}
    payees = payload.get("payees") or []

    if not submission.project_id:
        return _refuse("A payment sheet needs the project it was filed for.", path="project")

    community_id = _text(payload.get("community")) or (str(submission.community_id) if submission.community_id else "")
    if not community_id:
        return _refuse("A payment sheet needs the community the activity happened in.", path="community")
    if not submission.community_id and _text(payload.get("community")):
        # §7.9's deferred community: a handset may name a community the server has
        # not seen. A field *report* can wait for it, but a payment sheet cannot —
        # it has to be matched against attendance, which cannot exist for a community
        # that does not. Refused with the fix rather than held forever.
        from projects.services import CommunityService

        if not CommunityService.in_scope(submission.created_by, community_id):
            return _refuse("Sync the community before filing a payment sheet for it.", path="community")

    anchor, anchor_error = resolve_activity_anchor(
        submission.created_by,
        str(submission.project_id),
        community_id,
        payload.get("activity_source_kind"),
        payload.get("activity_source_id"),
    )
    if anchor_error:
        return anchor_error

    # Idempotent: a replayed batch must not file a second disbursement record.
    existing = PaymentSheet.objects.filter(submission_id=submission.id).first()
    if existing:
        return {"success": True}

    candidates = [
        session
        for session in (
            AttendanceService.sessions_for_activity(
                submission.created_by,
                community_id,
                anchor["activity_source"],
                activity_row_id=anchor["activity_row_id"],
                activity_title=payload.get("activity_title"),
                start=payload.get("activity_start") or None,
                end=payload.get("activity_end") or None,
            ).get("data")
            or []
        )
    ]
    taken = set(
        PaymentSheet.objects.filter(attendance_session_id__in=[s["id"] for s in candidates]).values_list("attendance_session_id", flat=True)
    )
    open_candidates = [s for s in candidates if s["id"] not in {str(t) for t in taken}]

    if candidates and not open_candidates:
        # Every session for this activity already has a sheet. One sheet per session
        # is the financial control (`attendance_session_id` is unique), so this is a
        # refusal rather than a second sheet or a silent hold.
        return _refuse(
            "The attendance for this activity has already been paid on another payment sheet.",
            errors=[{"code": SESSION_ALREADY_PAID, "path": "payees", "message": "A payment sheet already exists for this activity's attendance."}],
        )

    header = {
        "project_id": submission.project_id,
        "community_id": community_id,
        "activity_title": _text(payload.get("activity_title")),
        "activity_location": _text(payload.get("activity_location")),
        "activity_start": payload.get("activity_start") or None,
        "activity_end": payload.get("activity_end") or None,
        "activity_source": anchor["activity_source"],
        "activity_row_id": anchor["activity_row_id"],
        "source": PaymentSheetSource.FIELD,
        "submission_id": submission.id,
        "created_by": submission.created_by if getattr(submission.created_by, "pk", None) else None,
    }

    if not open_candidates:
        # Held: the sheet is here, its attendance is not.
        sheet = PaymentSheet.objects.create(
            **header,
            attendance_session_id=None,
            status=PaymentSheetStatus.AWAITING_ATTENDANCE,
            validation={"outcome": "awaiting", "checked_at": PaymentService._stamp(), "payee_count": len(payees)},
        )
        _payee_rows(sheet, payees, submission.created_by)
        _audit_created(sheet, submission, len(payees))
        return {"success": True}

    # A session exists: match against it. Newest first, and the first clean match
    # wins — a worker filing one sheet is paying one sitting.
    from .payment_matching import match_payees, unmatched_detail

    best: Optional[tuple] = None
    for session in open_candidates:
        result = match_payees(payees, session.get("attendees") or [])
        if not result["errors"]:
            sheet = PaymentSheet.objects.create(
                **header,
                attendance_session_id=session["id"],
                status=PaymentSheetStatus.DRAFT,
                validation={
                    "outcome": "matched",
                    "checked_at": PaymentService._stamp(),
                    "session": session["id"],
                    "payee_count": result["counts"]["payees"],
                    "attendee_count": result["counts"]["attendees"],
                    "matched": result["counts"]["matched"],
                    "unmatched": [],
                },
            )
            _payee_rows(sheet, payees, submission.created_by, matches=result["rows"])
            _audit_created(sheet, submission, len(payees))
            return {"success": True}
        if best is None or len(result["errors"]) < len(best[1]["errors"]):
            best = (session, result)

    # Nothing matched. The candidate that came closest is the one worth explaining:
    # a worker reading "three names are not on the sheet" for a session they never
    # meant learns nothing.
    session, result = best
    detail = unmatched_detail(payees, result)
    names = [row["full_name"] or f"row {row['position']}" for row in detail[:3]]
    named = ", ".join(names) or "Some payees"
    more = f" and {len(detail) - len(names)} more" if len(detail) > len(names) else ""
    return _refuse(
        f"{named}{more} could not be matched to the attendance sheet for this activity.",
        errors=result["errors"],
    )


# --------------------------------------------------------------------------- #
# the late verdict
# --------------------------------------------------------------------------- #
def on_session_committed(payload: dict) -> None:
    """An attendance session landed — validate every sheet that was waiting for it.

    Subscribed rather than called, because `monitoring` may not import `reporting`
    (W-BE-001). The whole body is one savepoint: `publish()` swallows subscriber
    failures by design, so without one a half-applied flip could survive a crash
    that the caller never hears about.
    """
    from .services import PaymentService

    session_id = payload.get("session")
    if not session_id:
        return
    waiting = PaymentService._sheets_awaiting(payload)
    if not waiting:
        return
    actor = _committer(payload)
    for sheet in waiting:
        try:
            with transaction.atomic():
                PaymentService._validate_against_session(sheet, session_id, actor)
        except Exception:  # noqa: BLE001 — one bad sheet must not strand the others
            logger.exception("Validating held payment sheet %s against session %s failed", sheet.id, session_id)


def _committer(payload: dict):
    """The user who committed the session, as the actor for the audit trail.

    Through `get_user_model()` rather than `identity.models`: the user model is
    Django's own seam and the idiom this module already uses (`ReportService`'s
    officer lookups), so no module boundary is crossed. A materialized mobile session
    may name nobody; the flip is still recorded, just without an actor.
    """
    user_id = payload.get("committed_by")
    if not user_id:
        return None
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(pk=user_id).first()
