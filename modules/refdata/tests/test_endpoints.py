"""Endpoint wiring + service-layer gating surfaces over HTTP (W-SYS-002)."""

import pytest

from identity.tests.factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db


def _login(api_client, email):
    UserFactory(email=email, password=DEFAULT_PASSWORD)
    r = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])


def test_option_lists_requires_authentication(api_client):
    r = api_client.get("/api/v1/refdata/option-lists")
    assert r.status_code in (401, 403)


def test_authenticated_user_can_read_option_lists(api_client):
    _login(api_client, "reader@test.local")
    r = api_client.get("/api/v1/refdata/option-lists")
    assert r.status_code == 200
    assert r.data["status"] is True


def test_create_option_list_forbidden_without_manage_permission(api_client):
    _login(api_client, "plain@test.local")
    r = api_client.post("/api/v1/refdata/option-lists", {"code": "x", "name": "X"}, format="json")
    assert r.status_code == 403
    assert r.data["error_code"] == "FORBIDDEN"
