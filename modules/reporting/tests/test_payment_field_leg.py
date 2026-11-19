"""
A payment sheet filed from the field, validated against the activity's attendance
(W-REP-013, M-REP-008, sync contract §7.13).

REP-03 was web-only and correct by construction: finance picked a committed
attendance session and the sheet was prefilled from its attendees. A worker at the
venue has the opposite problem — they know who they paid, and the attendance for that
activity may not have reached the server yet.

The control, in the programme's own words: *the recipients of the payment sheet must
be in the attendance, if not all of them, and the payment sheet cannot have more
people than the attendance sheet.* These tests pin all three routes a filed sheet can
take, and the properties that keep it honest:

  * a sheet whose payees are on the attendance lands as a `draft`, each row linked;
  * a sheet naming somebody who was never there is **rejected, naming the rows** —
    nothing is written, and the worker reads why in their outcomes;
  * a sheet that arrives before its attendance is **held**, and validated the moment
    the session commits;
  * the officer who files a sheet never gains a read of it, and no audit row ever
    quotes an account number.
"""

import datetime as dt
import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.enums import ActivitySource
from monitoring.services import AttendanceService, ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import (
    PAYEE_AMBIGUOUS_NAME,
    PAYEE_NOT_ON_ATTENDANCE,
    PAYEES_EXCEED_ATTENDEES,
    REASON_PAYEES_NOT_ON_ATTENDANCE,
    SESSION_ALREADY_PAID,
    PaymentSheetSource,
    PaymentSheetStatus,
)
from reporting.models import PaymentSheet
from reporting.services import PaymentService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

DEVICE = "handset-payments"


@pytest.fixture(autouse=True)
def published_schemas():
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


# --------------------------------------------------------------------------- #
# people
# --------------------------------------------------------------------------- #
def _person(email: str, *permissions):
    """One user per email per test.

    These tests name people by role and call for them wherever they are needed —
    `finance()` in the setting and again three lines later — so the helper returns
    the same user rather than trying to create a second one with the same address.
    """
    from django.contrib.auth import get_user_model

    existing = get_user_model().objects.filter(email=email).first()
    return existing or user_with_permissions(*permissions, email=email)


