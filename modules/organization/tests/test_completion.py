"""Compliance completion math across 0/18 → 18/18 incl. MOV states (W-BE-014)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from organization.enums import ComplianceElement
from organization.services import CompletionService, OrganizationService

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_ORGANIZATION)


def test_fresh_instance_is_zero_percent():
    result = CompletionService.compute(None)
    assert result["supplied"] == 0
    assert result["total"] == 18
    assert result["percent"] == 0
    assert len(result["elements"]) == 18


def test_supplying_all_elements_reaches_100():
    admin = _admin()
    OrganizationService.update_profile(admin, {"org_name": "eHA"})
    elements = {e.value: {"content": "x"} for e in ComplianceElement}
    res = OrganizationService.update_profile(admin, {"elements": elements})
    assert res["data"]["compliance"]["percent"] == 100
    assert res["data"]["compliance"]["supplied"] == 18


def test_partial_supply_percentage():
    admin = _admin()
    OrganizationService.update_profile(admin, {"org_name": "eHA"})
    res = OrganizationService.update_profile(admin, {"elements": {"acronym": {"content": "eHA"}, "head_office_address": {"content": "Kano"}}})
    # 2 of 18 ≈ 11%
    assert res["data"]["compliance"]["supplied"] == 2
    assert res["data"]["compliance"]["percent"] == round(2 / 18 * 100)


def test_element_supplied_via_mov_only():
    admin = _admin()
    import uuid

    OrganizationService.update_profile(admin, {"org_name": "eHA"})
    mov = str(uuid.uuid4())
    res = OrganizationService.update_profile(admin, {"elements": {"governance_documents": {"content": None, "mov_media_ids": [mov]}}})
    gov = next(e for e in res["data"]["compliance"]["elements"] if e["key"] == "governance_documents")
    assert gov["supplied"] is True
    assert gov["mov_media_ids"] == [mov]
