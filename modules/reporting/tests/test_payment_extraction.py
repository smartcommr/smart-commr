"""
A photographed payment sheet, transcribed and committed (W-REP-014, M-REP-009).

REP-03 had two routes to a payment sheet: finance builds one from a committed session,
or a field officer files one typed on a handset. This is the third, and it is the one
the paper actually takes — the sheet people signed, photographed at the venue, entered
by finance beside the image.

**Everything here is harder than its attendance equivalent for one reason: the cells
are bank details.** A misread name on an attendance sheet is a wrong name. A misread
digit here sends money to a stranger and nobody finds out until it is gone. So the
claims worth testing are the refusals:

  * the arithmetic catches what no format rule can — `4,500` read as `45,000` is a
    valid amount in a valid row, and only the sheet's own naira total disagrees;
  * the commit is locked per **row**, not per flag, because the failure mode is a
    *confident* misread that raises no flag at all;
  * a missing amount is refused outright rather than flagged;
  * the paper route does **not** bypass the attendance control (W-REP-013);
  * an officer who hands in a photograph gains no read of it, and no audit row ever
    quotes an account number.
"""

import json
import pathlib
import uuid

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubVisionClient, sheet_image_bytes
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ActivitySource
from monitoring.services import AttendanceService, ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import PaymentExtractFlagCode, PaymentExtractState, PaymentSheetSource, PaymentSheetStatus
from reporting.models import PaymentExtract, PaymentSheet
from reporting.services import PaymentExtractService

pytestmark = pytest.mark.django_db

GOLDEN = json.loads((pathlib.Path(__file__).parent / "golden" / "payment_extraction" / "simulated_extraction.json").read_text())

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")


@pytest.fixture(autouse=True)
def extraction_runs_inline(monkeypatch):
    """CI must never need a GPU. The gateway task runs in-process and the vision
    client is a stub returning the pinned response above."""
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))


@pytest.fixture
def vlm(monkeypatch):
    client = StubVisionClient(GOLDEN)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    return client


# --------------------------------------------------------------------------- #
# people and setting
# --------------------------------------------------------------------------- #
def _person(email, *permissions):
    from django.contrib.auth import get_user_model

    existing = get_user_model().objects.filter(email=email).first()
    return existing or user_with_permissions(*permissions, email=email)


