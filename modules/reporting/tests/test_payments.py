"""REP-03 Payment Sheet — the financial-PII tool (W-REP-006, FR-W-071).

Four things are pinned here because they are the controls, not the features:
masking outside `manage_payments`, NUBAN validation, exclusion-with-a-reason
(never deletion), and an audit event for every view and every export.
"""

import pytest

from audit.services import AuditService, AuditVerb
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import AttendanceService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import PaymentSheetStatus
from reporting.services import ExportService, PaymentService

pytestmark = pytest.mark.django_db

ATTENDEES = [
    {"full_name": "Aisha Bello", "sex": "female", "designation": "Ward focal person", "phone": "08031234567", "signature_present": True},
    {"full_name": "Musa Yusuf", "sex": "male", "designation": "Town announcer", "signature_present": True},
    {"full_name": "Hauwa Sani", "sex": "female", "designation": "Volunteer", "special_need": True},
]


def _finance(email="finance@test.local"):
    return user_with_permissions(Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email=email)


def _programme(email="programme@test.local"):
    """A report author: may see that a sheet exists, never an account number."""
    return user_with_permissions(Permission.MANAGE_REPORTS, email=email)


def _session(user, attendees=None):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    session = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Community dialogue",
            "activity_location": "Unguwar Rimi ward centre",
            "activity_start": "2026-09-10",
            "attendees": ATTENDEES if attendees is None else attendees,
        },
    )
    assert session["success"], session
    return project, community, session["data"]


def _sheet(user, session):
    result = PaymentService.create_from_session(user, {"attendance_session": session["id"]})
    assert result["success"], result
    return result["data"]


def _complete(user, sheet, *, amount=5000):
    """Fill every row's bank fields so the sheet can be finalized."""
    patches = [
        {"id": row["id"], "account_name": row["full_name"], "account_number": f"01234567{index:02d}", "bank_name": "First Bank", "amount": amount}
        for index, row in enumerate(sheet["rows"])
    ]
    result = PaymentService.update_sheet(user, sheet["id"], {"rows": patches})
    assert result["success"], result
    return result["data"]


# --- Prefill from a committed session (FR-W-071 step 1) --------------------- #
def test_prefill_matches_the_sessions_attendees_exactly():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)

    assert [row["full_name"] for row in sheet["rows"]] == [a["full_name"] for a in ATTENDEES]
    assert [row["designation"] for row in sheet["rows"]] == [a.get("designation", "") for a in ATTENDEES]
    assert [row["attendee"] for row in sheet["rows"]] == [a["id"] for a in session["attendees"]]
    assert sheet["row_count"] == len(ATTENDEES)
    assert sheet["status"] == PaymentSheetStatus.DRAFT


def test_the_activity_header_comes_from_the_session():
    user = _finance()
    _project, community, session = _session(user)
    sheet = _sheet(user, session)

    assert sheet["activity_title"] == "Community dialogue"
    assert sheet["activity_location"] == "Unguwar Rimi ward centre"
    assert sheet["activity_start"] == "2026-09-10"
    assert sheet["community"] == str(community.id)


def test_a_sheet_can_only_be_created_from_a_committed_session():
    """An unknown session id is not found, and an empty session has nothing to pay —
    a session row *is* the commitment (web, mobile and paper paths all create one
    only once the capture is confirmed)."""
    import uuid

    user = _finance()
    missing = PaymentService.create_from_session(user, {"attendance_session": str(uuid.uuid4())})
    assert (missing["success"], missing["error_code"]) == (False, "NOT_FOUND")

    _project, _community, empty = _session(user, attendees=[])
    result = PaymentService.create_from_session(user, {"attendance_session": empty["id"]})
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "no attendees" in result["message"]


def test_a_paper_digitized_session_prefills_a_sheet_like_any_other(monkeypatch):
    """The Tier-B paper path (W-MON04-100) ends in an ordinary AttendanceSession, so
    REP-03 must not be able to tell. Asserted here rather than in monitoring's suite
    because monitoring sits *below* reporting and may not import it (W-BE-001)."""
    from django.test import override_settings

    from monitoring.tests.factories import commit_paper_extract, extraction_reviewer, stub_extraction

    user = _finance()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, settlement_name="Unguwar Rimi")
    stub_extraction(monkeypatch)

    with override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b"):
        session = commit_paper_extract(extraction_reviewer(), community=community, project=project)["session"]

    assert session["source"] == "paper_extraction"
    assert session["id"] in [option["id"] for option in PaymentService.session_options(user, project_id=str(project.id))["data"]]

    sheet = _sheet(user, session)
    assert sheet["row_count"] == len(session["attendees"]) == 6
    assert [row["full_name"] for row in sheet["rows"]] == [attendee["full_name"] for attendee in session["attendees"]]
    # The phone the reviewer confirmed against the page seeds the payment row, invalid
    # or not — REP-03's own validation is what decides, not the capture path.
    assert [row["phone"] for row in sheet["rows"]] == [attendee["phone"] for attendee in session["attendees"]]


