"""Super admin: exempt from every RBAC restriction (phase 53)."""

import pytest

from identity.enums import SUPER_ADMIN_ROLE_NAME, Permission
from identity.models import Role, UserRole
from identity.services import advertised_permissions, authorize, can_see_project, is_super_admin, visible_project_ids
from identity.tests.factories import UserFactory, assign_to_project, make_super_admin, user_with_permissions

pytestmark = [pytest.mark.django_db, pytest.mark.project_scoped]


def _role_holder():
    return make_super_admin()


def test_a_superuser_and_a_super_admin_role_holder_are_both_super_admins():
    assert is_super_admin(UserFactory(is_superuser=True))
    assert is_super_admin(_role_holder())
    assert not is_super_admin(user_with_permissions(Permission.MANAGE_USERS))


def test_a_role_with_the_same_name_that_is_not_the_system_role_does_not_count():
    # Only the seeded system role grants the exemption; is_system cannot be set from the SPA.
    user = UserFactory()
    role = Role.objects.filter(name=SUPER_ADMIN_ROLE_NAME).first()
    if role:
        role.is_system = False
        role.save()
    else:
        role = Role.objects.create(name=SUPER_ADMIN_ROLE_NAME, is_system=False)
    UserRole.objects.create(user=user, role=role)
    assert not is_super_admin(user)


def test_an_inactive_superuser_is_not_exempt():
    assert not is_super_admin(UserFactory(is_superuser=True, is_active=False))


def test_a_role_holder_carries_every_permission_without_an_audited_bypass():
    user = _role_holder()
    assert advertised_permissions(user) == sorted(Permission.values)
    result = authorize(user, Permission.MANAGE_PAYMENTS)
    # bypass=False: granted through the role, so nothing is recorded as a bypass.
    assert result["success"] and result["data"]["bypass"] is False


def test_a_superuser_without_the_role_still_bypasses_on_the_record():
    result = authorize(UserFactory(is_superuser=True), Permission.MANAGE_PAYMENTS)
    assert result["data"]["bypass"] is True


def test_visible_projects():
    import uuid

    assert visible_project_ids(UserFactory(is_superuser=True)) is None
    assert visible_project_ids(_role_holder()) is None
    assert visible_project_ids(UserFactory()) == set()

    user = UserFactory()
    pid = assign_to_project(user)
    assert visible_project_ids(user) == {pid}
    assert can_see_project(user, pid)
    assert not can_see_project(user, uuid.uuid4())
    assert can_see_project(_role_holder(), uuid.uuid4())
