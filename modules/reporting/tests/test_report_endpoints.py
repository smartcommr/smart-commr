"""Reports Studio HTTP surface (ADD-REP §2 route table).

Service behaviour is covered in test_report_lifecycle; this file pins the wiring
the Studio depends on — route shapes, the standard envelope, serializer
validation, and the PDF stream.
"""

import pytest
from django.core.management import call_command
from django.test import override_settings

from ai_gateway.tests.factories import StubClient
from identity.enums import Permission
from identity.tests.factories import DEFAULT_PASSWORD, user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory

from .field_helpers import approved_activity_report

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-07"}


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    """The field activity reports the weekly rolls up arrive through the sync path,
    which validates against the published `rep05_activity` schema."""
    call_command("seed_form_schemas", verbosity=0)


def _login(api_client, *permissions, email="reporter@test.local"):
    user = user_with_permissions(*permissions, email=email, password=DEFAULT_PASSWORD)
    response = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + response.data["data"]["access"])
    return user


def _project(user):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    # One approved activity report with two participants — what the weekly rolls up.
    approved_activity_report(project, community, nd_female=1, nd_male=1)
    return project, community


def test_report_routes_require_authentication(api_client):
    assert api_client.get("/api/v1/reports/templates").status_code in (401, 403)
    assert api_client.get("/api/v1/reports/weekly").status_code in (401, 403)


def test_template_gallery_route(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)
    response = api_client.get("/api/v1/reports/templates")
    assert response.status_code == 200
    assert response.data["status"] is True
    assert {row["template"] for row in response.data["data"]} == {"weekly", "activity", "monthly", "handover", "project_synthesis"}


def test_authoring_is_permission_gated(api_client):
    _login(api_client)  # no permissions
    project = ProjectFactory()
    response = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json")
    assert response.status_code == 403
    assert response.data["error_code"] == "FORBIDDEN"


def test_create_read_and_patch_a_report(api_client):
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)

    created = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD, "title": "Week 32"}, format="json")
    assert created.status_code == 201, created.data
    report_id = created.data["data"]["id"]

    detail = api_client.get(f"/api/v1/reports/weekly/{report_id}")
    assert detail.status_code == 200
    assert detail.data["data"]["title"] == "Week 32"
    assert len(detail.data["data"]["sections"]) == 8

    patched = api_client.patch(
        f"/api/v1/reports/weekly/{report_id}",
        {"sections": {"successes": {"text": "Reached 2 participants and 99 others."}}},
        format="json",
    )
    assert patched.status_code == 200
    section = {s["key"]: s for s in patched.data["data"]["sections"]}["successes"]
    assert [f["canonical"] for f in section["flags"]] == ["99"]

    listed = api_client.get(f"/api/v1/reports/weekly?project={project.id}")
    assert [row["id"] for row in listed.data["data"]] == [report_id]


def test_the_source_preview_route_answers_for_roll_ups_only(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)
    project, _community = _project(None)
    response = api_client.get(f"/api/v1/reports/weekly/source-preview?project={project.id}&period_start=2026-08-01&period_end=2026-08-07")
    assert response.status_code == 200
    assert (response.data["data"]["approved"], response.data["data"]["scope_label"]) == (1, "Whole project")
    assert api_client.get(f"/api/v1/reports/activity/source-preview?project={project.id}&period_start=2026-08-01&period_end=2026-08-07").status_code == 404


def test_invalid_create_payload_returns_a_validation_envelope(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)
    response = api_client.post("/api/v1/reports/weekly", {"period_start": "2026-08-01"}, format="json")
    assert response.status_code == 400
    assert response.data["error_code"] == "VALIDATION_ERROR"
    assert "project" in response.data["data"]


def test_facts_regenerate_and_diff_routes(api_client):
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]

    regenerated = api_client.post(f"/api/v1/reports/weekly/{report_id}/facts")
    assert regenerated.status_code in (200, 202)
    assert regenerated.data["status"] is True

    diff = api_client.get(f"/api/v1/reports/weekly/{report_id}/facts-diff")
    assert diff.status_code == 200
    assert diff.data["data"]["to_version"] == 2
    assert diff.data["data"]["from_version"] == 1