def test_one_sheet_per_session():
    user = _finance()
    _project, _community, session = _session(user)
    _sheet(user, session)

    again = PaymentService.create_from_session(user, {"attendance_session": session["id"]})
    assert (again["success"], again["error_code"]) == (False, "VALIDATION_ERROR")
    assert "already exists" in again["message"]


# --- NUBAN + amounts -------------------------------------------------------- #
@pytest.mark.parametrize("bad", ["123456789", "01234567890", "12345abcd0", "0123 45678"])
def test_nuban_rejects_anything_but_ten_digits(bad):
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)

    result = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][0]["id"], "account_number": bad}]})
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "10-digit" in result["message"]


def test_a_ten_digit_nuban_is_accepted():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)

    result = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][0]["id"], "account_number": "0123456789", "amount": 7500}]})
    assert result["success"], result
    assert result["data"]["rows"][0]["account_number"] == "0123456789"
    assert result["data"]["total_amount"] == 7500


def test_a_negative_amount_is_refused():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)

    result = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][0]["id"], "amount": -1}]})
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


# --- Exclusions (FR-W-071 alternate flow) ---------------------------------- #
def test_excluding_an_attendee_requires_a_reason_and_keeps_the_row():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _complete(user, _sheet(user, session))
    target = sheet["rows"][2]["id"]

    refused = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": target, "excluded": True}]})
    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")
    assert "not being paid" in refused["message"]

    ok = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": target, "excluded": True, "exclusion_reason": "Declined payment"}]})
    assert ok["success"], ok
    excluded = next(row for row in ok["data"]["rows"] if row["id"] == target)
    assert (excluded["excluded"], excluded["exclusion_reason"]) == (True, "Declined payment")
    # Retained, not deleted — the session linkage stays complete.
    assert ok["data"]["row_count"] == 3
    assert (ok["data"]["paid_count"], ok["data"]["excluded_count"]) == (2, 1)
    # An excluded attendee is not paid, so the total must not count them.
    assert excluded["amount"] == 0
    assert ok["data"]["total_amount"] == 10000


def test_reinstating_a_row_clears_its_exclusion_reason():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)
    target = sheet["rows"][0]["id"]

    PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": target, "excluded": True, "exclusion_reason": "Absent"}]})
    result = PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": target, "excluded": False}]})
    row = next(r for r in result["data"]["rows"] if r["id"] == target)
    assert (row["excluded"], row["exclusion_reason"]) == (False, "")


def test_a_row_from_another_sheet_is_refused():
    user = _finance()
    _p1, _c1, session_a = _session(user)
    _p2, _c2, session_b = _session(user)
    sheet_a, sheet_b = _sheet(user, session_a), _sheet(user, session_b)

    result = PaymentService.update_sheet(user, sheet_a["id"], {"rows": [{"id": sheet_b["rows"][0]["id"], "amount": 1}]})
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


# --- Masking (W-REP-006) ---------------------------------------------------- #
def test_a_non_finance_role_gets_masked_account_numbers_from_every_shape():
    finance, programme = _finance(), _programme()
    _project, _community, session = _session(finance)
    sheet = _complete(finance, _sheet(finance, session))

    detail = PaymentService.get_sheet(programme, sheet["id"])
    assert detail["success"], detail
    assert detail["data"]["masked"] is True
    for row in detail["data"]["rows"]:
        assert row["account_number"].endswith(row["account_number"][-4:])
        assert row["account_number"].startswith("••••••")
        assert "0123456" not in row["account_number"]
        assert row["masked"] is True

    listed = PaymentService.list_sheets(programme)
    assert listed["success"] and listed["data"][0]["masked"] is True

    # The finance role sees the full values from the same code path.
    unmasked = PaymentService.get_sheet(finance, sheet["id"])
    assert unmasked["data"]["masked"] is False
    assert unmasked["data"]["rows"][0]["account_number"] == "0123456700"


