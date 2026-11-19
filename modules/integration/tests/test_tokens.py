"""Machine tokens: issue, rotate, revoke, authenticate, audit (SAD §4.2, W-SYS-002).

The property under test throughout is that a token **narrows** and never widens: it
carries scopes, it speaks for a principal, and both have to agree before a single
row is read.
"""

import pytest
from rest_framework.exceptions import AuthenticationFailed

from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from integration.authentication import IntegrationTokenAuthentication
from integration.enums import TokenScope
from integration.models import IntegrationToken
from integration.services import PublicReadService, TokenService

from .factories import integration_admin, issue_token

pytestmark = pytest.mark.django_db


def _request(path="/api/v1/public/submissions", token=None, keyword="Token"):
    """A minimal request object with just what the authenticator reads."""

    class _Request:
        META = {"HTTP_AUTHORIZATION": f"{keyword} {token}" if token else ""}
        path = "/api/v1/public/submissions"
        method = "GET"

    request = _Request()
    request.path = path
    return request


# --------------------------------------------------------------------------- #
# Issue / rotate / revoke
# --------------------------------------------------------------------------- #
def test_issue_returns_the_secret_once_and_stores_only_a_hash():
    admin = integration_admin()
    plaintext, token = issue_token(admin, [TokenScope.SUBMISSIONS_READ])

    row = IntegrationToken.objects.get(id=token["id"])
    assert plaintext.startswith("commr_")
    assert plaintext not in (row.token_hash, row.prefix)
    assert row.token_hash not in plaintext
    # And no read path echoes it back.
    listed = TokenService.list_tokens(admin)["data"][0]
    assert "token" not in listed


def test_issue_requires_manage_integrations():
    assert TokenService.issue(UserFactory(), {"name": "x", "scopes": [TokenScope.FACTS_READ]})["error_code"] == "FORBIDDEN"


def test_issue_rejects_scopes_the_principal_does_not_hold():
    """A token cannot exceed its principal — caught at issue, not at first 403."""
    admin = integration_admin()
    weak = user_with_permissions(Permission.VIEW_DASHBOARDS, email="weak.principal@test.local")
    result = TokenService.issue(admin, {"name": "Too wide", "scopes": [TokenScope.SUBMISSIONS_READ], "principal": str(weak.id)})
    assert result["error_code"] == "VALIDATION_ERROR"
    assert "submissions:read" in result["message"]
    # …while a scope the principal does hold is fine.
    assert TokenService.issue(admin, {"name": "Right-sized", "scopes": [TokenScope.AGGREGATES_READ], "principal": str(weak.id)})["success"]


def test_unknown_scope_rejected():
    assert TokenService.issue(integration_admin(), {"name": "x", "scopes": ["everything:read"]})["error_code"] == "VALIDATION_ERROR"


def test_rotate_issues_a_new_secret_and_kills_the_old_one():
    admin = integration_admin()
    old_plaintext, old = issue_token(admin, [TokenScope.FACTS_READ])

    rotated = TokenService.rotate(admin, old["id"])["data"]
    assert rotated["token"] != old_plaintext
    assert rotated["scopes"] == [TokenScope.FACTS_READ]
    assert rotated["rotated_from"] == old["id"]

    assert TokenService.resolve(old_plaintext) is None
    assert TokenService.resolve(rotated["token"]) is not None


def test_revoked_and_inactive_principal_tokens_are_rejected():
    admin = integration_admin()
    plaintext, token = issue_token(admin, [TokenScope.SUBMISSIONS_READ])
    assert TokenService.resolve(plaintext) is not None

    TokenService.revoke(admin, token["id"])
    assert TokenService.resolve(plaintext) is None

    # Deactivating the principal takes its machines down with it.
    other_plaintext, other = issue_token(admin, [TokenScope.SUBMISSIONS_READ], name="Second")
    admin.is_active = False
    admin.save(update_fields=["is_active"])
    assert TokenService.resolve(other_plaintext) is None