def test_flag_submit_approve_and_pdf_routes(api_client):
    from organization.services import OrganizationService

    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION)
    OrganizationService.update_profile(user, {"org_name": "eHealth Africa"})
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]
    api_client.patch(f"/api/v1/reports/weekly/{report_id}", {"sections": {"challenges": {"text": "Fuel rose to 1,200 naira."}}}, format="json")

    assert api_client.post(f"/api/v1/reports/weekly/{report_id}/submit").status_code == 200
    blocked = api_client.post(f"/api/v1/reports/weekly/{report_id}/approve", {}, format="json")
    assert blocked.status_code == 400 and blocked.data["error_code"] == "VALIDATION_ERROR"

    justified = api_client.post(
        f"/api/v1/reports/weekly/{report_id}/flags",
        {"section": "challenges", "numeral": "1,200", "justification": "Market price from the team lead."},
        format="json",
    )
    assert justified.status_code == 200
    assert justified.data["data"]["open_flags"] == 0

    approved = api_client.post(f"/api/v1/reports/weekly/{report_id}/approve", {}, format="json")
    assert approved.status_code == 200
    assert approved.data["data"]["state"] == "approved"

    pdf = api_client.get(f"/api/v1/reports/weekly/{report_id}/export.pdf")
    assert pdf.status_code == 200
    assert pdf["Content-Type"] == "application/pdf"
    assert pdf.content[:5] == b"%PDF-"


def test_delete_route(api_client):
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]
    assert api_client.delete(f"/api/v1/reports/weekly/{report_id}").status_code == 200
    assert api_client.get(f"/api/v1/reports/weekly/{report_id}").status_code == 404


def test_prefill_edit_over_http_requires_a_justification(api_client):
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]

    rejected = api_client.patch(
        f"/api/v1/reports/weekly/{report_id}",
        {"prefill_overrides": [{"path": "participants.total", "value": 9}]},
        format="json",
    )
    assert rejected.status_code == 400
    assert rejected.data["error_code"] == "VALIDATION_ERROR"

    accepted = api_client.patch(
        f"/api/v1/reports/weekly/{report_id}",
        {"prefill_overrides": [{"path": "participants.total", "value": 9, "justification": "Two sheets pending entry."}]},
        format="json",
    )
    assert accepted.status_code == 200
    row = {r["path"]: r for r in accepted.data["data"]["prefill"]}["participants.total"]
    assert (row["value"], row["deterministic_value"]) == (9, 2)


def test_the_draft_route_answers_503_without_the_ai_tier(api_client):
    """`AI_TIER=none` is the default. A frontend that renders no AI button is a
    nicety; this refusal is the control (W-UI-006 — enforcement is server-side too),
    and it is the same answer whatever state the report happens to be in."""
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]

    response = api_client.post(f"/api/v1/reports/weekly/{report_id}/draft", {"section": "successes"}, format="json")

    assert response.status_code == 503
    assert response.data["error_code"] == "SERVICE_UNAVAILABLE"


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_the_draft_route_queues_and_collects(api_client, monkeypatch):
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: StubClient(response="Three participants attended a community dialogue."))
    user = _login(api_client, Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    project, _community = _project(user)
    report_id = api_client.post("/api/v1/reports/weekly", {"project": str(project.id), **PERIOD}, format="json").data["data"]["id"]

    queued = api_client.post(f"/api/v1/reports/weekly/{report_id}/draft", {"section": "summary_of_activities"}, format="json")
    assert queued.status_code == 202, queued.data
    section = {s["key"]: s for s in queued.data["data"]["sections"]}["summary_of_activities"]
    assert section["ai_drafted"] is True
    assert section["model_tag"] == "stub-model:7b"

    collected = api_client.get(f"/api/v1/reports/weekly/{report_id}/draft")
    assert collected.status_code == 200
    assert collected.data["data"]["running"] == 0


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_the_draft_route_validates_its_only_field(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)
    assert api_client.post("/api/v1/reports/weekly/00000000-0000-0000-0000-000000000001/draft", {}, format="json").status_code == 400


def test_report_service_rejects_an_unknown_template_route(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)
    assert api_client.get("/api/v1/reports/quarterly").status_code == 404
