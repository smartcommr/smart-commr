"""UserService permission gating + CRUD (W-SYS-002)."""

import uuid

import pytest

from identity.enums import Permission
from identity.models import User
from identity.services import UserService

from .factories import DEFAULT_PASSWORD, RoleFactory, UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def test_create_user_without_permission_is_forbidden():
    nobody = UserFactory()
    res = UserService.create_user(nobody, {"email": "x@test.local", "password": "Wh0leNewPass!"})
    assert res["success"] is False
    assert res["error_code"] == "FORBIDDEN"


def test_create_user_happy_path():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    res = UserService.create_user(admin, {"email": "new@test.local", "password": "Wh0leNewPass!", "first_name": "New", "role_ids": []})
    assert res["success"] is True
    assert res["http_status"] == 201
    assert User.objects.filter(email="new@test.local").exists()


def test_deactivate_is_soft():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory(email="target@test.local")
    res = UserService.deactivate_user(admin, target.id)
    assert res["success"] is True
    target.refresh_from_db()
    assert target.is_active is False
    assert User.objects.filter(id=target.id).exists()  # not hard-deleted


def test_no_permission_endpoint_returns_403(api_client):
    UserFactory(email="n@test.local", password=DEFAULT_PASSWORD)
    r = api_client.post("/api/v1/auth/token", {"email": "n@test.local", "password": DEFAULT_PASSWORD}, format="json")
    api_client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["data"]["access"])
    r2 = api_client.get("/api/v1/identity/users")
    assert r2.status_code == 403
    assert r2.data["error_code"] == "FORBIDDEN"


def test_list_and_get_user():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory()
    listing = UserService.list_users(admin)
    assert listing["success"] is True
    assert any(u["id"] == str(target.id) for u in listing["data"])
    assert UserService.get_user(admin, target.id)["success"] is True


def test_get_user_not_found():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    assert UserService.get_user(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_create_user_rejects_duplicate_email():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    UserFactory(email="dup@test.local")
    res = UserService.create_user(admin, {"email": "dup@test.local", "password": "Wh0leNewPass!"})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_create_user_rejects_weak_password():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    res = UserService.create_user(admin, {"email": "weak@test.local", "password": "123"})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_update_user_changes_fields_and_roles():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory()
    role = RoleFactory(permissions=["view_dashboards"])
    res = UserService.update_user(admin, target.id, {"first_name": "Renamed", "role_ids": [role.id]})
    assert res["success"] is True
    target.refresh_from_db()
    assert target.first_name == "Renamed"
    assert target.roles.filter(id=role.id).exists()


def test_update_user_not_found():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    assert UserService.update_user(admin, uuid.uuid4(), {"first_name": "X"})["error_code"] == "NOT_FOUND"


def test_cannot_deactivate_self():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    res = UserService.deactivate_user(admin, admin.id)
    assert res["error_code"] == "VALIDATION_ERROR"


def test_unlock_not_found():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    assert UserService.unlock_user(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"


# --------------------------------------------------------------------------- #
# Reactivate + delete (archive)
#
# Deactivating a user used to be a one-way door in the UI: an inactive row offered
# no actions at all. The backend could always take `is_active: True`, so the gap
# was only ever the missing affordance — these pin the round trip so the two states
# stay symmetrical.
# --------------------------------------------------------------------------- #
def test_a_deactivated_user_can_be_reactivated():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory(is_active=False)

    res = UserService.update_user(admin, target.id, {"is_active": True})

    assert res["success"] is True
    target.refresh_from_db()
    assert target.is_active is True


def test_archive_hides_the_user_but_keeps_the_row():
    """"Delete" for the administrator; not a row deletion, because `created_by` FKs and
    the append-only audit trail both point at this row (W-SYS-041)."""
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory(email="gone@test.local")

    res = UserService.archive_user(admin, target.id)

    assert res["success"] is True
    target.refresh_from_db()
    assert target.archived_at is not None
    # is_active too, so every existing gate (login, refresh) refuses it without
    # needing to know this field exists.
    assert target.is_active is False
    assert User.objects.filter(id=target.id).exists()

    listed = UserService.list_users(admin)["data"]
    assert "gone@test.local" not in [u["email"] for u in listed]


def test_an_archived_user_cannot_be_reactivated_through_the_back_door():
    """Otherwise a deleted account could be revived by id while staying invisible."""
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory()
    UserService.archive_user(admin, target.id)

    res = UserService.update_user(admin, target.id, {"is_active": True})

    assert res["error_code"] == "VALIDATION_ERROR"
    target.refresh_from_db()
    assert target.is_active is False


def test_archiving_twice_is_refused():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory()
    UserService.archive_user(admin, target.id)
    assert UserService.archive_user(admin, target.id)["error_code"] == "VALIDATION_ERROR"


def test_cannot_archive_self():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    assert UserService.archive_user(admin, admin.id)["error_code"] == "VALIDATION_ERROR"


def test_archive_requires_manage_users():
    nobody = UserFactory()
    target = UserFactory()
    assert UserService.archive_user(nobody, target.id)["error_code"] == "FORBIDDEN"


def test_archive_not_found():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    assert UserService.archive_user(admin, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_archiving_leaves_the_audit_trail_resolvable():
    """The whole reason the row survives: the actor of past events must still resolve.

    Read through `AuditService.search` rather than `audit.models` — a module's
    services are its public interface and `make lint-imports` enforces it (W-BE-001),
    tests included.
    """
    from audit.services import AuditService

    admin = user_with_permissions(Permission.MANAGE_USERS)
    target = UserFactory(email="author@test.local")
    AuditService.record(actor=target, verb="create", entity_type="projects.Project", entity_id=uuid.uuid4())

    UserService.archive_user(admin, target.id)

    events = AuditService.search(filters={"actor": target.id})["data"]["results"]
    assert [e["actor_email"] for e in events if e["entity_type"] == "projects.Project"] == ["author@test.local"]