def test_garbage_credentials_resolve_to_nothing():
    admin = integration_admin()
    plaintext, _ = issue_token(admin, [TokenScope.SUBMISSIONS_READ])
    prefix = plaintext.split("_")[1]
    for candidate in ("", "nonsense", "commr_deadbeef_wrong", f"commr_{prefix}_wrongsecret", plaintext.replace("commr", "other")):
        assert TokenService.resolve(candidate) is None


# --------------------------------------------------------------------------- #
# Authentication class
# --------------------------------------------------------------------------- #
def test_authentication_returns_the_principal_and_the_token():
    admin = integration_admin()
    plaintext, _ = issue_token(admin, [TokenScope.SUBMISSIONS_READ])

    user, token = IntegrationTokenAuthentication().authenticate(_request(token=plaintext))
    assert user.id == admin.id
    assert token.scopes == [TokenScope.SUBMISSIONS_READ]


def test_authentication_ignores_bearer_and_rejects_bad_tokens():
    auth = IntegrationTokenAuthentication()
    # `Bearer` belongs to the SPA's JWT — this authenticator must pass, not fail.
    assert auth.authenticate(_request(token="some.jwt.value", keyword="Bearer")) is None
    assert auth.authenticate(_request(token=None)) is None
    with pytest.raises(AuthenticationFailed):
        auth.authenticate(_request(token="commr_bad_secret"))


def test_every_token_use_is_audited_and_stamped():
    admin = integration_admin()
    plaintext, token = issue_token(admin, [TokenScope.AGGREGATES_READ])
    IntegrationTokenAuthentication().authenticate(_request(path="/api/v1/public/aggregates/campaign", token=plaintext))

    events = AuditService.search(filters={"entity_type": "integration.IntegrationToken", "entity_id": token["id"], "verb": "view"})["data"]["results"]
    assert len(events) == 1
    assert events[0]["metadata"]["path"] == "/api/v1/public/aggregates/campaign"
    assert events[0]["metadata"]["scopes"] == [TokenScope.AGGREGATES_READ]
    assert IntegrationToken.objects.get(id=token["id"]).last_used_at is not None


def test_issue_rotate_revoke_are_audited():
    admin = integration_admin()
    _, token = issue_token(admin, [TokenScope.FACTS_READ])
    TokenService.rotate(admin, token["id"])
    verbs = {event["verb"] for event in AuditService.search(filters={"entity_type": "integration.IntegrationToken"})["data"]["results"]}
    assert {"create", "update"} <= verbs


# --------------------------------------------------------------------------- #
# Scope enforcement at the service layer
# --------------------------------------------------------------------------- #
def test_a_facts_token_cannot_fetch_submissions():
    admin = integration_admin()
    _, token = issue_token(admin, [TokenScope.FACTS_READ])
    scopes = token["scopes"]

    denied = PublicReadService.submissions(admin, scopes)
    assert denied["error_code"] == "FORBIDDEN"
    assert "submissions:read" in denied["message"]
    # …and the same principal reading what the token *does* carry succeeds.
    assert PublicReadService.report_facts(admin, scopes)["success"] is True


def test_scopes_do_not_widen_the_principal():
    """The scope is necessary, never sufficient: strip the permission and the
    scope alone buys nothing."""
    weak = user_with_permissions(Permission.MANAGE_INTEGRATIONS, email="scoped.but.unpermitted@test.local")
    result = PublicReadService.submissions(weak, [TokenScope.SUBMISSIONS_READ])
    assert result["error_code"] == "FORBIDDEN"


def test_a_token_with_no_scopes_reads_nothing():
    admin = integration_admin()
    for method in (PublicReadService.submissions, PublicReadService.report_facts, PublicReadService.campaign_aggregates):
        assert method(admin, [])["error_code"] == "FORBIDDEN"