def test_a_non_finance_role_cannot_export_or_mutate():
    finance, programme = _finance(), _programme()
    _project, _community, session = _session(finance)
    sheet = _complete(finance, _sheet(finance, session))

    for result in (
        ExportService.render_payment_sheet(programme, sheet["id"], "xlsx"),
        ExportService.render_payment_sheet(programme, sheet["id"], "pdf"),
        PaymentService.export_context(programme, sheet["id"]),
        PaymentService.update_sheet(programme, sheet["id"], {"notes": "nope"}),
        PaymentService.finalize(programme, sheet["id"]),
        PaymentService.delete_sheet(programme, sheet["id"]),
        PaymentService.create_from_session(programme, {"attendance_session": session["id"]}),
        PaymentService.session_options(programme),
    ):
        assert (result["success"], result["error_code"]) == (False, "FORBIDDEN"), result


def test_a_role_with_neither_permission_sees_nothing():
    finance = _finance()
    outsider = user_with_permissions(Permission.VIEW_DASHBOARDS, email="donor@test.local")
    _project, _community, session = _session(finance)
    sheet = _sheet(finance, session)

    assert PaymentService.list_sheets(outsider)["error_code"] == "FORBIDDEN"
    assert PaymentService.get_sheet(outsider, sheet["id"])["error_code"] == "FORBIDDEN"


def test_a_masked_phone_keeps_only_its_tail():
    finance, programme = _finance(), _programme()
    _project, _community, session = _session(finance)
    sheet = _sheet(finance, session)

    row = PaymentService.get_sheet(programme, sheet["id"])["data"]["rows"][0]
    assert row["phone"].endswith("567")
    assert "08031" not in row["phone"]


# --- Financial-PII audit class (W-REP-006 'every view and export audited') -- #
def _events(verb, entity_type="reporting.PaymentSheet"):
    """Audit rows through the module's own read seam — `audit.models` is private
    (W-BE-001), and the Audit Explorer reads the log exactly this way."""
    return AuditService.search(filters={"verb": verb, "entity_type": entity_type})["data"]["results"]


def test_every_view_and_export_is_audited():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _complete(user, _sheet(user, session))

    PaymentService.list_sheets(user)
    PaymentService.get_sheet(user, sheet["id"])
    views = _events(AuditVerb.VIEW)
    assert {event["metadata"].get("view") for event in views} == {"list", "detail"}
    assert any(event["metadata"].get("masked") is False for event in views)

    ExportService.render_payment_sheet(user, sheet["id"], "xlsx")
    exports = _events(AuditVerb.EXPORT)
    assert len(exports) == 1
    assert exports[0]["metadata"]["format"] == "xlsx"
    assert exports[0]["metadata"]["total_amount"] == 15000


def test_a_masked_view_records_that_it_was_masked():
    finance, programme = _finance(), _programme()
    _project, _community, session = _session(finance)
    sheet = _sheet(finance, session)

    PaymentService.get_sheet(programme, sheet["id"])
    detail = [e for e in _events(AuditVerb.VIEW) if e["metadata"].get("view") == "detail"]
    assert detail and detail[0]["metadata"]["masked"] is True


def test_the_audit_trail_never_quotes_an_account_number():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)
    PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][0]["id"], "account_number": "0123456789", "amount": 4000}]})

    update = _events(AuditVerb.UPDATE)[0]  # search is newest-first
    assert "0123456789" not in str(update["metadata"])
    assert set(update["metadata"]["changed"][sheet["rows"][0]["id"]]) == {"account_number", "amount"}


# --- Lifecycle -------------------------------------------------------------- #
def test_finalizing_requires_every_payable_row_to_be_complete():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)

    blocked = PaymentService.finalize(user, sheet["id"])
    assert (blocked["success"], blocked["error_code"]) == (False, "VALIDATION_ERROR")
    assert "Aisha Bello is missing" in blocked["message"]

    completed = _complete(user, sheet)
    assert completed["incomplete_count"] == 0
    finalized = PaymentService.finalize(user, sheet["id"])
    assert finalized["success"], finalized
    assert finalized["data"]["status"] == PaymentSheetStatus.FINALIZED
    assert finalized["data"]["finalized_by"]["total_amount"] == 15000


def test_a_finalized_sheet_is_frozen():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _complete(user, _sheet(user, session))
    PaymentService.finalize(user, sheet["id"])

    edit = PaymentService.update_sheet(user, sheet["id"], {"notes": "after the fact"})
    assert (edit["success"], edit["error_code"]) == (False, "INVALID_TRANSITION")
    assert PaymentService.delete_sheet(user, sheet["id"])["error_code"] == "INVALID_TRANSITION"
    assert PaymentService.finalize(user, sheet["id"])["error_code"] == "INVALID_TRANSITION"
    # It stays exportable: the disbursement record is what finance needs to bank.
    assert ExportService.render_payment_sheet(user, sheet["id"], "xlsx")["success"] is True