def finance():
    return _person("finance@test.local", Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def officer():
    """Holds no finance permission. That is the point of the park endpoint."""
    return _person("field@test.local", Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def author():
    """`manage_reports` — may see that a sheet exists, masked, and nothing more."""
    return _person("author@test.local", Permission.MANAGE_REPORTS)


ATTENDEES = [
    {"full_name": "Aisha Bello", "sex": "female", "phone": "08031234567", "signature_present": True},
    {"full_name": "Musa Yusuf", "sex": "male", "phone": "08039876543", "signature_present": True},
    {"full_name": "Hauwa Sani", "sex": "female", "phone": "08031112222", "signature_present": True},
    {"full_name": "Fatima Garba", "sex": "female", "phone": "08037778888", "signature_present": True},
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


def attendance(project, community, row, attendees=None):
    return AttendanceService.create(
        finance(),
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Household sensitisation drive",
            "activity_start": "2026-09-10",
            "activity_end": "2026-09-10",
            "activity_source": ActivitySource.ACTION_PLAN.value,
            "activity_row_id": row["row_id"],
            "attendees": attendees if attendees is not None else ATTENDEES,
        },
    )["data"]


def park(user, project, community, row, **overrides):
    """`overrides` patches the request body, so a test can null out or redirect any
    field. Named `**overrides` rather than keyword parameters because `community` is
    both a fixture object here and a body key."""
    data = {
        "source_image": str(MediaObjectFactory(created_by=user).id),
        "community": str(community.id) if community is not None else None,
        "project": str(project.id),
        "activity_title": "Household sensitisation drive",
        "activity_location": "Ward centre",
        "activity_start": "2026-09-10",
        "activity_end": "2026-09-10",
        "activity_source": ActivitySource.ACTION_PLAN.value,
        "activity_row_id": row["row_id"],
    }
    data.update(overrides)
    return PaymentExtractService.park(user, data)


def _visit_everything(user, extract_id, *, drop=()):
    """Post the sheet back with every row and every *currently raised* flag visited.

    Separate from `_review_all` because a structural change re-runs the validators: a
    deleted row makes the stated count disagree with the rows and raises a brand-new
    flag, which nobody has looked at. Visiting has to happen after that, against the
    flags the sheet actually has now — which is the lock working, not fighting it.
    """
    detail = PaymentExtractService.get(user, extract_id)["data"]
    kept = [r for r in detail["rows"] if r["index"] not in drop]
    PaymentExtractService.save_review(
        user,
        extract_id,
        {"rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in kept]},
    )
    fresh = PaymentExtractService.get(user, extract_id)["data"]
    return PaymentExtractService.save_review(
        user,
        extract_id,
        {
            "rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in fresh["rows"]],
            "visited_rows": [r["row_id"] for r in fresh["rows"]],
            "visited_flags": [f["id"] for f in fresh["flags"]],
        },
    )["data"]


def _review_all(user, extract_id, *, fix=None):
    """Type through the sheet as a reviewer does: post every row, visit every row and
    every flag, applying `fix` (row index → {column: value}) on the way."""
    detail = PaymentExtractService.get(user, extract_id)["data"]
    rows = []
    for row in detail["rows"]:
        values = {key: cell["value"] for key, cell in row["cells"].items()}
        values.update((fix or {}).get(row["index"], {}))
        rows.append({"row_id": row["row_id"], "values": values})
    first = PaymentExtractService.save_review(user, extract_id, {"rows": rows})["data"]
    return PaymentExtractService.save_review(
        user,
        extract_id,
        {
            "rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in first["rows"]],
            "visited_rows": [r["row_id"] for r in first["rows"]],
            "visited_flags": [f["id"] for f in first["flags"]],
        },
    )["data"]


# --------------------------------------------------------------------------- #
# the device hands in the paper
# --------------------------------------------------------------------------- #
def test_a_field_officer_can_hand_in_a_sheet_without_the_finance_permission():
    """The person holding the paper is the officer who paid people. Requiring the
    finance permission here would mean only somebody who was not there could file it."""
    project, community, row = setting()

    parked = park(officer(), project, community, row)

    assert parked["success"], parked
    assert parked["data"]["state"] == PaymentExtractState.UPLOADED
    assert parked["data"]["activity_source"] == ActivitySource.ACTION_PLAN
    assert parked["data"]["activity_row_id"] == row["row_id"]


def test_parking_needs_no_ai_tier():
    """An instance with Tier B off must still accept the paper somebody collected;
    what is optional is the digitization, not the evidence."""
    project, community, row = setting()

    assert park(officer(), project, community, row)["success"]


def test_a_community_outside_the_officers_area_is_refused():
    project, community, row = setting()
    elsewhere = make_community(project=ProjectFactory(name="Other"), ward=WardFactory(), settlement_name="Far")

    refused = park(officer(), project, elsewhere, row)

    assert refused["error_code"] in ("FORBIDDEN", "NOT_FOUND")


def test_a_plan_row_from_another_community_is_refused():
    project, community, row = setting()
    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Gwarzo")

    refused = park(finance(), project, elsewhere, row)

    assert refused["error_code"] == "NOT_FOUND"
    assert refused["data"]["path"] == "activity_source_id"


def test_a_sheet_needs_a_community():
    project, community, row = setting()

    refused = park(officer(), project, None, row)

    assert refused["error_code"] == "VALIDATION_ERROR"


def test_the_officer_who_handed_it_in_cannot_read_it_back():
    """Parking grants no read. The officer files evidence; finance holds the details."""
    project, community, row = setting()
    worker = officer()
    parked = park(worker, project, community, row)["data"]

    assert PaymentExtractService.get(worker, parked["id"])["error_code"] == "FORBIDDEN"
    assert PaymentExtractService.list_extracts(worker)["error_code"] == "FORBIDDEN"


# --------------------------------------------------------------------------- #
# the validators — what the arithmetic catches
# --------------------------------------------------------------------------- #
@TIER_B
def test_the_naira_total_catches_a_digit_no_format_rule_can(vlm):
    """The row that motivates reading both totals.

    Row 3's amount was read as 45,000 where the page says 4,500. It is a valid whole
    number in a row with a valid NUBAN, a valid phone and a name on the attendance —
    nothing about it is malformed. The only thing that disagrees is the sheet's own
    total, and without that cross-check this sheet would pay somebody ten times over.
    """
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]

    PaymentExtractService.digitize(finance(), parked["id"])
    detail = PaymentExtractService.get(finance(), parked["id"])["data"]

    codes = {flag["code"] for flag in detail["flags"]}
    assert PaymentExtractFlagCode.TOTAL_AMOUNT_MISMATCH in codes
    mismatch = next(f for f in detail["flags"] if f["code"] == PaymentExtractFlagCode.TOTAL_AMOUNT_MISMATCH)
    assert "₦63,000" in mismatch["message"] and "₦22,500" in mismatch["message"]
    assert mismatch["severity"] == "error"


@TIER_B
def test_the_deterministic_validators_flag_every_planted_error(vlm):
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]

    PaymentExtractService.digitize(finance(), parked["id"])
    detail = PaymentExtractService.get(finance(), parked["id"])["data"]
    codes = {flag["code"] for flag in detail["flags"]}

    assert PaymentExtractFlagCode.INVALID_NUBAN in codes, "a 9-digit account number"
    assert PaymentExtractFlagCode.NOT_ON_ATTENDANCE in codes, "a payee nobody attended as"
    assert PaymentExtractFlagCode.DUPLICATE_IN_SHEET in codes, "the same person and account twice"
    assert PaymentExtractFlagCode.MISSING_REQUIRED in codes, "an illegible amount"
    # The count matches, so this one must NOT fire — a flag that always fires is a
    # flag reviewers learn to dismiss.
    assert PaymentExtractFlagCode.ROW_COUNT_MISMATCH not in codes


@TIER_B
def test_the_subset_flags_are_absent_when_the_server_has_no_attendance_yet(vlm):
    """None and "nobody" are different. A sheet photographed before its attendance
    synced must not read as though nobody at the activity attended it."""
    project, community, row = setting()
    parked = park(finance(), project, community, row)["data"]

    PaymentExtractService.digitize(finance(), parked["id"])
    detail = PaymentExtractService.get(finance(), parked["id"])["data"]

    assert PaymentExtractFlagCode.NOT_ON_ATTENDANCE not in {f["code"] for f in detail["flags"]}


# --------------------------------------------------------------------------- #
# the commit gate
# --------------------------------------------------------------------------- #
@TIER_B
def test_an_illegible_amount_is_refused_outright_not_merely_flagged(vlm):
    """A deterministic data rule, not a judgement about the reading: no amount of
    reviewing turns a blank into a payment."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])
    _review_all(finance(), parked["id"])

    refused = PaymentExtractService.commit(finance(), parked["id"])

    assert refused["error_code"] == "VALIDATION_ERROR"
    assert refused["data"]["blocking_flags"]


@TIER_B
def test_the_commit_is_locked_until_every_row_has_been_looked_at(vlm):
    """Per row, not per flag. The failure this feature has is a *confident* misread —
    it raises no flag at all, so a flag-only lock would wave it through."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])

    # Fix the blocking amount but visit nothing.
    detail = PaymentExtractService.get(finance(), parked["id"])["data"]
    rows = [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in detail["rows"]]
    rows[5]["values"]["amount"] = 4500
    PaymentExtractService.save_review(finance(), parked["id"], {"rows": rows})

    refused = PaymentExtractService.commit(finance(), parked["id"])

    assert refused["error_code"] == "REVIEW_INCOMPLETE"
    assert refused["data"]["unvisited_rows"]


@TIER_B
def test_editing_a_cell_counts_as_visiting_it(vlm):
    """Asking a reviewer to retype an account number *and* tick it would teach them to
    tick without looking, which is the one habit this screen cannot survive."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])

    detail = PaymentExtractService.get(finance(), parked["id"])["data"]
    target = detail["rows"][1]
    saved = PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"row_id": target["row_id"], "values": {"account_number": "0123456780"}}]},
    )["data"]

    assert saved["rows"][0]["visited_at"] is not None


@TIER_B
def test_a_fully_reviewed_sheet_commits_and_the_diff_survives(vlm):
    project, community, row = setting()
    session = attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])

    # The reviewer fixes every planted error against the photograph.
    _review_all(
        finance(),
        parked["id"],
        fix={
            1: {"account_number": "0123456780"},
            2: {"amount": 4500},
            3: {"full_name": "Fatima Garba"},
            5: {"amount": 4500},
        },
    )
    # …and removes the duplicate row, which is the reviewer's call, not a rule's. The
    # stated count is corrected with it, or the sheet would disagree with its own page.
    _visit_everything(finance(), parked["id"], drop={4})
    PaymentExtractService.save_review(finance(), parked["id"], {"stated_total": 5, "stated_amount": 22500})
    _visit_everything(finance(), parked["id"])
    ready = PaymentExtractService.get(finance(), parked["id"])["data"]
    assert ready["can_commit"], [f["message"] for f in ready["flags"] if not f["visited_at"]]

    committed = PaymentExtractService.commit(finance(), parked["id"])

    assert committed["success"], committed
    extract = PaymentExtract.objects.get(id=parked["id"])
    assert extract.state == PaymentExtractState.COMMITTED
    sheet = PaymentSheet.objects.get(id=committed["data"]["sheet"]["id"])
    assert sheet.source == PaymentSheetSource.PAPER
    assert sheet.rows.count() == 5
    # The accuracy record this feature needs to justify itself: which cells a human
    # had to change, and never their values.
    assert extract.commit_diff["cells_edited"] >= 4
    assert all(set(change) == {"row", "column"} for change in extract.commit_diff["changes"])
    assert str(session["id"])


@TIER_B
def test_the_committed_sheet_is_matched_against_the_activitys_attendance(vlm):
    """The paper route must not be a way around the control the field leg established
    (W-REP-013). Same matcher, same outcomes."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])
    # Every planted error fixed, and the duplicate row kept on purpose: six payees
    # against four attendees is the case this test is about.
    _review_all(finance(), parked["id"], fix={1: {"account_number": "0123456780"}, 2: {"amount": 4500}, 3: {"full_name": "Fatima Garba"}, 5: {"amount": 4500}})
    _visit_everything(finance(), parked["id"])

    committed = PaymentExtractService.commit(finance(), parked["id"])
    assert committed["success"], committed

    sheet = PaymentSheet.objects.get(id=committed["data"]["sheet"]["id"])
    # The ceiling rule refuses the match, and the sheet is kept as `rejected` with the
    # reasons on it rather than paying anybody — the paper route reaches exactly the
    # same verdict a filed sheet would (W-REP-013).
    assert sheet.status == PaymentSheetStatus.REJECTED
    assert sheet.validation["outcome"] == "rejected"
    assert sheet.validation["payee_count"] == 6 and sheet.validation["attendee_count"] == 4


@TIER_B
def test_a_sheet_whose_attendance_has_not_arrived_is_held_not_committed_unchecked(vlm):
    """The same hold a filed sheet gets. Refusing would throw away a transcription
    somebody did by hand; committing unchecked would pay people nobody verified."""
    project, community, row = setting()
    parked = park(finance(), project, community, row)["data"]
    PaymentExtractService.digitize(finance(), parked["id"])
    _review_all(finance(), parked["id"], fix={1: {"account_number": "0123456780"}, 2: {"amount": 4500}, 5: {"amount": 4500}})
    _visit_everything(finance(), parked["id"])

    committed = PaymentExtractService.commit(finance(), parked["id"])

    assert committed["success"], committed
    sheet = PaymentSheet.objects.get(id=committed["data"]["sheet"]["id"])
    assert sheet.status == PaymentSheetStatus.AWAITING_ATTENDANCE
    assert sheet.attendance_session_id is None


# --------------------------------------------------------------------------- #
# hand-typing, and the tier being off
# --------------------------------------------------------------------------- #
def test_with_the_tier_off_digitize_is_unavailable_and_typing_still_works():
    """Turning the tier off removes the offer, never work a human has already done."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(officer(), project, community, row)["data"]

    assert PaymentExtractService.digitize(finance(), parked["id"])["error_code"] == "SERVICE_UNAVAILABLE"

    typed = PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789", "bank_name": "Zenith"}}], "stated_total": 1, "stated_amount": 4500},
    )

    assert typed["success"], typed
    assert typed["data"]["state"] == PaymentExtractState.READY_FOR_REVIEW
    assert typed["data"]["rows"][0]["cells"]["full_name"]["value"] == "Aisha Bello"


def test_a_hand_typed_sheet_reaches_a_real_payment_sheet():
    """With Tier B off the route still ends in a `PaymentSheet` — the model replaces
    the typing, never the record."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(officer(), project, community, row)["data"]
    PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789", "phone": "08031234567"}}]},
    )

    committed = PaymentExtractService.commit(finance(), parked["id"])

    assert committed["success"], committed
    sheet = PaymentSheet.objects.get(id=committed["data"]["sheet"]["id"])
    assert sheet.source == PaymentSheetSource.PAPER
    # One payee, on the attendance: matched, so finance can finalize it.
    assert sheet.status == PaymentSheetStatus.DRAFT
    assert sheet.rows.get().attendee_id is not None