def officer(email="field@test.local"):
    """A field officer: files captures, holds no finance permission. That is the
    point — the ingest handler is a trusted seam, not a grant."""
    return _person(email, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def finance(email="finance@test.local"):
    return _person(email, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def supervisor(email="boss@test.local"):
    return _person(email, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


# --------------------------------------------------------------------------- #
# setting
# --------------------------------------------------------------------------- #
ATTENDEES = [
    {"full_name": "Aisha Bello", "sex": "female", "phone": "08031234567", "designation": "WDC chair", "signature_present": True},
    {"full_name": "Musa Yusuf", "sex": "male", "phone": "08039876543", "designation": "Mobilizer", "signature_present": True},
    {"full_name": "Hauwa Sani", "sex": "female", "phone": "08031112222", "designation": "Volunteer", "signature_present": False},
]


def setting():
    user = finance()
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
    row = ImplementationTrackerService.add_row(
        user, community.id, {"activity": "Household sensitisation drive", "status": "ongoing", "start_date": "2026-09-10", "end_date": "2026-09-10"}
    )["data"]["row"]
    return project, community, row


def attendance(user, project, community, *, row=None, title="Household sensitisation drive", start="2026-09-10", attendees=None):
    return AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": title,
            "activity_start": start,
            "activity_end": start,
            "activity_source": ActivitySource.ACTION_PLAN.value if row else ActivitySource.UNPLANNED.value,
            "activity_row_id": row["row_id"] if row else None,
            "attendees": attendees if attendees is not None else ATTENDEES,
        },
    )["data"]


def payees(*names, amount=4500):
    """Payee rows keyed by the attendee they mean, so a test names people not dicts."""
    by_name = {a["full_name"]: a for a in ATTENDEES}
    out = []
    for name in names:
        attendee = by_name.get(name, {})
        out.append(
            {
                "full_name": name,
                "designation": attendee.get("designation", ""),
                "phone": attendee.get("phone", ""),
                "account_name": name,
                "account_number": "0123456789",
                "bank_name": "Zenith Bank",
                "amount": amount,
                "signature_present": True,
            }
        )
    return out


def file_sheet(user, project, community, *, row=None, rows=None, title="Household sensitisation drive", start="2026-09-10", **extra):
    payload = {
        "community": str(community.id),
        "activity_source_kind": ActivitySource.ACTION_PLAN.value if row else ActivitySource.UNPLANNED.value,
        "activity_title": title,
        "activity_location": "Ward centre",
        "activity_start": start,
        "activity_end": start,
        "payees": rows if rows is not None else payees("Aisha Bello", "Musa Yusuf"),
    }
    if row:
        payload["activity_source_id"] = row["row_id"]
    payload.update(extra.pop("payload", {}))
    data = {
        "device_id": DEVICE,
        "client_uuid": extra.pop("client_uuid", uuid.uuid4()),
        "tool_code": "rep03_payment",
        "form_version": 1,
        "payload": payload,
        "project": str(project.id),
        "community": str(community.id),
        "captured_at": dt.datetime(2026, 9, 12, 10, 0, tzinfo=dt.timezone.utc),
    }
    data.update(extra)
    return WorkflowService.create_submission(user, data)


def _sheet(**filters) -> PaymentSheet:
    return PaymentSheet.objects.get(**filters)


# --------------------------------------------------------------------------- #
# the attendance is here and covers the payees
# --------------------------------------------------------------------------- #
def test_a_matching_sheet_lands_as_a_draft_with_every_row_linked():
    project, community, row = setting()
    worker = officer()
    session = attendance(finance(), project, community, row=row)

    result = file_sheet(worker, project, community, row=row)

    assert result["success"], result
    sheet = _sheet(submission_id=result["data"]["id"])
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert sheet.source == PaymentSheetSource.FIELD
    assert str(sheet.attendance_session_id) == session["id"]
    # Each row points at the attendee it pays — that link is what makes the sheet
    # auditable against the paper it came from.
    linked = {r.full_name: str(r.attendee_id) for r in sheet.rows.all()}
    by_name = {a["full_name"]: a["id"] for a in session["attendees"]}
    assert linked == {"Aisha Bello": by_name["Aisha Bello"], "Musa Yusuf": by_name["Musa Yusuf"]}
    assert sheet.validation["outcome"] == "matched"
    assert sheet.validation["attendee_count"] == 3 and sheet.validation["payee_count"] == 2
    # The submission stays delivered: finance has not looked at it yet.
    assert WorkflowService.submission_state(result["data"]["id"]) == "synced"


def test_paying_fewer_people_than_attended_is_fine():
    """"If not all of them" — a sheet is a subset, never required to be the whole
    attendance."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    result = file_sheet(officer(), project, community, row=row, rows=payees("Hauwa Sani"))

    assert result["success"], result
    assert _sheet(submission_id=result["data"]["id"]).rows.count() == 1


def test_a_payee_is_matched_by_name_and_phone_before_name_alone():
    """Two attendees share a name; the phone is what tells them apart, so it decides
    first and the right person is paid."""
    project, community, row = setting()
    twins = [
        {"full_name": "Musa Yusuf", "sex": "male", "phone": "08039876543", "designation": "Mobilizer"},
        {"full_name": "Musa Yusuf", "sex": "male", "phone": "08037778888", "designation": "Driver"},
    ]
    session = attendance(finance(), project, community, row=row, attendees=twins)
    wanted = next(a for a in session["attendees"] if a["phone"] == "08037778888")

    result = file_sheet(
        officer(),
        project,
        community,
        row=row,
        rows=[{"full_name": "Musa Yusuf", "phone": "08037778888", "amount": 4500, "account_number": "0123456789", "account_name": "M Yusuf", "bank_name": "Zenith"}],
    )

    assert result["success"], result
    assert str(_sheet(submission_id=result["data"]["id"]).rows.first().attendee_id) == wanted["id"]


def test_a_payee_without_a_phone_matches_a_unique_name():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    result = file_sheet(
        officer(),
        project,
        community,
        row=row,
        rows=[{"full_name": "hauwa   SANI", "amount": 3000, "account_number": "0123456789", "account_name": "H Sani", "bank_name": "UBA"}],
    )

    assert result["success"], result
    assert _sheet(submission_id=result["data"]["id"]).rows.first().attendee_id is not None


# --------------------------------------------------------------------------- #
# the attendance is here and does NOT cover the payees
# --------------------------------------------------------------------------- #
def test_a_payee_who_was_never_there_is_rejected_naming_the_row():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    result = file_sheet(officer(), project, community, row=row, rows=payees("Aisha Bello") + [{"full_name": "Ghost Payee", "amount": 5000}])

    assert not result["success"]
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "Ghost Payee" in result["message"]
    codes = {e["code"] for e in result["data"]["errors"]}
    assert PAYEE_NOT_ON_ATTENDANCE in codes
    assert result["data"]["errors"][0]["path"].startswith("payees/")
    # Nothing was written: no sheet, and no record for a supervisor to approve.
    assert PaymentSheet.objects.count() == 0


def test_more_payees_than_attendees_is_refused_before_any_name_is_examined():
    project, community, row = setting()
    attendance(finance(), project, community, row=row, attendees=ATTENDEES[:1])

    result = file_sheet(officer(), project, community, row=row, rows=payees("Aisha Bello", "Musa Yusuf"))

    assert not result["success"]
    assert PAYEES_EXCEED_ATTENDEES in {e["code"] for e in result["data"]["errors"]}
    assert PaymentSheet.objects.count() == 0


def test_an_ambiguous_name_is_refused_rather_than_guessed():
    """Paying the wrong Musa is not a mistake a retry fixes, so a name matching two
    unclaimed attendees is a question for a person."""
    project, community, row = setting()
    twins = [
        {"full_name": "Musa Yusuf", "sex": "male", "phone": "08039876543"},
        {"full_name": "Musa Yusuf", "sex": "male", "phone": "08037778888"},
    ]
    attendance(finance(), project, community, row=row, attendees=twins)

    result = file_sheet(officer(), project, community, row=row, rows=[{"full_name": "Musa Yusuf", "amount": 4500}])

    assert not result["success"]
    assert PAYEE_AMBIGUOUS_NAME in {e["code"] for e in result["data"]["errors"]}


def test_one_attendee_cannot_back_two_payee_rows():
    """Without claiming, the same person could be paid twice while the count rule
    still passed."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    result = file_sheet(officer(), project, community, row=row, rows=payees("Aisha Bello") + payees("Aisha Bello"))

    assert not result["success"]
    assert "Aisha Bello" in result["message"]
    assert PaymentSheet.objects.count() == 0


def test_a_bad_nuban_or_phone_is_refused_at_push():
    """`PaymentRow` declares both validators and `objects.create` runs neither, so
    the rule lives where the worker can still fix it."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    bad_account = file_sheet(officer(), project, community, row=row, rows=[{**payees("Aisha Bello")[0], "account_number": "12345"}])
    assert not bad_account["success"]
    assert bad_account["data"]["errors"][0]["path"] == "payees/0/account_number"

    bad_phone = file_sheet(officer(), project, community, row=row, rows=[{**payees("Aisha Bello")[0], "phone": "0803"}])
    assert not bad_phone["success"]
    assert bad_phone["data"]["errors"][0]["path"] == "payees/0/phone"


def test_a_sheet_with_no_payees_is_refused():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)

    result = file_sheet(officer(), project, community, row=row, rows=[])

    assert not result["success"]


def test_an_activity_whose_attendance_is_already_paid_is_refused():
    """One sheet per session is the financial control. A second sheet for the same
    sitting is refused rather than held forever or quietly created."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    first = file_sheet(officer(), project, community, row=row)
    assert first["success"], first

    second = file_sheet(officer("second@test.local"), project, community, row=row, rows=payees("Hauwa Sani"))

    assert not second["success"]
    assert SESSION_ALREADY_PAID in {e["code"] for e in second["data"]["errors"]}


def test_an_unknown_plan_row_is_refused_at_ingest():
    project, community, _row = setting()

    result = file_sheet(officer(), project, community, row={"row_id": str(uuid.uuid4())})

    assert not result["success"]
    assert result["error_code"] == "NOT_FOUND"
    assert result["data"]["errors"][0]["path"] == "activity_source_id"


# --------------------------------------------------------------------------- #
# the attendance is not here yet
# --------------------------------------------------------------------------- #
def test_a_sheet_filed_before_its_attendance_is_held():
    """Held rather than refused: the two uploads are racing each other, and making a
    worker re-file over that order punishes them for it."""
    project, community, row = setting()

    result = file_sheet(officer(), project, community, row=row)

    assert result["success"], result
    sheet = _sheet(submission_id=result["data"]["id"])
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE
    assert sheet.attendance_session_id is None
    assert sheet.validation["outcome"] == "awaiting"
    # The rows are kept as filed, unlinked.
    assert [r.full_name for r in sheet.rows.all()] == ["Aisha Bello", "Musa Yusuf"]
    assert all(r.attendee_id is None for r in sheet.rows.all())
    assert WorkflowService.submission_state(result["data"]["id"]) == "synced"


def test_a_held_sheet_becomes_a_draft_when_its_session_commits():
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE

    session = attendance(finance(), project, community, row=row)

    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert str(sheet.attendance_session_id) == session["id"]
    assert all(r.attendee_id is not None for r in sheet.rows.all())
    assert WorkflowService.submission_state(filed["data"]["id"]) == "synced"


def test_a_held_sheet_is_rejected_when_its_session_does_not_cover_it():
    """The verdict a rule reaches with nobody in the room — so the sheet keeps the
    reasons for finance, and the worker is told what happened."""
    project, community, row = setting()
    worker = officer()
    filed = file_sheet(worker, project, community, row=row, rows=payees("Aisha Bello") + [{"full_name": "Ghost Payee", "amount": 5000}])
    sheet = _sheet(submission_id=filed["data"]["id"])

    attendance(finance(), project, community, row=row)

    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.REJECTED
    assert [u["full_name"] for u in sheet.validation["unmatched"]] == ["Ghost Payee"]
    assert sheet.validation["unmatched"][0]["code"] == PAYEE_NOT_ON_ATTENDANCE
    # The worker reads the verdict through the ordinary outcomes stream.
    assert WorkflowService.submission_state(filed["data"]["id"]) == "rejected"
    outcomes = WorkflowService.list_device_outcomes(worker, DEVICE)
    assert outcomes["success"], outcomes
    mine = next(o for o in outcomes["data"] if o["state"] == "rejected")
    assert mine["reason_code"] == REASON_PAYEES_NOT_ON_ATTENDANCE
    assert "not on the attendance sheet" in mine["reason"]


def test_the_rejection_reason_reads_as_a_sentence_either_way():
    """The worker's whole explanation is this one line, so it agrees with itself:
    one name takes "is", several take "are"."""
    project, community, row = setting()
    worker = officer()
    one = file_sheet(worker, project, community, row=row, rows=payees("Aisha Bello") + [{"full_name": "Ghost One", "amount": 1}])
    attendance(finance(), project, community, row=row)
    _sheet(submission_id=one["data"]["id"]).refresh_from_db()

    outcomes = WorkflowService.list_device_outcomes(worker, DEVICE)["data"]
    reason = next(o for o in outcomes if o["state"] == "rejected")["reason"]
    assert reason == "Ghost One is not on the attendance sheet for this activity."


def test_the_rejection_reason_names_three_and_counts_the_rest():
    project, community, row = setting()
    worker = officer()
    ghosts = [{"full_name": f"Ghost {n}", "amount": 1} for n in range(1, 5)]
    filed = file_sheet(worker, project, community, row=row, rows=ghosts)
    attendance(finance(), project, community, row=row)

    sheet = _sheet(submission_id=filed["data"]["id"])
    assert sheet.status == PaymentSheetStatus.REJECTED
    outcomes = WorkflowService.list_device_outcomes(worker, DEVICE)["data"]
    reason = next(o for o in outcomes if o["state"] == "rejected")["reason"]
    assert reason == "Ghost 1, Ghost 2, Ghost 3 and 1 more are not on the attendance sheet for this activity."


def test_a_held_unplanned_sheet_matches_on_community_title_and_window():
    project, community, _row = setting()
    filed = file_sheet(officer(), project, community, title="  Market   OUTREACH ", rows=payees("Aisha Bello"))
    sheet = _sheet(submission_id=filed["data"]["id"])
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE

    attendance(finance(), project, community, title="Market outreach")

    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.DRAFT


def test_a_session_for_another_activity_leaves_a_held_sheet_held():
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    attendance(finance(), project, community, title="Market outreach")

    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE


def test_two_held_sheets_coexist_with_no_session_between_them():
    """`attendance_session_id` is unique, and Postgres treats NULLs as distinct — so
    holding is possible at all only because the column became nullable."""
    project, community, row = setting()
    other = ImplementationTrackerService.add_row(finance(), community.id, {"activity": "Market outreach", "status": "planned"})["data"]["row"]

    first = file_sheet(officer(), project, community, row=row)
    second = file_sheet(officer("second@test.local"), project, community, row=other, title="Market outreach", rows=payees("Hauwa Sani"))

    assert first["success"] and second["success"], (first, second)
    assert PaymentSheet.objects.filter(status=PaymentSheetStatus.AWAITING_ATTENDANCE).count() == 2


def test_a_broken_subscriber_never_stops_a_session_committing(monkeypatch):
    project, community, row = setting()
    file_sheet(officer(), project, community, row=row)

    def explode(*args, **kwargs):
        raise RuntimeError("validation is down")

    monkeypatch.setattr(PaymentService, "_validate_against_session", staticmethod(explode))

    session = attendance(finance(), project, community, row=row)

    assert session["id"]
    assert AttendanceService.get_session(finance(), session["id"])["success"]


# --------------------------------------------------------------------------- #
# finance's side
# --------------------------------------------------------------------------- #
def test_finalize_refuses_a_held_or_rejected_sheet():
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])
    boss = finance()

    held = PaymentService.finalize(boss, sheet.id)
    assert held["error_code"] == "INVALID_TRANSITION"
    assert "waiting for the attendance" in held["message"]

    sheet.status = PaymentSheetStatus.REJECTED
    sheet.save(update_fields=["status"])
    rejected = PaymentService.finalize(boss, sheet.id)
    assert rejected["error_code"] == "INVALID_TRANSITION"


