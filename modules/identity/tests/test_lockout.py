"""Account lockout after repeated failures + admin/cooldown unlock (W-SYS-001)."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.utils import timezone

from audit.services import AuditService
from identity.enums import Permission
from identity.models import User
from identity.services import AuthService, UserService

from .factories import UserFactory, user_with_permissions

pytestmark = pytest.mark.django_db


def test_lockout_after_max_attempts():
    UserFactory(email="v@test.local", password="Correct!Pass9")
    for _ in range(settings.LOGIN_MAX_FAILED_ATTEMPTS):
        res = AuthService.login("v@test.local", "wrong-password", ip="1.1.1.1")
        assert res["error_code"] == "INVALID_CREDENTIALS"

    user = User.objects.get(email="v@test.local")
    assert user.locked_until is not None
    assert user.failed_login_attempts >= settings.LOGIN_MAX_FAILED_ATTEMPTS
    assert AuditService.exists(verb="lockout", actor=user)

    # Correct password is still refused while locked.
    res = AuthService.login("v@test.local", "Correct!Pass9")
    assert res["error_code"] == "ACCOUNT_LOCKED"


def test_cooldown_expiry_allows_login_and_resets_counter():
    UserFactory(email="v@test.local", password="Correct!Pass9")
    user = User.objects.get(email="v@test.local")
    user.failed_login_attempts = settings.LOGIN_MAX_FAILED_ATTEMPTS
    user.locked_until = timezone.now() - timedelta(seconds=1)  # cooldown already elapsed
    user.save()

    res = AuthService.login("v@test.local", "Correct!Pass9")
    assert res["success"] is True
    user.refresh_from_db()
    assert user.failed_login_attempts == 0
    assert user.locked_until is None


def test_admin_unlock_clears_state_and_audits():
    admin = user_with_permissions(Permission.MANAGE_USERS)
    UserFactory(email="v@test.local", password="x")
    user = User.objects.get(email="v@test.local")
    user.failed_login_attempts = settings.LOGIN_MAX_FAILED_ATTEMPTS
    user.locked_until = timezone.now() + timedelta(minutes=30)
    user.save()

    res = UserService.unlock_user(admin, user.id)
    assert res["success"] is True
    user.refresh_from_db()
    assert user.locked_until is None
    assert user.failed_login_attempts == 0
    assert AuditService.exists(verb="unlock", actor=admin)


def test_unknown_email_matches_bad_password_shape():
    res = AuthService.login("ghost@test.local", "whatever")
    assert res["error_code"] == "INVALID_CREDENTIALS"
