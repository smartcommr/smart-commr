"""Capability advertisement and graceful degradation (SAD §5.5, W-NFR-008).

`AI_TIER=none` is the default and a supported configuration: the envelope reports
nothing, `draft_section` refuses with SERVICE_UNAVAILABLE, and no socket is ever
opened. That is tested here rather than assumed, because "the tier is absent" is
the configuration most instances will actually run.
"""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import override_settings

from ai_gateway.enums import AITier
from ai_gateway.services import AIGatewayService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions

pytestmark = pytest.mark.django_db


def _user():
    return user_with_permissions(Permission.MANAGE_REPORTS)


@override_settings(AI_TIER="none")
def test_no_tier_advertises_nothing_and_never_probes(monkeypatch):
    monkeypatch.setattr(
        "ai_gateway.services.build_client",
        lambda: pytest.fail("capabilities must not open a socket when the tier is off"),
    )
    data = AIGatewayService.capabilities(_user())["data"]

    assert data["tier"] == AITier.NONE
    assert data["drafting"] is False
    assert data["vision"] is False
    assert data["reachable"] is False
    # No model tag is advertised for a tier that cannot run one — the frontend must
    # not name a model the instance does not have.
    assert data["model_tag"] == ""


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_tier_a_advertises_drafting_but_not_vision(stub_client):
    data = AIGatewayService.capabilities(_user())["data"]

    assert (data["tier"], data["drafting"], data["vision"]) == (AITier.A, True, False)
    assert data["model_tag"] == "stub-model:7b"
    assert data["reachable"] is True


@override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")
def test_tier_b_adds_vision(stub_client):
    data = AIGatewayService.capabilities(_user())["data"]

    assert (data["drafting"], data["vision"]) == (True, True)
    assert data["vision_model_tag"] == "stub-vlm:7b"


@override_settings(AI_TIER="not-a-tier")
def test_an_unrecognised_tier_falls_back_to_off():
    """A typo in AI_TIER must fail closed. Guessing at the operator's intent would
    mean enabling AI on an instance whose configuration does not ask for it."""
    assert AIGatewayService.capability_map()["drafting"] is False


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_an_enabled_tier_with_no_sidecar_is_reachable_false_not_disabled(stub_client_unavailable):
    """Drafting stays *offered* while the sidecar is down: an operator who enabled
    the profile deserves "the model is not answering", not a vanished button."""
    data = AIGatewayService.capability_map()

    assert data["drafting"] is True
    assert data["reachable"] is False
    assert "not answering" in data["message"]


@override_settings(AI_TIER="none")
def test_drafting_refuses_with_service_unavailable_when_the_tier_is_off():
    result = AIGatewayService.draft_section(
        _user(),
        permission=Permission.MANAGE_REPORTS,
        subject_id="00000000-0000-0000-0000-000000000001",
        report_template="weekly",
        section_spec={"key": "successes", "label": "Successes"},
        facts_document={"participants": {"total": 3}},
    )

    assert result["success"] is False
    assert result["error_code"] == "SERVICE_UNAVAILABLE"


def test_capabilities_requires_a_session():
    assert AIGatewayService.capabilities(AnonymousUser())["error_code"] == "UNAUTHORIZED"


@override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b")
def test_drafting_is_permission_gated_at_the_gateway_not_only_at_the_caller(stub_client):
    """The gateway sits below its callers and does not take their authorization on
    trust (W-SYS-002) — the caller's check is the first of two, not the only one."""
    without = user_with_permissions()  # authenticated, no report permissions

    result = AIGatewayService.draft_section(
        without,
        permission=Permission.MANAGE_REPORTS,
        subject_id="00000000-0000-0000-0000-000000000001",
        report_template="weekly",
        section_spec={"key": "successes", "label": "Successes"},
        facts_document={},
    )

    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"
    assert stub_client.calls == []