def test_editing_a_rejected_sheet_is_refused():
    """Editing it into a payable one would launder the refusal — the payees still
    were not there."""
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row, rows=payees("Aisha Bello") + [{"full_name": "Ghost Payee", "amount": 5000}])
    attendance(finance(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])
    assert sheet.status == PaymentSheetStatus.REJECTED

    result = PaymentService.update_sheet(finance(), sheet.id, {"notes": "paid anyway"})

    assert result["error_code"] == "INVALID_TRANSITION"


def test_finances_first_edit_claims_the_workers_record():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    assert PaymentService.update_sheet(finance(), sheet.id, {"notes": "checked"})["success"]

    assert WorkflowService.submission_state(filed["data"]["id"]) == "under_review"


def test_finalizing_a_field_sheet_approves_the_workers_record():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])
    boss = finance()

    assert PaymentService.finalize(boss, sheet.id)["success"]

    assert WorkflowService.submission_state(filed["data"]["id"]) == "approved"


def test_revalidate_is_finance_only_and_reruns_the_match():
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    assert PaymentService.revalidate(officer(), sheet.id)["error_code"] == "FORBIDDEN"

    boss = finance()
    # Still nothing to check against.
    assert PaymentService.revalidate(boss, sheet.id)["error_code"] == "NOT_FOUND"

    # A session appears while the automatic path is out of action, as it would be for
    # a sheet held before this phase shipped.
    from reporting import payment_ingest

    original = payment_ingest.on_session_committed
    payment_ingest.events.unsubscribe("attendance.session_committed", original)
    try:
        attendance(boss, project, community, row=row)
    finally:
        payment_ingest.events.subscribe("attendance.session_committed", original)
    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE

    assert PaymentService.revalidate(boss, sheet.id)["success"]
    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.DRAFT


