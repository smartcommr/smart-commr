"""Edit and delete guards for geo, registries and option lists (W-SYS-011/012/014; phase 54)."""

import pytest
from django.utils import timezone

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, user_with_permissions
from refdata.models import LGA, HealthFacility, OptionList, ReferenceDeletion, State, Ward
from refdata.services import GeoService, OptionListService, RegistryService, reference_count, reference_delta

from .factories import HealthFacilityFactory, LGAFactory, OptionListFactory, RegulatoryAuthorityFactory, WardFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_geo_rename_keeps_code_and_rejects_a_code_change():
    admin, ward = _admin(), WardFactory(code="WD-KEEP")
    res = GeoService.update_node(admin, Ward, ward.id, {"name_en": "Renamed", "name_ha": "Sabon suna", "sort_order": 3})
    assert res["success"] is True
    ward.refresh_from_db()
    assert (ward.name_en, ward.name_ha, ward.sort_order, ward.code) == ("Renamed", "Sabon suna", 3, "WD-KEEP")

    refused = GeoService.update_node(admin, Ward, ward.id, {"code": "WD-NEW"})
    assert refused["error_code"] == "VALIDATION_ERROR"
    # Sending the unchanged code (a full form) is not a change.
    assert GeoService.update_node(admin, Ward, ward.id, {"code": "WD-KEEP", "name_en": "Again"})["success"] is True


def test_registry_rejects_a_code_change():
    admin, ra = _admin(), RegulatoryAuthorityFactory(code="RA-1")
    assert RegistryService.update_entry(admin, "regulatory-authorities", ra.id, {"code": "RA-2"})["error_code"] == "VALIDATION_ERROR"


def test_a_geo_scope_assignment_pins_the_ward():
    admin, ward = _admin(), WardFactory()
    assign_geo_scope(UserFactory(), ward_id=ward.id)
    assert reference_count(ward) == 1
    assert GeoService.delete_node(admin, Ward, ward.id)["error_code"] == "VALIDATION_ERROR"
    assert Ward.objects.filter(id=ward.id).exists()


def test_the_database_is_the_backstop_for_an_unknown_reference():
    """A PROTECT FK no checker counts yields the in-use refusal, not a 500."""
    admin = _admin()
    lga = LGAFactory()
    HealthFacilityFactory(lga=lga)
    from refdata import services

    # Hide the intra-refdata child count so only the FK can stop the delete.
    original = services._CHILD_ACCESSORS["LGA"]
    services._CHILD_ACCESSORS["LGA"] = []
    try:
        res = GeoService.delete_node(admin, LGA, lga.id)
    finally:
        services._CHILD_ACCESSORS["LGA"] = original
    assert res["error_code"] == "VALIDATION_ERROR"
    assert "deactivate" in res["message"]
    assert LGA.objects.filter(id=lga.id).exists()
    assert not ReferenceDeletion.objects.exists()


def test_health_facility_lga_can_be_set_changed_and_cleared():
    admin, lga, other = _admin(), LGAFactory(), LGAFactory()
    created = RegistryService.create_entry(admin, "health-facilities", {"name_en": "PHC Rurum", "facility_type": "PHC", "lga_id": str(lga.id)})
    assert created["success"] is True
    hf = HealthFacility.objects.get(id=created["data"]["id"])
    assert hf.lga_id == lga.id

    assert RegistryService.update_entry(admin, "health-facilities", hf.id, {"lga_id": str(other.id)})["success"] is True
    hf.refresh_from_db()
    assert hf.lga_id == other.id

    assert RegistryService.update_entry(admin, "health-facilities", hf.id, {"lga_id": ""})["success"] is True
    hf.refresh_from_db()
    assert hf.lga_id is None

    assert RegistryService.update_entry(admin, "health-facilities", hf.id, {"lga_id": "not-a-uuid"})["error_code"] == "VALIDATION_ERROR"


def test_a_hard_delete_reaches_a_current_device():
    """The delete moves the sync high-water and rides as a tombstone (M-SYS-011)."""
    admin = _admin()
    ward = WardFactory()
    reader = UserFactory()
    before = reference_delta(reader)["data"]
    since = timezone.datetime.fromisoformat(before["high_water"])
    assert reference_delta(reader, since)["data"]["changed"] is False

    assert GeoService.delete_node(admin, Ward, ward.id)["success"] is True
    after = reference_delta(reader, since)["data"]
    assert after["changed"] is True
    assert {"kind": "ward", "id": str(ward.id)} in after["tombstones"]
    assert not any(i["kind"] == "ward" and i["id"] == str(ward.id) for i in after["items"])


def test_option_list_edit_and_delete():
    admin = _admin()
    ol = OptionListFactory(code="my_list")
    res = OptionListService.update_list(admin, ol.id, {"name": "Renamed", "description": "Why", "allows_other_text": True})
    assert res["success"] is True
    assert res["data"]["code"] == "my_list"

    assert OptionListService.delete_list(admin, ol.id)["success"] is True
    assert not OptionList.objects.filter(id=ol.id).exists()
    assert ReferenceDeletion.objects.filter(kind="option_list", entity_id=ol.id).exists()


def test_edit_and_delete_require_the_permission():
    plain, ward = UserFactory(), WardFactory()
    assert GeoService.update_node(plain, Ward, ward.id, {"name_en": "X"})["error_code"] == "FORBIDDEN"
    assert GeoService.delete_node(plain, Ward, ward.id)["error_code"] == "FORBIDDEN"
    assert GeoService.delete_node(_admin(), State, LGAFactory().state_id)["error_code"] == "VALIDATION_ERROR"
