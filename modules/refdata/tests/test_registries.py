"""Flat registry CRUD + guarded delete/deactivate (W-SYS-010)."""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from refdata.services import RegistryService

from .factories import RegulatoryAuthorityFactory

pytestmark = pytest.mark.django_db

KIND = "regulatory-authorities"


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_list_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    assert RegistryService.list_entries(AnonymousUser(), KIND)["error_code"] == "UNAUTHORIZED"


def test_unknown_registry_is_not_found():
    admin = _admin()
    assert RegistryService.list_entries(admin, "nope")["error_code"] == "NOT_FOUND"


def test_create_update_deactivate_delete_cycle():
    admin = _admin()
    created = RegistryService.create_entry(admin, KIND, {"name_en": "Test Authority", "code": "TA1", "acronym": "TA"})
    assert created["success"] is True and created["http_status"] == 201
    entry_id = created["data"]["id"]

    updated = RegistryService.update_entry(admin, KIND, entry_id, {"name_en": "Renamed"})
    assert updated["data"]["name_en"] == "Renamed"

    deactivated = RegistryService.set_active(admin, KIND, entry_id, False)
    assert deactivated["data"]["active"] is False

    deleted = RegistryService.delete_entry(admin, KIND, entry_id)
    assert deleted["success"] is True


def test_create_requires_permission():
    assert RegistryService.create_entry(UserFactory(), KIND, {"name_en": "X"})["error_code"] == "FORBIDDEN"


def test_update_missing_entry_is_not_found():
    admin = _admin()
    assert RegistryService.update_entry(admin, KIND, uuid.uuid4(), {"name_en": "X"})["error_code"] == "NOT_FOUND"


def test_system_authority_cannot_be_deleted():
    admin = _admin()
    authority = RegulatoryAuthorityFactory(is_system=True)
    assert RegistryService.delete_entry(admin, KIND, authority.id)["error_code"] == "FORBIDDEN"


def test_entry_created_without_a_code_gets_one_derived():
    """`code` is required on the model — a blank one used to persist silently (W-SYS-012)."""
    admin = _admin()
    res = RegistryService.create_entry(admin, KIND, {"name_en": "Corporate Affairs Commission"})
    assert res["data"]["code"] == "CORPORATE-AFFAIRS-COMMISSION"


def test_derived_registry_codes_do_not_collide():
    admin = _admin()
    first = RegistryService.create_entry(admin, KIND, {"name_en": "Same Name"})["data"]["code"]
    second = RegistryService.create_entry(admin, KIND, {"name_en": "Same Name"})["data"]["code"]
    assert (first, second) == ("SAME-NAME", "SAME-NAME-2")
