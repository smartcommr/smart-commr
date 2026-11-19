"""The capabilities route — the one HTTP surface the AI tier exposes (SAD §5.5).

It is what drives every AI affordance in the frontend, so the shape it answers
with when the tier is *off* matters as much as the shape when it is on: 200 with
everything false, never a 404 or a 503. A missing route would make "no AI" look
like a broken deployment.
"""

import pytest
from django.test import override_settings

from identity.enums import Permission
from identity.tests.factories import DEFAULT_PASSWORD, user_with_permissions

pytestmark = pytest.mark.django_db

URL = "/api/v1/ai/capabilities"


def _login(api_client, *permissions, email="drafter@test.local"):
    user_with_permissions(*permissions, email=email, password=DEFAULT_PASSWORD)
    response = api_client.post("/api/v1/auth/token", {"email": email, "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + response.data["data"]["access"])


def test_capabilities_requires_authentication(api_client):
    assert api_client.get(URL).status_code in (401, 403)


@override_settings(AI_TIER="none")
def test_capabilities_answers_200_with_nothing_enabled(api_client):
    _login(api_client, Permission.MANAGE_REPORTS)

    response = api_client.get(URL)

    assert response.status_code == 200
    assert response.data["status"] is True
    assert response.data["data"]["drafting"] is False
    assert response.data["data"]["tier"] == "none"


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_capabilities_names_the_pinned_model_when_enabled(api_client, stub_client):
    _login(api_client, Permission.MANAGE_REPORTS)

    data = api_client.get(URL).data["data"]

    assert data["drafting"] is True
    assert data["model_tag"] == "stub-model:7b"
