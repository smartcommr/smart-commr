"""AuthService: refresh, me, and the password-reset flow (W-SYS-001)."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

from audit.services import AuditService
from identity.enums import Permission
from identity.services import AuthService

from .factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def test_refresh_service_rotates():
    user = UserFactory()
    token = RefreshToken.for_user(user)
    res = AuthService.refresh(str(token))
    assert res["success"] is True
    assert "access" in res["data"]
    assert "refresh" in res["data"]


def test_refresh_service_without_token():
    assert AuthService.refresh(None)["error_code"] == "UNAUTHORIZED"


def test_refresh_service_with_garbage():
    assert AuthService.refresh("not-a-token")["error_code"] == "INVALID_TOKEN"


def test_me_returns_user_and_permissions():
    user = user_with_permissions(Permission.VIEW_DASHBOARDS)
    res = AuthService.me(user)
    assert res["success"] is True
    assert res["data"]["user"]["email"] == user.email
    assert "view_dashboards" in res["data"]["permissions"]


def test_a_superuser_session_advertises_what_it_can_actually_do():
    """A role-less superuser used to be described to clients as powerless.

    `createsuperuser` attaches no role, so `get_effective_permissions` is empty
    while `authorize` waves every action through by bypass. `/auth/token` and
    `/auth/me` published the empty set, and clients believe that list: the
    Flutter app gates supervisor tools on it, and it is the answer anyone gets
    when they ask the API who may review a submission. On 2026-08-10 it sent an
    administrator looking for a review queue their own account could open.
    """
    admin = UserFactory(is_superuser=True, is_staff=True)
    assert admin.roles.count() == 0

    permissions = AuthService.me(admin)["data"]["permissions"]

    assert Permission.REVIEW_SUBMISSIONS in permissions
    assert Permission.MANAGE_USERS in permissions
    assert len(permissions) == len(Permission.values)


def test_an_ordinary_user_still_advertises_only_its_roles():
    # The bypass is the superuser's alone; nothing else may inherit it.
    plain = UserFactory()
    assert AuthService.me(plain)["data"]["permissions"] == []

    granted = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assert AuthService.me(granted)["data"]["permissions"] == ["view_dashboards"]


def test_the_bypass_audit_still_fires_for_a_superuser():
    # The advertised list is a description; it must not quietly become the gate,
    # or PERMISSION_BYPASS stops recording what a superuser did without a grant.
    from identity.services import authorize

    admin = UserFactory(is_superuser=True, is_staff=True)
    before = AuditService.count(verb="permission_bypass")

    assert authorize(admin, Permission.MANAGE_USERS)["data"]["bypass"] is True
    assert AuditService.count(verb="permission_bypass") == before + 1


def test_me_anonymous_is_unauthorized():
    assert AuthService.me(AnonymousUser())["error_code"] == "UNAUTHORIZED"


def test_password_reset_request_is_uniform_and_audited():
    UserFactory(email="r@test.local")
    res = AuthService.request_password_reset("r@test.local")
    assert res["success"] is True
    assert AuditService.exists(verb="password_reset_request")

    # Unknown email returns the same shape (anti-enumeration) and writes no row.
    before = AuditService.count(verb="password_reset_request")
    res2 = AuthService.request_password_reset("ghost@test.local")
    assert res2["success"] is True
    assert AuditService.count(verb="password_reset_request") == before


def test_password_reset_confirm_valid():
    user = UserFactory(email="r@test.local", password="OldPass!123")
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    res = AuthService.confirm_password_reset(uid, token, "BrandNew!456")
    assert res["success"] is True
    user.refresh_from_db()
    assert user.check_password("BrandNew!456")
    assert AuditService.exists(verb="password_reset_confirm", actor=user)


def test_password_reset_confirm_bad_uid():
    assert AuthService.confirm_password_reset("!!bad!!", "tok", "BrandNew!456")["error_code"] == "VALIDATION_ERROR"


def test_password_reset_confirm_bad_token():
    user = UserFactory()
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    assert AuthService.confirm_password_reset(uid, "wrong-token", "BrandNew!456")["error_code"] == "VALIDATION_ERROR"


def test_password_reset_confirm_weak_password():
    user = UserFactory()
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    assert AuthService.confirm_password_reset(uid, token, "123")["error_code"] == "VALIDATION_ERROR"
