"""
The two HTTP surfaces, walked as their consumers walk them.

`/api/v1/public/*` is the frozen middleware contract, so its wire behaviour is
asserted here rather than only at the service layer: which authentication scheme
it accepts, which it refuses, and the envelope the middleware team codes against.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import DEFAULT_PASSWORD, user_with_permissions
from integration.enums import TokenScope
from projects.tests.factories import make_community
from workflow.enums import SubmissionState
from workflow.services import WorkflowService
from workflow.tests.factories import SubmissionFactory

from .factories import ALL_READ_PERMISSIONS, issue_token

pytestmark = pytest.mark.django_db

SUBMISSIONS = "/api/v1/public/submissions"
FACTS = "/api/v1/public/report-facts"
AGGREGATES = "/api/v1/public/aggregates/campaign"
DEFINITIONS = "/api/v1/public/form-definitions"


@pytest.fixture
def admin():
    return user_with_permissions(Permission.MANAGE_INTEGRATIONS, *ALL_READ_PERMISSIONS, email="integration.admin@test.local", password=DEFAULT_PASSWORD)


def _as_token(api_client, admin, scopes):
    plaintext, _ = issue_token(admin, scopes)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    return plaintext


def _as_session(api_client, email="integration.admin@test.local"):
    response = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + response.data["data"]["access"])


# --------------------------------------------------------------------------- #
# Authentication on the machine surface
# --------------------------------------------------------------------------- #
def test_public_endpoints_reject_anonymous_callers(api_client):
    for url in (SUBMISSIONS, FACTS, AGGREGATES):
        assert api_client.get(url).status_code in (401, 403)
    assert api_client.post(DEFINITIONS, {}, format="json").status_code in (401, 403)


def test_a_browser_session_cannot_reach_the_machine_surface(api_client, admin):
    """Token auth only. The SPA's JWT is not a machine credential, and the
    endpoint says so rather than quietly serving it (SAD §4.2)."""
    _as_session(api_client)
    assert api_client.get(SUBMISSIONS).status_code in (401, 403)


def test_a_scoped_token_walks_the_read_surface(api_client, admin):
    community = make_community()
    submission = SubmissionFactory(tool_code="mob01_tor_ack", community=community, project=community.project, state=SubmissionState.SYNCED, payload={"ok": True})
    WorkflowService.review(admin, submission.id, "approve")

    _as_token(api_client, admin, [TokenScope.SUBMISSIONS_READ, TokenScope.AGGREGATES_READ])

    response = api_client.get(SUBMISSIONS)
    assert response.status_code == 200
    body = response.data
    assert body["status"] is True
    assert [item["id"] for item in body["data"]["items"]] == [str(submission.id)]
    assert body["data"]["next_cursor"]

    aggregates = api_client.get(AGGREGATES, {"period_type": "monthly"})
    assert aggregates.status_code == 200
    assert aggregates.data["data"]["items"] == []


def test_the_scope_a_token_lacks_is_a_403_on_the_wire(api_client, admin):
    _as_token(api_client, admin, [TokenScope.AGGREGATES_READ])
    response = api_client.get(FACTS)
    assert response.status_code == 403
    assert response.data["error_code"] == "FORBIDDEN"
    assert "facts:read" in response.data["message"]


def test_a_revoked_token_stops_working_immediately(api_client, admin):
    from integration.services import TokenService

    plaintext, token = issue_token(admin, [TokenScope.SUBMISSIONS_READ])
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {plaintext}")
    assert api_client.get(SUBMISSIONS).status_code == 200

    TokenService.revoke(admin, token["id"])
    assert api_client.get(SUBMISSIONS).status_code == 401


def test_replication_over_the_wire(api_client, admin):
    import json
    from pathlib import Path

    document = json.loads((Path(__file__).resolve().parents[2] / "forms_engine" / "tests" / "golden" / "rendering" / "documents" / "mon02_supervision.v1.json").read_text())
    _as_token(api_client, admin, [TokenScope.FORMS_REPLICATE])

    response = api_client.post(DEFINITIONS, {"code": "mon02_supervision", "title": "Supervision visit", "document": document}, format="json")
    assert response.status_code == 201
    assert response.data["data"]["version"] == 1

    # A missing document is a validation error, not a 500.
    assert api_client.post(DEFINITIONS, {"code": "x"}, format="json").status_code == 400


# --------------------------------------------------------------------------- #
# Administration surface
# --------------------------------------------------------------------------- #
def test_admin_surface_issues_and_revokes_through_http(api_client, admin):
    _as_session(api_client)

    catalogue = api_client.get("/api/v1/integration/catalogue")
    assert catalogue.status_code == 200
    assert {entry["code"] for entry in catalogue.data["data"]["scopes"]} == set(TokenScope.values)

    issued = api_client.post("/api/v1/integration/tokens", {"name": "Middleware", "scopes": [TokenScope.FACTS_READ]}, format="json")
    assert issued.status_code == 201
    assert issued.data["data"]["token"].startswith("commr_")
    token_id = issued.data["data"]["id"]

    rotated = api_client.post(f"/api/v1/integration/tokens/{token_id}/rotate")
    assert rotated.status_code == 201
    assert rotated.data["data"]["token"] != issued.data["data"]["token"]

    assert api_client.delete(f"/api/v1/integration/tokens/{rotated.data['data']['id']}").status_code == 200
    assert all(row["active"] is False for row in api_client.get("/api/v1/integration/tokens").data["data"])


def test_admin_surface_is_permission_gated(api_client):
    user_with_permissions(Permission.MANAGE_REPORTS, email="not.an.integrator@test.local", password=DEFAULT_PASSWORD)
    _as_session(api_client, email="not.an.integrator@test.local")
    assert api_client.get("/api/v1/integration/tokens").status_code == 403
    assert api_client.get("/api/v1/integration/webhooks").status_code == 403
    assert api_client.get("/api/v1/integration/deliveries").status_code == 403


def test_webhook_crud_over_http(api_client, admin):
    _as_session(api_client)
    created = api_client.post("/api/v1/integration/webhooks", {"name": "Middleware", "url": "https://middleware.test/hooks", "events": ["submission.approved"]}, format="json")
    assert created.status_code == 201
    assert created.data["data"]["secret"]
    webhook_id = created.data["data"]["id"]

    patched = api_client.patch(f"/api/v1/integration/webhooks/{webhook_id}", {"events": ["report.approved"], "active": False}, format="json")
    assert patched.data["data"]["events"] == ["report.approved"]
    assert patched.data["data"]["active"] is False

    rotated = api_client.post(f"/api/v1/integration/webhooks/{webhook_id}/rotate-secret")
    assert rotated.data["data"]["secret"] != created.data["data"]["secret"]

    assert api_client.delete(f"/api/v1/integration/webhooks/{webhook_id}").status_code == 200
    assert api_client.get("/api/v1/integration/webhooks").data["data"] == []
