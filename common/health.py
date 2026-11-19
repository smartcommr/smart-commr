"""
`/healthz` — the aggregate readiness probe (SAD §8.3).

One endpoint, unauthenticated, that answers the only question an operator or an
uptime monitor actually has: *can this instance do its job right now?* That means
the database it writes to, the broker its workers pull from, and the object store
its media lives in — checked, not assumed.

Deliberately unauthenticated and deliberately terse: it reports which dependency is
down, never why, and never a version or a hostname. A health endpoint is reachable
from anywhere the app is, so it must not become a reconnaissance surface.

Returns 200 when every *required* dependency answers, 503 otherwise. The optional AI
tier is reported but never fails the probe — `AI_TIER=none` is a supported
configuration (P-ADR-006), and an inference sidecar being down does not make an
instance unhealthy.
"""

import logging

from django.conf import settings
from django.http import JsonResponse

logger = logging.getLogger(__name__)


def _database() -> bool:
    from django.db import connection

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True
    except Exception:  # noqa: BLE001 — any failure is "not ready"
        logger.warning("healthz: database unreachable", exc_info=True)
        return False


def _cache() -> bool:
    from django.core.cache import cache

    try:
        cache.set("healthz", "1", 10)
        return cache.get("healthz") == "1"
    except Exception:  # noqa: BLE001
        logger.warning("healthz: cache/redis unreachable", exc_info=True)
        return False


def _storage() -> bool:
    try:
        from media_svc.services import storage_ready

        return storage_ready()
    except Exception:  # noqa: BLE001
        logger.warning("healthz: object storage unreachable", exc_info=True)
        return False


def healthz(request):
    checks = {"database": _database(), "cache": _cache(), "storage": _storage()}
    ready = all(checks.values())

    if settings.AI_TIER != "none":
        try:
            from ai_gateway.services import AIGatewayService

            # Reported, never required: the tier is an enhancement, not a dependency.
            #
            # `reachable`, not `available` — the envelope has never carried the latter,
            # so this read `None` and reported the tier down on every instance that had
            # it up. On Tier B the vision half must answer too: a reviewer's paper route
            # fails inside a worker if the VLM is not loaded, and a probe that says
            # otherwise is worse than no probe.
            envelope = AIGatewayService.capabilities(None).get("data", {})
            live = bool(envelope.get("reachable"))
            if envelope.get("vision"):
                live = live and bool(envelope.get("vision_reachable"))
            checks["ai"] = live
        except Exception:  # noqa: BLE001
            checks["ai"] = False

    return JsonResponse({"status": "ok" if ready else "degraded", "checks": checks}, status=200 if ready else 503)
