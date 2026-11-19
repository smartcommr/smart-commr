"""authorize() grant/deny by role bundle, superuser bypass, memoization (W-SYS-002)."""

import pytest
from django.contrib.auth.models import AnonymousUser

from audit.services import AuditService
from identity.enums import Permission
from identity.services import authorize, get_effective_permissions

from .factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def test_grants_when_role_has_permission():
    user = user_with_permissions(Permission.MANAGE_USERS)
    result = authorize(user, Permission.MANAGE_USERS)
    assert result["success"] is True
    assert result["data"]["bypass"] is False


def test_denies_without_permission():
    user = user_with_permissions(Permission.VIEW_DASHBOARDS)
    result = authorize(user, Permission.MANAGE_USERS)
    assert result["success"] is False
    assert result["error_code"] == "FORBIDDEN"


def test_anonymous_is_unauthorized():
    result = authorize(AnonymousUser(), Permission.MANAGE_USERS)
    assert result["error_code"] == "UNAUTHORIZED"


def test_inactive_user_is_unauthorized():
    user = user_with_permissions(Permission.MANAGE_USERS)
    user.is_active = False
    result = authorize(user, Permission.MANAGE_USERS)
    assert result["error_code"] == "UNAUTHORIZED"


def test_superuser_bypass_is_audited():
    su = UserFactory(is_superuser=True, is_staff=True)
    result = authorize(su, Permission.MANAGE_USERS)
    assert result["success"] is True
    assert result["data"]["bypass"] is True
    assert AuditService.exists(verb="permission_bypass", actor=su)


def test_effective_permissions_memoized_single_query(django_assert_num_queries):
    user = user_with_permissions(Permission.MANAGE_USERS, Permission.VIEW_DASHBOARDS)
    with django_assert_num_queries(1):
        first = get_effective_permissions(user)
        second = get_effective_permissions(user)
    assert first == second == {"manage_users", "view_dashboards"}