def test_a_sheet_with_everyone_excluded_cannot_be_finalized():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)
    PaymentService.update_sheet(
        user,
        sheet["id"],
        {"rows": [{"id": row["id"], "excluded": True, "exclusion_reason": "Not eligible"} for row in sheet["rows"]]},
    )

    result = PaymentService.finalize(user, sheet["id"])
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")
    assert "nothing to disburse" in result["message"]


# --- Session picker --------------------------------------------------------- #
def test_the_session_picker_lists_committed_sessions_and_their_sheets():
    user = _finance()
    _project, _community, session = _session(user)
    _project2, _community2, empty = _session(user, attendees=[])

    options = PaymentService.session_options(user)
    assert options["success"], options
    ids = {option["id"]: option for option in options["data"]}
    assert session["id"] in ids
    # An empty session is not a payable source.
    assert empty["id"] not in ids
    assert ids[session["id"]]["payment_sheet"] is None
    assert ids[session["id"]]["attendee_count"] == 3

    sheet = _sheet(user, session)
    again = {option["id"]: option for option in PaymentService.session_options(user)["data"]}
    assert again[session["id"]]["payment_sheet"] == sheet["id"]


def test_the_session_picker_narrows_by_project():
    user = _finance()
    project_a, _community, session_a = _session(user)
    _project_b, _community_b, session_b = _session(user)

    scoped = {option["id"] for option in PaymentService.session_options(user, project_id=str(project_a.id))["data"]}
    assert scoped == {session_a["id"]}
    assert session_b["id"] not in scoped


# --- Exports (FR-W-071 step 3) --------------------------------------------- #
def test_the_xlsx_export_renders_with_totals():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _complete(user, _sheet(user, session))
    PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][2]["id"], "excluded": True, "exclusion_reason": "Declined"}]})

    result = ExportService.render_payment_sheet(user, sheet["id"], "xlsx")
    assert result["success"], result
    assert result["data"]["bytes"][:2] == b"PK"  # xlsx is a zip container
    assert result["data"]["filename"].endswith(".xlsx")

    from io import BytesIO

    from openpyxl import load_workbook

    ws = load_workbook(BytesIO(result["data"]["bytes"])).active
    values = [cell.value for row in ws.iter_rows() for cell in row]
    assert "Aisha Bello" in values
    assert "0123456700" in values  # full account number: finance-only path
    assert 10000 in values  # total of the two payable rows
    assert any(isinstance(v, str) and v.startswith("Excluded — Declined") for v in values)


def test_an_unsupported_export_format_is_refused():
    user = _finance()
    _project, _community, session = _session(user)
    sheet = _sheet(user, session)
    result = ExportService.render_payment_sheet(user, sheet["id"], "csv")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


def test_a_missing_sheet_is_not_found():
    import uuid

    user = _finance()
    assert PaymentService.get_sheet(user, uuid.uuid4())["error_code"] == "NOT_FOUND"
    assert ExportService.render_payment_sheet(user, uuid.uuid4(), "xlsx")["error_code"] == "NOT_FOUND"


def test_sheets_filter_by_community():
    """The community hub shows the sheets paid for *that* community (REP-03).

    `PaymentSheet.community_id` has been stored since the sheet was first created
    from an attendance session, but `list_sheets` could only narrow by project — so
    a community view had no way to ask its own question and would have had to filter
    a whole project's sheets in the browser.
    """
    finance = _finance()
    _, community_a, session_a = _session(finance)
    sheet_a = _sheet(finance, session_a)

    ward_b = WardFactory()
    project_b = ProjectFactory(name="Second campaign")
    community_b = make_community(project=project_b, ward=ward_b, settlement_name="Sabon Gari")
    session_b = AttendanceService.create(
        finance,
        {
            "community": str(community_b.id),
            "project": str(project_b.id),
            "activity_title": "Second dialogue",
            "activity_start": "2026-09-12",
            "attendees": ATTENDEES,
        },
    )
    assert session_b["success"], session_b
    sheet_b = _sheet(finance, session_b["data"])

    def ids(**filters):
        return {s["id"] for s in PaymentService.list_sheets(finance, filters)["data"]}

    assert ids(community=str(community_a.id)) == {sheet_a["id"]}
    assert ids(community=str(community_b.id)) == {sheet_b["id"]}
    # Unfiltered still returns both — the filter narrows, it does not become the scope.
    assert ids() == {sheet_a["id"], sheet_b["id"]}
