"""Security hardening (W-NFR-003): CSP header + auth rate limiting."""

import pytest
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_csp_header_is_set_on_responses():
    res = APIClient().get("/api/v1/auth/me")  # 401, but the header middleware still runs
    assert res.has_header("Content-Security-Policy")
    policy = res["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
def test_login_endpoint_is_rate_limited():
    cache.clear()  # throttle state lives in the cache
    client = APIClient()
    payload = {"email": "nobody@test.local", "password": "wrong-password"}
    statuses = [client.post("/api/v1/auth/token", payload, format="json").status_code for _ in range(11)]
    # Default rate is 10/min → the 11th request in the window is throttled.
    assert statuses.count(429) >= 1
    assert statuses[-1] == 429


def test_theme_guard_hash_matches_the_shipped_script():
    """The CSP allows exactly one inline script — keep the hash honest (W-NFR-003).

    `frontend/index.html` runs a tiny guard before the bundle so a dark-theme
    instance does not flash white on load. `script-src` permits it by hash rather
    than by `unsafe-inline`, which means the hash and the script must agree: edit one
    without the other and the guard is silently blocked in production while
    everything still *looks* fine in dev, where Vite serves the page without Django's
    header. That is precisely how phase 25's first e2e run found it disabled.
    """
    import base64
    import hashlib
    import re
    from pathlib import Path

    from django.conf import settings

    index = Path(settings.BASE_DIR) / "frontend" / "index.html"
    inline = [body for _, body in re.findall(r"<script([^>]*)>(.+?)</script>", index.read_text(), re.S) if body.strip()]
    assert len(inline) == 1, f"Expected exactly one inline script in the SPA shell, found {len(inline)}. Add its hash to the CSP or bundle it."

    digest = base64.b64encode(hashlib.sha256(inline[0].encode()).digest()).decode()
    assert f"sha256-{digest}" == settings.THEME_GUARD_SCRIPT_HASH, "frontend/index.html's inline script changed — update THEME_GUARD_SCRIPT_HASH in config/settings/base.py to match."
    assert settings.THEME_GUARD_SCRIPT_HASH in settings.CONTENT_SECURITY_POLICY
    assert "unsafe-inline" not in settings.CONTENT_SECURITY_POLICY.split("style-src")[0], "script-src must never allow unsafe-inline."


# --- Readiness probe (SAD §8.3) -------------------------------------------- #
def test_healthz_reports_each_dependency_and_needs_no_authentication():
    """The probe an uptime monitor and the deploy runbook both call.

    Unauthenticated on purpose — it has to work from a load balancer — which is also
    why it must stay terse: dependency names and a boolean, never a version, a
    hostname, or an error string that describes the inside of the instance.
    """
    res = APIClient().get("/healthz")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) >= {"database", "cache", "storage"}
    assert all(isinstance(value, bool) for value in body["checks"].values())
    # No reconnaissance surface.
    assert not any(key in body for key in ("version", "hostname", "settings", "debug"))


def test_healthz_answers_503_when_a_required_dependency_is_down(monkeypatch):
    """A degraded instance must fail the probe, or the load balancer keeps sending
    it traffic it cannot serve."""
    from common import health

    monkeypatch.setattr(health, "_storage", lambda: False)

    res = APIClient().get("/healthz")

    assert res.status_code == 503
    assert res.json()["status"] == "degraded"
    assert res.json()["checks"]["storage"] is False


def test_healthz_stays_ok_when_the_optional_ai_tier_is_unreachable(settings, monkeypatch):
    """`AI_TIER=none` is a supported configuration (P-ADR-006) and a sleeping
    inference sidecar is not an outage — the tier is reported, never required."""
    from common import health

    settings.AI_TIER = "a"
    monkeypatch.setattr(health, "_storage", lambda: True)

    res = APIClient().get("/healthz")

    assert res.status_code == 200
    assert res.json()["checks"]["ai"] is False  # no Ollama in the test environment


def test_healthz_reports_the_ai_tier_up_when_the_runtime_is_answering(settings, monkeypatch):
    """The probe read `available`, a key the capability envelope has never had, so it
    reported the tier down on every instance that had it up — visible only to whoever
    went looking for why a working runtime showed as dead."""
    from common import health

    settings.AI_TIER = "b"
    monkeypatch.setattr(health, "_storage", lambda: True)
    monkeypatch.setattr(
        "ai_gateway.services.AIGatewayService.capabilities",
        staticmethod(lambda requester=None: {"data": {"reachable": True, "vision": True, "vision_reachable": True}}),
    )

    assert APIClient().get("/healthz").json()["checks"]["ai"] is True


def test_healthz_reports_the_ai_tier_down_when_only_the_vision_half_is_missing(settings, monkeypatch):
    """Tier B with no VLM loaded is not a working tier: the paper route would fail
    inside a worker minutes after the probe said it was fine."""
    from common import health

    settings.AI_TIER = "b"
    monkeypatch.setattr(health, "_storage", lambda: True)
    monkeypatch.setattr(
        "ai_gateway.services.AIGatewayService.capabilities",
        staticmethod(lambda requester=None: {"data": {"reachable": True, "vision": True, "vision_reachable": False}}),
    )

    assert APIClient().get("/healthz").json()["checks"]["ai"] is False


def test_healthz_is_exempt_from_the_https_redirect():
    """An edge's health probe is a *synthetic* request, not forwarded traffic.

    It carries only the headers the edge was told to add, so it arrives without
    `X-Forwarded-Proto` and Django cannot tell it is behind TLS. With
    `SECURE_SSL_REDIRECT` on — the production default — the probe therefore got a
    **301**, the edge (which wants 2xx) concluded its only upstream was down, and
    every real request became a 503 while the application was perfectly healthy.
    Observed on a live deployment; `SECURE_REDIRECT_EXEMPT` is why it cannot recur.

    The redirect itself must stay on for everything else, which is the second half of
    what this pins.
    """
    with override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^healthz$"]):
        probe = APIClient().get("/healthz")
        ordinary = APIClient().get("/api/v1/auth/me")

    assert probe.status_code == 200, "the readiness probe must answer, not redirect"
    assert ordinary.status_code in (301, 302), "every other path must still be redirected to https"


def test_production_settings_actually_carry_the_exemption():
    """The test above proves the mechanism; this proves prod is configured to use it."""
    import config.settings.prod as prod

    assert any("healthz" in pattern for pattern in getattr(prod, "SECURE_REDIRECT_EXEMPT", [])), "config/settings/prod.py must exempt /healthz from SECURE_SSL_REDIRECT"
