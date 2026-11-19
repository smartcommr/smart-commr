"""Payment-sheet + official-pool HTTP surface (ADD-REP §2 route table).

Service behaviour lives in test_payments / test_official_pool; this file pins the
wiring: route shapes, the standard envelope, serializer validation, the streamed
exports, and that the masking is delivered by the API rather than by the client.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import DEFAULT_PASSWORD, user_with_permissions
from monitoring.services import AttendanceService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _login(api_client, *permissions, email="finance@test.local"):
    user = user_with_permissions(*permissions, email=email, password=DEFAULT_PASSWORD)
    response = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + response.data["data"]["access"])
    return user


def _session(user, title="Community dialogue"):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    session = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": title,
            "activity_start": "2026-09-10",
            "attendees": [
                {"full_name": "Aisha Bello", "sex": "female", "designation": "Ward focal person"},
                {"full_name": "Musa Yusuf", "sex": "male", "designation": "Town announcer"},
            ],
        },
    )
    return project, session["data"]


def test_payment_routes_require_authentication(api_client):
    assert api_client.get("/api/v1/payments").status_code in (401, 403)
    assert api_client.get("/api/v1/payments/sessions").status_code in (401, 403)


def test_the_tool_is_gated_on_manage_payments(api_client):
    """W-UI-006: the tool renders only for holders, and the API refuses everyone else
    regardless of what the client chose to render."""
    user = _login(api_client, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email="nofinance@test.local")
    _project, session = _session(user)

    assert api_client.get("/api/v1/payments/sessions").status_code == 403
    created = api_client.post("/api/v1/payments", {"attendance_session": session["id"]}, format="json")
    assert created.status_code == 403
    assert created.data["error_code"] == "FORBIDDEN"


def test_the_full_payment_flow_over_http(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, session = _session(user)

    sessions = api_client.get(f"/api/v1/payments/sessions?project={project.id}")
    assert sessions.status_code == 200
    assert [option["id"] for option in sessions.data["data"]] == [session["id"]]

    created = api_client.post("/api/v1/payments", {"attendance_session": session["id"], "notes": "Transport reimbursement"}, format="json")
    assert created.status_code == 201
    assert created.data["status"] is True
    sheet = created.data["data"]
    assert [row["full_name"] for row in sheet["rows"]] == ["Aisha Bello", "Musa Yusuf"]

    patched = api_client.patch(
        f"/api/v1/payments/{sheet['id']}",
        {
            "rows": [
                {"id": sheet["rows"][0]["id"], "account_name": "Aisha Bello", "account_number": "0123456789", "bank_name": "First Bank", "amount": 5000, "signature_present": True},
                {"id": sheet["rows"][1]["id"], "excluded": True, "exclusion_reason": "Absent at disbursement"},
            ]
        },
        format="json",
    )
    assert patched.status_code == 200
    assert patched.data["data"]["total_amount"] == 5000
    assert patched.data["data"]["excluded_count"] == 1

    finalized = api_client.post(f"/api/v1/payments/{sheet['id']}/finalize")
    assert finalized.status_code == 200
    assert finalized.data["data"]["status"] == "finalized"

    xlsx = api_client.get(f"/api/v1/payments/{sheet['id']}/export?format=xlsx")
    assert xlsx.status_code == 200
    assert xlsx["Content-Type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert xlsx.content[:2] == b"PK"

    pdf = api_client.get(f"/api/v1/payments/{sheet['id']}/export?format=pdf")
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-"


def test_nuban_validation_over_http(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    _project, session = _session(user)
    sheet = api_client.post("/api/v1/payments", {"attendance_session": session["id"]}, format="json").data["data"]

    rejected = api_client.patch(f"/api/v1/payments/{sheet['id']}", {"rows": [{"id": sheet["rows"][0]["id"], "account_number": "12345"}]}, format="json")
    assert rejected.status_code == 400
    assert rejected.data["error_code"] == "VALIDATION_ERROR"


def test_a_bad_body_is_a_validation_error(api_client):
    _login(api_client, Permission.MANAGE_PAYMENTS)
    response = api_client.post("/api/v1/payments", {}, format="json")
    assert response.status_code == 400
    assert response.data["error_code"] == "VALIDATION_ERROR"


def test_masking_is_delivered_by_the_api(api_client):
    finance = user_with_permissions(Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email="finance2@test.local", password=DEFAULT_PASSWORD)
    _project, session = _session(finance)
    from reporting.services import PaymentService

    sheet = PaymentService.create_from_session(finance, {"attendance_session": session["id"]})["data"]
    PaymentService.update_sheet(finance, sheet["id"], {"rows": [{"id": sheet["rows"][0]["id"], "account_number": "0123456789", "amount": 3000}]})

    _login(api_client, Permission.MANAGE_REPORTS, email="programme@test.local")
    detail = api_client.get(f"/api/v1/payments/{sheet['id']}")
    assert detail.status_code == 200
    assert detail.data["data"]["masked"] is True
    assert detail.data["data"]["rows"][0]["account_number"] == "••••••6789"

    # …and the same role cannot pull the export.
    assert api_client.get(f"/api/v1/payments/{sheet['id']}/export?format=xlsx").status_code == 403


def test_official_pool_and_chip_routes(api_client):
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email="pm@test.local")
    project, _attendance = _session(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13"}, format="json").data["data"]["id"]

    empty = api_client.get("/api/v1/reports/pool")
    assert empty.status_code == 200
    assert empty.data["data"]["count"] == 0  # nothing approved yet

    api_client.post(f"/api/v1/reports/weekly/{report_id}/submit")
    api_client.post(f"/api/v1/reports/weekly/{report_id}/approve", {}, format="json")

    pool = api_client.get("/api/v1/reports/pool?template=weekly")
    assert pool.status_code == 200
    assert [report["id"] for report in pool.data["data"]["reports"]] == [report_id]

    chips = api_client.get(f"/api/v1/dashboards/reports?project={project.id}")
    assert chips.status_code == 200
    assert chips.data["data"]["by_state"]["approved"] == 1

    export = api_client.post("/api/v1/exports/reports?format=xlsx")
    assert export.status_code == 200
    assert export.data["data"]["row_count"] == 1


def test_a_binary_export_format_reaches_the_view(api_client):
    """Regression: DRF's content-negotiation `format` override used to intercept
    `?format=png|jpeg|pdf|xlsx` and answer its own 404 before any view ran, which
    silently broke every binary download the FE requests that way. `?format=` is
    ours (see REST_FRAMEWORK.URL_FORMAT_OVERRIDE)."""
    import uuid

    _login(api_client, Permission.MANAGE_PAYMENTS, email="binary@test.local")
    for url in (
        f"/api/v1/problem-trees/{uuid.uuid4()}/export?format=png",
        f"/api/v1/payments/{uuid.uuid4()}/export?format=xlsx",
    ):
        response = api_client.get(url)
        # The view answered (our envelope), rather than DRF refusing the format.
        assert response.data["error_code"] == "NOT_FOUND", url
        assert response.data["status"] is False


def test_the_evidence_route_lists_candidates(api_client):
    from monitoring.services import SupervisionVisitService

    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, email="author@test.local")
    project, session = _session(user)
    # Phase 38: a weekly's MOV candidates are supervision visits (and media) — the
    # attendance sessions left with the platform block it no longer carries.
    community_id = session["community"]
    visit = SupervisionVisitService.create(
        user,
        community_id,
        {"visit_date": "2026-09-10", "supervisors": "L. Ibrahim", "focus_areas": [{"area": "community_feedback_captured", "status": "done", "observations": "Asked for earlier start times."}]},
    )["data"]
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13"}, format="json").data["data"]["id"]

    response = api_client.get(f"/api/v1/reports/weekly/{report_id}/evidence")
    assert response.status_code == 200
    element = response.data["data"]["elements"][0]
    assert [candidate["id"] for candidate in element["candidates"]] == [visit["id"]]

    selected = api_client.patch(
        f"/api/v1/reports/weekly/{report_id}",
        {"prefill_overrides": [{"path": "evidence", "value": [{"kind": "supervision_visit", "id": visit["id"]}]}]},
        format="json",
    )
    assert selected.status_code == 200
    row = {r["path"]: r for r in selected.data["data"]["prefill"]}["evidence"]
    assert [item["id"] for item in row["value"]] == [visit["id"]]


# --------------------------------------------------------------------------- #
# the field leg's HTTP surface (W-REP-013)
# --------------------------------------------------------------------------- #
def _held_sheet(user):
    """One held field sheet, straight through the model — this file pins wiring, and
    the push path itself is covered in test_payment_field_leg."""
    from reporting.enums import PaymentSheetSource, PaymentSheetStatus
    from reporting.models import PaymentRow, PaymentSheet

    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    sheet = PaymentSheet.objects.create(
        attendance_session_id=None,
        project=project,
        community_id=community.id,
        activity_title="Household sensitisation drive",
        status=PaymentSheetStatus.AWAITING_ATTENDANCE,
        source=PaymentSheetSource.FIELD,
        validation={"outcome": "awaiting", "payee_count": 1},
        created_by=user,
    )
    PaymentRow.objects.create(sheet=sheet, position=0, full_name="Aisha Bello", amount=4500, created_by=user)
    return project, community, sheet


def test_the_detail_shape_carries_status_source_and_the_validation_verdict(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    _project, _community, sheet = _held_sheet(user)

    response = api_client.get(f"/api/v1/payments/{sheet.id}")

    assert response.status_code == 200
    data = response.data["data"]
    assert data["status"] == "awaiting_attendance"
    assert data["status_label"] == "Awaiting attendance"
    assert data["source"] == "field"
    assert data["attendance_session"] is None
    assert data["validation"]["outcome"] == "awaiting"
    # The server answers "may I freeze this?" so a disabled button and the endpoint
    # can never disagree.
    assert data["can_finalize"] is False


def test_the_list_filters_by_the_new_statuses(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    _project, _community, sheet = _held_sheet(user)

    held = api_client.get("/api/v1/payments?status=awaiting_attendance")
    assert held.status_code == 200
    assert [row["id"] for row in held.data["data"]] == [str(sheet.id)]

    assert api_client.get("/api/v1/payments?status=draft").data["data"] == []


def test_revalidate_is_wired_and_finance_only(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    _project, _community, sheet = _held_sheet(user)

    # Still nothing to check against — the route resolves and the service answers.
    response = api_client.post(f"/api/v1/payments/{sheet.id}/revalidate")
    assert response.status_code == 404
    assert response.data["error_code"] == "NOT_FOUND"

    _login(api_client, Permission.MANAGE_REPORTS, email="author@test.local")
    refused = api_client.post(f"/api/v1/payments/{sheet.id}/revalidate")
    assert refused.status_code == 403
    assert refused.data["error_code"] == "FORBIDDEN"


def test_finalize_over_http_refuses_a_held_sheet(api_client):
    user = _login(api_client, Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    _project, _community, sheet = _held_sheet(user)

    response = api_client.post(f"/api/v1/payments/{sheet.id}/finalize")

    assert response.status_code == 409
    assert response.data["error_code"] == "INVALID_TRANSITION"
