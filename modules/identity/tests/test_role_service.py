"""RoleService gating + system-role guards (W-SYS-002, W-SYS-004)."""

import uuid

import pytest

from identity.enums import Permission
from identity.models import Role
from identity.services import RoleService

from .factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def test_list_roles_requires_permission():
    nobody = UserFactory()
    res = RoleService.list_roles(nobody)
    assert res["error_code"] == "FORBIDDEN"


def test_system_role_cannot_be_deleted():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    donor = Role.objects.get(name="Donor / Observer")
    res = RoleService.delete_role(admin, donor.id)
    assert res["error_code"] == "FORBIDDEN"


def test_system_role_cannot_be_renamed():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    donor = Role.objects.get(name="Donor / Observer")
    res = RoleService.update_role(admin, donor.id, {"name": "Renamed"})
    assert res["error_code"] == "FORBIDDEN"


def test_donor_role_cannot_gain_pii():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    donor = Role.objects.get(name="Donor / Observer")
    res = RoleService.update_role(admin, donor.id, {"permissions": ["view_dashboards", "view_pii"]})
    assert res["error_code"] == "FORBIDDEN"


def test_create_and_delete_custom_role():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    created = RoleService.create_role(admin, {"name": "Analyst", "permissions": ["view_dashboards"]})
    assert created["success"] is True
    deleted = RoleService.delete_role(admin, created["data"]["id"])
    assert deleted["success"] is True


def test_create_role_rejects_unknown_permission_code():
    # Services trust the serializer for code validation; construct a role directly
    # to prove the model-level validator also rejects unknown codes.
    role = Role(name="Bad", permissions=["not_a_real_code"])
    with pytest.raises(Exception):
        role.full_clean()


def test_list_and_get_role():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    listing = RoleService.list_roles(admin)
    assert listing["success"] is True
    assert len(listing["data"]) >= 5  # the seeded system roles
    donor = Role.objects.get(name="Donor / Observer")
    assert RoleService.get_role(admin, donor.id)["success"] is True


def test_get_role_not_found():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    assert RoleService.get_role(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_create_role_rejects_duplicate_name():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    RoleService.create_role(admin, {"name": "Analyst", "permissions": []})
    dup = RoleService.create_role(admin, {"name": "Analyst", "permissions": []})
    assert dup["error_code"] == "VALIDATION_ERROR"


def test_update_custom_role_permissions():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    created = RoleService.create_role(admin, {"name": "Analyst", "permissions": ["view_dashboards"]})
    updated = RoleService.update_role(admin, created["data"]["id"], {"description": "Updated", "permissions": ["view_dashboards", "review_submissions"]})
    assert updated["success"] is True
    assert set(updated["data"]["permissions"]) == {"view_dashboards", "review_submissions"}


def test_update_role_not_found():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    assert RoleService.update_role(admin, uuid.uuid4(), {"description": "x"})["error_code"] == "NOT_FOUND"


def test_delete_role_not_found():
    admin = user_with_permissions(Permission.MANAGE_ROLES)
    assert RoleService.delete_role(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_permission_catalogue_lists_all_codes():
    user = UserFactory()
    res = RoleService.permission_catalogue(user)
    assert res["success"] is True
    codes = {row["code"] for row in res["data"]}
    assert {"manage_users", "view_pii", "view_dashboards"}.issubset(codes)