def test_deleting_a_row_raises_the_count_flag_and_the_commit_waits_for_it():
    """The lock re-arms on a structural change, which is what stops a reviewer
    tidying the grid and committing without re-reading the page."""
    project, community, row = setting()
    attendance(project, community, row)
    parked = park(officer(), project, community, row)["data"]
    PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {
            "rows": [
                {"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789"}},
                {"values": {"full_name": "Musa Yusuf", "amount": 4500, "account_number": "9876543210"}},
            ],
            "stated_total": 2,
        },
    )
    ready = PaymentExtractService.get(finance(), parked["id"])["data"]
    assert ready["can_commit"], [f["message"] for f in ready["flags"]]

    # Drop one row and the sheet's own stated count no longer matches.
    kept = ready["rows"][:1]
    after = PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in kept]},
    )["data"]

    assert PaymentExtractFlagCode.ROW_COUNT_MISMATCH in {f["code"] for f in after["flags"]}
    assert after["can_commit"] is False
    assert PaymentExtractService.commit(finance(), parked["id"])["error_code"] == "REVIEW_INCOMPLETE"


# --------------------------------------------------------------------------- #
# access, masking, audit
# --------------------------------------------------------------------------- #
def test_a_report_author_sees_the_sheet_exists_with_the_account_numbers_masked():
    """The two-tier read the payments tool already has, applied to a transcription: a
    transcription is not a lesser record — it holds the same account numbers."""
    project, community, row = setting()
    parked = park(officer(), project, community, row)["data"]
    PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789", "phone": "08031234567"}}]},
    )

    seen = PaymentExtractService.get(author(), parked["id"])
    assert seen["success"], seen
    cells = seen["data"]["rows"][0]["cells"]
    assert seen["data"]["masked"] is True
    assert cells["account_number"]["value"].endswith("6789")
    assert "0123" not in cells["account_number"]["value"]
    # …including what the model read, because that is the account number too.
    assert "0123" not in str(cells["account_number"]["extracted"])


