"""Device binding: JWT device claim enforced; device row bound lazily (architecture §9.1)."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from identity.services import AuthService
from identity.tests.factories import DEFAULT_PASSWORD, UserFactory, mobile_user
from syncapi.models import Device
from syncapi.services import SyncapiService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def test_login_embeds_device_claim():
    user = mobile_user()
    res = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-xyz")
    assert AccessToken(res["data"]["access"])["device_id"] == "dev-xyz"


def test_device_claim_survives_refresh_rotation():
    user = mobile_user()
    login = AuthService.login(user.email, DEFAULT_PASSWORD, device_id="dev-xyz")
    rotated = AuthService.refresh(login["data"]["refresh"])
    assert AccessToken(rotated["data"]["access"])["device_id"] == "dev-xyz"


def test_token_device_mismatch_forbidden():
    user = UserFactory()
    r = SyncapiService.push_batch(user, "dev-real", 1, [], token_device_id="dev-other")
    assert r["error_code"] == "FORBIDDEN"


def test_missing_device_claim_forbidden():
    user = UserFactory()
    r = SyncapiService.push_batch(user, "dev-real", 1, [], token_device_id=None)
    assert r["error_code"] == "FORBIDDEN"


def test_unauthenticated_rejected():
    r = SyncapiService.push_batch(AnonymousUser(), "dev-real", 1, [], token_device_id="dev-real")
    assert r["error_code"] == "UNAUTHORIZED"


def test_lazy_device_upsert_on_first_push():
    publish_tool()
    user = UserFactory()
    dev = "dev-G"
    assert not Device.objects.filter(device_id=dev).exists()

    SyncapiService.push_batch(user, dev, 1, [record(seq=1)], token_device_id=dev)
    device = Device.objects.get(device_id=dev)
    assert device.user_id == user.id
    assert device.last_seen_at is not None


def test_clock_skew_logged_on_device():
    publish_tool()
    user = UserFactory()
    dev = "dev-H"
    captured = timezone.now() - timedelta(hours=1)
    SyncapiService.push_batch(user, dev, 1, [record(seq=1, captured_at=captured)], token_device_id=dev)
    device = Device.objects.get(device_id=dev)
    assert device.last_clock_skew_seconds is not None and device.last_clock_skew_seconds > 0
