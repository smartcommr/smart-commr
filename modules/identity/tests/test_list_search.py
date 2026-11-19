"""List search (phase 52): every word in some field, plus the users list's filters."""

import pytest

from common.search import matches
from identity.enums import Permission
from identity.tests.factories import RoleFactory, UserFactory, assign_to_project, user_with_permissions
from identity.models import UserRole
from identity.services import RoleService, UserService

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_USERS, Permission.MANAGE_ROLES, email="admin@test.local")


def _emails(result):
    return sorted(u["email"] for u in result["data"])


def test_every_word_must_match_some_field():
    admin = _admin()
    UserFactory(first_name="Amina", last_name="Yusuf", email="amina@test.local")
    UserFactory(first_name="Amina", last_name="Bello", email="ab@test.local")
    assert _emails(UserService.list_users(admin, {"search": "amina yusuf"})) == ["amina@test.local"]
    assert _emails(UserService.list_users(admin, {"search": "AMINA"})) == ["ab@test.local", "amina@test.local"]
    assert _emails(UserService.list_users(admin, {"search": "ab@test"})) == ["ab@test.local"]


def test_users_filter_by_role_status_and_project():
    admin = _admin()
    role = RoleFactory(name="Field officer", permissions=[])
    officer = UserFactory(email="officer@test.local")
    UserRole.objects.create(user=officer, role=role)
    UserFactory(email="off@test.local", is_active=False)
    project = assign_to_project(officer)

    assert _emails(UserService.list_users(admin, {"role": str(role.id)})) == ["officer@test.local"]
    assert "off@test.local" in _emails(UserService.list_users(admin, {"status": "inactive"}))
    assert "off@test.local" not in _emails(UserService.list_users(admin, {"status": "active"}))
    assert _emails(UserService.list_users(admin, {"project": str(project)})) == ["officer@test.local"]


def test_roles_search():
    admin = _admin()
    RoleFactory(name="Finance officer", permissions=[])
    names = [r["name"] for r in RoleService.list_roles(admin, {"search": "finance"})["data"]]
    assert names == ["Finance officer"]


def test_in_memory_matches_is_the_same_rule():
    assert matches("kano rimi", "Unguwar Rimi", "Kano")
    assert not matches("kano dala", "Unguwar Rimi", "Kano")
    assert matches("", "anything")