def test_only_finance_may_review_commit_or_reject():
    project, community, row = setting()
    parked = park(officer(), project, community, row)["data"]
    reader = author()

    assert PaymentExtractService.save_review(reader, parked["id"], {"rows": []})["error_code"] == "FORBIDDEN"
    assert PaymentExtractService.commit(reader, parked["id"])["error_code"] == "FORBIDDEN"
    assert PaymentExtractService.reject(reader, parked["id"], "blurry")["error_code"] == "FORBIDDEN"


def test_rejecting_a_photograph_produces_no_sheet_and_keeps_the_reason():
    project, community, row = setting()
    parked = park(officer(), project, community, row)["data"]

    rejected = PaymentExtractService.reject(finance(), parked["id"], "The last three rows are out of focus.")

    assert rejected["success"]
    assert rejected["data"]["state"] == PaymentExtractState.REJECTED
    assert "out of focus" in rejected["data"]["rejection_reason"]
    assert PaymentSheet.objects.count() == 0


def test_no_audit_row_ever_quotes_an_account_number():
    from audit.services import AuditService

    project, community, row = setting()
    parked = park(officer(), project, community, row)["data"]
    PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789", "phone": "08031234567"}}]},
    )
    PaymentExtractService.get(finance(), parked["id"])

    found = AuditService.search(filters={"entity_type": "reporting.PaymentExtract"})
    blob = json.dumps([e.get("metadata") for e in found["data"]["results"]])
    assert "0123456789" not in blob
    assert "08031234567" not in blob


def test_a_patch_that_does_not_mention_the_rows_leaves_them_alone():
    """Found while writing these tests, and it was a real footgun: with `rows`
    defaulting to `[]`, a client correcting only the sheet's stated total wiped the
    grid — on a sheet where the grid is who gets paid. Absent now means "not talking
    about the rows"; an explicit empty list still means what it says."""
    project, community, row = setting()
    parked = park(officer(), project, community, row)["data"]
    PaymentExtractService.save_review(
        finance(),
        parked["id"],
        {"rows": [{"values": {"full_name": "Aisha Bello", "amount": 4500, "account_number": "0123456789"}}]},
    )

    after = PaymentExtractService.save_review(finance(), parked["id"], {"stated_total": 1, "stated_amount": 4500})["data"]

    assert [r["cells"]["full_name"]["value"] for r in after["rows"]] == ["Aisha Bello"]
    assert after["header"]["stated_total"]["value"] == 1

    # …and an explicit empty list is still obeyed.
    emptied = PaymentExtractService.save_review(finance(), parked["id"], {"rows": []})["data"]
    assert emptied["rows"] == []


def test_an_unknown_extract_is_not_found():
    assert PaymentExtractService.get(finance(), uuid.uuid4())["error_code"] == "NOT_FOUND"
