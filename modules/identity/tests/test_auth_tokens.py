"""Token lifecycle: httpOnly cookie, rotation, blacklist, logout (W-SYS-001)."""

import pytest
from django.conf import settings

from audit.services import AuditService

from .factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

COOKIE = settings.JWT_REFRESH_COOKIE_NAME


def _login(api_client, email="u@test.local"):
    UserFactory(email=email, password=DEFAULT_PASSWORD)
    return api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")


def test_login_sets_httponly_cookie_and_hides_refresh(api_client):
    r = _login(api_client)
    assert r.status_code == 200
    assert "access" in r.data["data"]
    assert "refresh" not in r.data["data"]
    cookie = r.cookies.get(COOKIE)
    assert cookie is not None
    assert cookie["httponly"]
    assert cookie["path"] == settings.JWT_REFRESH_COOKIE_PATH


def test_login_writes_audit_row(api_client):
    _login(api_client, email="audited@test.local")
    assert AuditService.exists(verb="login", actor_email="audited@test.local")


def test_refresh_rotates_and_old_token_is_blacklisted(api_client):
    r = _login(api_client)
    old = r.cookies.get(COOKIE).value

    api_client.cookies[COOKIE] = old
    r2 = api_client.post("/api/v1/auth/refresh")
    assert r2.status_code == 200
    new = r2.cookies.get(COOKIE).value
    assert new != old

    # Re-using the rotated-out token must fail (blacklisted).
    api_client.cookies[COOKIE] = old
    r3 = api_client.post("/api/v1/auth/refresh")
    assert r3.status_code == 401
    assert r3.data["error_code"] == "INVALID_TOKEN"


def test_logout_blacklists_and_clears_cookie(api_client):
    r = _login(api_client)
    refresh = r.cookies.get(COOKIE).value

    api_client.cookies[COOKIE] = refresh
    r2 = api_client.post("/api/v1/auth/logout")
    assert r2.status_code == 200
    assert AuditService.exists(verb="logout")

    # Cannot refresh after logout.
    api_client.cookies[COOKIE] = refresh
    r3 = api_client.post("/api/v1/auth/refresh")
    assert r3.status_code == 401


def test_refresh_without_cookie_is_unauthorized(api_client):
    r = api_client.post("/api/v1/auth/refresh")
    assert r.status_code == 401


def test_me_requires_auth_and_returns_permissions(api_client):
    r = _login(api_client)
    access = r.data["data"]["access"]
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + access)
    me = api_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.data["data"]["user"]["email"] == "u@test.local"
    assert "permissions" in me.data["data"]
