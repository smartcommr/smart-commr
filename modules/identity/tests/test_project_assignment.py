"""
Project assignment and the handset login gate (W-SYS-024, W-SYS-025).

The gate is the whole point of the feature, so these tests pin both halves of
it: that a mobile session without an assignment is refused, and that the *same
account* on the web is untouched. Web behaviour was an explicit decision, not an
oversight — see the phase-26 decisions log.
"""

import uuid

import pytest

from audit.services import AuditService, AuditVerb
from identity.enums import Permission
from identity.models import ProjectAssignment
from identity.services import AuthService, UserService, assigned_project_ids, has_project_assignment
from identity.tests.factories import DEFAULT_PASSWORD, UserFactory, assign_to_project, user_with_permissions

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_USERS)


# --------------------------------------------------------------------------- #
# The login gate (W-SYS-025)
# --------------------------------------------------------------------------- #
def test_handset_login_without_an_assignment_is_refused():
    user = UserFactory()
    res = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")
    assert res["success"] is False
    assert res["error_code"] == "NO_PROJECT_ASSIGNED"
    # The message has to tell a field worker what to do about it — they cannot
    # fix this themselves, and "unauthorized" would send them to reset a password
    # that is perfectly correct.
    assert "supervisor" in res["message"]


def test_the_same_account_signs_in_on_the_web():
    """Mobile-only, by decision: web login and the web project list are unchanged."""
    user = UserFactory()
    assert AuthService.login(user.email, DEFAULT_PASSWORD)["success"] is True


def test_handset_login_succeeds_once_assigned():
    user = UserFactory()
    assign_to_project(user)
    res = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")
    assert res["success"] is True
    assert len(res["data"]["assigned_projects"]) == 1


def test_a_superuser_is_not_exempt_from_the_handset_gate():
    """The authorize() bypass answers "may they"; this answers "which project"."""
    root = UserFactory(is_superuser=True, is_staff=True)
    assert AuthService.login(root.email, DEFAULT_PASSWORD, device_id="dev-1")["error_code"] == "NO_PROJECT_ASSIGNED"
    assert AuthService.login(root.email, DEFAULT_PASSWORD)["success"] is True


def test_the_refusal_is_audited():
    user = UserFactory()
    AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")

    events = AuditService.search(filters={"actor": user.id, "verb": AuditVerb.LOGIN_FAILED})["data"]["results"]
    assert events[0]["metadata"]["reason"] == "no_project_assignment"


def test_withdrawing_the_last_assignment_ends_the_handset_session_at_the_next_refresh():
    """Otherwise a stood-down worker keeps capturing for the refresh lifetime."""
    user = UserFactory()
    assign_to_project(user)
    login = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")
    assert AuthService.refresh(login["data"]["refresh"])["success"] is True

    ProjectAssignment.objects.filter(user=user).delete()
    login2 = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")
    assert login2["error_code"] == "NO_PROJECT_ASSIGNED"


def test_a_web_session_refresh_is_unaffected_by_assignment():
    user = UserFactory()
    login = AuthService.login(user.email, DEFAULT_PASSWORD)  # no device_id
    assert AuthService.refresh(login["data"]["refresh"])["success"] is True


# --------------------------------------------------------------------------- #
# Assignment administration (W-SYS-024)
# --------------------------------------------------------------------------- #
def test_setting_assignments_requires_manage_users():
    res = UserService.set_project_assignments(UserFactory(), UserFactory().id, [uuid.uuid4()])
    assert res["error_code"] == "FORBIDDEN"


def test_set_assignments_replaces_and_audits():
    admin = _admin()
    user = UserFactory()
    first, second = uuid.uuid4(), uuid.uuid4()

    UserService.set_project_assignments(admin, user.id, [first])
    assert assigned_project_ids(user) == {first}

    # Replace-in-place, mirroring how update_user handles role_ids.
    UserService.set_project_assignments(admin, user.id, [second])
    assert assigned_project_ids(user) == {second}

    events = AuditService.search(filters={"verb": AuditVerb.UPDATE, "entity_id": str(user.id)})["data"]["results"]
    assert events[0]["metadata"]["action"] == "set_project_assignments"


def test_clearing_assignments_is_allowed_and_stands_the_user_down():
    admin = _admin()
    user = UserFactory()
    assign_to_project(user)

    assert UserService.set_project_assignments(admin, user.id, [])["success"] is True
    assert assigned_project_ids(user) == set()
    assert AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-1")["error_code"] == "NO_PROJECT_ASSIGNED"


def test_assignment_is_idempotent():
    admin = _admin()
    user = UserFactory()
    pid = uuid.uuid4()
    UserService.set_project_assignments(admin, user.id, [pid])
    UserService.set_project_assignments(admin, user.id, [pid, pid])
    assert ProjectAssignment.objects.filter(user=user).count() == 1


def test_has_project_assignment_answers_membership():
    user = UserFactory()
    pid = assign_to_project(user)
    assert has_project_assignment(user, pid) is True
    assert has_project_assignment(user, uuid.uuid4()) is False
    assert has_project_assignment(user, None) is False


def test_an_inactive_user_holds_no_assignments():
    """Fail closed: everything downstream reads an empty set as "no access"."""
    user = UserFactory(is_active=False)
    assign_to_project(user)
    assert assigned_project_ids(user) == set()