def test_revalidate_recovers_a_rejected_sheet_but_leaves_the_record_rejected():
    """`rejected` is terminal for a submission: reopening it would promise the worker
    a second verdict that is not coming. The asymmetry is recorded on the sheet."""
    project, community, row = setting()
    filed = file_sheet(officer(), project, community, row=row, rows=payees("Aisha Bello") + [{"full_name": "Ghost Payee", "amount": 5000}])
    attendance(finance(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])
    assert sheet.status == PaymentSheetStatus.REJECTED

    # Finance removes the row that was never on the sheet, then re-checks.
    sheet.rows.filter(full_name="Ghost Payee").delete()
    boss = finance()
    assert PaymentService.revalidate(boss, sheet.id)["success"]

    sheet.refresh_from_db()
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert sheet.validation["recovered_from_rejection"] is True
    assert WorkflowService.submission_state(filed["data"]["id"]) == "rejected"


def test_revalidate_refuses_a_sheet_with_nothing_to_recheck():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    assert PaymentService.revalidate(finance(), sheet.id)["error_code"] == "INVALID_TRANSITION"


# --------------------------------------------------------------------------- #
# what the field leg does NOT grant
# --------------------------------------------------------------------------- #
def test_the_officer_who_filed_the_sheet_cannot_read_it():
    """The ingest handler is a trusted seam, not a permission grant (W-SYS-002)."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    worker = officer()
    filed = file_sheet(worker, project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    assert PaymentService.get_sheet(worker, sheet.id)["error_code"] == "FORBIDDEN"
    assert PaymentService.list_sheets(worker)["error_code"] == "FORBIDDEN"


def test_a_field_sheet_never_reaches_the_generic_review_queue():
    """Bank details must not pass in front of reviewers who are not finance, and a
    record must not be approvable from two screens."""
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    filed = file_sheet(officer(), project, community, row=row)
    boss = supervisor()

    queue = WorkflowService.list_queue(boss)
    assert filed["data"]["id"] not in {row["id"] for row in queue["data"]["items"]}

    refused = WorkflowService.review(boss, filed["data"]["id"], "approve")
    assert refused["error_code"] == "INVALID_TRANSITION"


def test_the_audit_trail_records_the_sheet_and_never_an_account_number():
    """An audit log that quotes an account number has copied the PII it exists to
    protect."""
    import json

    from audit.services import AuditService

    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    filed = file_sheet(officer(), project, community, row=row)
    sheet = _sheet(submission_id=filed["data"]["id"])

    # Through `AuditService.search`, the module's own read seam — `audit.models` is
    # private, and a test is not exempt from the boundary it is meant to protect.
    found = AuditService.search(filters={"entity_type": "reporting.PaymentSheet", "entity_id": str(sheet.id)})
    events = found["data"]["results"]
    assert events, "the created sheet was not audited"
    blob = json.dumps([e.get("metadata") for e in events])
    assert "0123456789" not in blob
    assert "08031234567" not in blob
    assert "field" in blob


def test_a_replayed_batch_never_files_a_second_disbursement_record():
    project, community, row = setting()
    attendance(finance(), project, community, row=row)
    worker = officer()
    client_uuid = uuid.uuid4()

    first = file_sheet(worker, project, community, row=row, client_uuid=client_uuid)
    second = file_sheet(worker, project, community, row=row, client_uuid=client_uuid)

    assert first["success"] and second["success"]
    assert PaymentSheet.objects.count() == 1


def test_an_unplanned_sheet_matches_a_session_that_is_already_there():
    """The unplanned path with the attendance already committed — which is the
    ordinary case when the venue's attendance was captured first.

    Separate from the held-then-matched test because it exercises a different line:
    `sessions_for_activity` is called with the payload's **date strings**, and its
    window comparison works on dates. A held sheet never reaches that comparison
    (there are no sessions to compare against yet), so nothing else covers it.
    """
    project, community, _row = setting()
    attendance(finance(), project, community, title="Market outreach")

    result = file_sheet(officer(), project, community, title="Market outreach", rows=payees("Aisha Bello"))

    assert result["success"], result
    sheet = _sheet(submission_id=result["data"]["id"])
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert sheet.attendance_session_id is not None
