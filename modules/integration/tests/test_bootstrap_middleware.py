"""Phase 58: `bootstrap_middleware` wires the bundled middleware, and re-running it is safe."""

import io

import pytest
from django.core.management import CommandError, call_command

from identity.tests.factories import UserFactory
from integration.enums import WebhookEvent
from integration.models import IntegrationToken, Webhook
from integration.services import MIDDLEWARE_NAME, MiddlewareBootstrapService

from .factories import integration_admin

pytestmark = pytest.mark.django_db

URL = "http://dhis2-middleware.commr.internal:8000/hooks/commr"
SECRET = "s" * 40


def test_bootstrap_is_idempotent_and_preshares_the_secret(monkeypatch):
    admin = integration_admin()
    first = MiddlewareBootstrapService.bootstrap(admin, url=URL, secret=SECRET)
    assert first["success"] and first["data"]["webhook_created"] and first["data"]["token"]
    assert first["data"]["secret"] is None  # pre-shared, so not printed

    again = MiddlewareBootstrapService.bootstrap(admin, url=URL, secret=SECRET)
    assert again["success"] and not again["data"]["webhook_created"] and again["data"]["token"] is None
    assert Webhook.objects.count() == 1 and IntegrationToken.objects.filter(name=MIDDLEWARE_NAME, active=True).count() == 1
    webhook = Webhook.objects.get()
    assert webhook.secret == SECRET and set(webhook.events) >= {WebhookEvent.INDICATORS_SNAPSHOT, WebhookEvent.SUBMISSION_APPROVED}

    rotated = MiddlewareBootstrapService.bootstrap(admin, url=URL, rotate_token=True)
    assert rotated["data"]["token"] and IntegrationToken.objects.filter(name=MIDDLEWARE_NAME, active=True).count() == 1


def test_bootstrap_validates_and_is_gated():
    admin = integration_admin()
    assert MiddlewareBootstrapService.bootstrap(UserFactory(), url=URL)["error_code"] == "FORBIDDEN"
    assert MiddlewareBootstrapService.bootstrap(admin, url="")["error_code"] == "VALIDATION_ERROR"
    assert MiddlewareBootstrapService.bootstrap(admin, url=URL, secret="short")["error_code"] == "VALIDATION_ERROR"
    generated = MiddlewareBootstrapService.bootstrap(admin, url=URL)
    assert generated["data"]["secret"]


def test_the_command_prints_the_credentials_once(monkeypatch):
    UserFactory(is_superuser=True, email="root@test.local")
    monkeypatch.delenv("DHIS2_MIDDLEWARE_WEBHOOK_SECRET", raising=False)
    out = io.StringIO()
    call_command("bootstrap_middleware", url=URL, stdout=out)
    assert "created" in out.getvalue() and "commr_" in out.getvalue() and "Signing secret" in out.getvalue()
    out = io.StringIO()
    call_command("bootstrap_middleware", url=URL, stdout=out)
    assert "updated" in out.getvalue() and "already has an active token" in out.getvalue()
    with pytest.raises(CommandError):
        call_command("bootstrap_middleware", url=URL, email="nobody@test.local")
