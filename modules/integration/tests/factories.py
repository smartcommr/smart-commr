"""Test helpers for the integration seam."""

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from integration.enums import TokenScope
from integration.services import TokenService, WebhookService

#: Every permission a fully-scoped token's principal needs. Handed out in one lump
#: for the happy-path tests; the isolation tests deliberately issue narrower ones.
ALL_READ_PERMISSIONS = (
    Permission.REVIEW_SUBMISSIONS,
    Permission.MANAGE_REPORTS,
    Permission.APPROVE_REPORTS,
    Permission.VIEW_DASHBOARDS,
    Permission.MANAGE_FORMS,
    # Not behind any scope — the tests build their own fixture data (DIP days,
    # communities) through the ordinary services rather than the ORM.
    Permission.EDIT_COMMUNITY_MAPPING,
    Permission.MANAGE_MONITORING,
)


def integration_admin(**kwargs):
    """Somebody who may issue tokens — and, so the happy path is one user, also
    holds the permissions behind every scope."""
    return user_with_permissions(Permission.MANAGE_INTEGRATIONS, *ALL_READ_PERMISSIONS, **kwargs)


def issue_token(admin, scopes=None, *, principal=None, name="Middleware") -> tuple:
    """(plaintext, token_dict) for a token with the given scopes."""
    result = TokenService.issue(
        admin,
        {"name": name, "scopes": list(scopes or TokenScope.values), "principal": str(principal.id) if principal else None},
    )
    assert result["success"], result["message"]
    return result["data"]["token"], result["data"]


def register_webhook(admin, events, *, url="https://middleware.test/hooks") -> tuple:
    """(secret, webhook_dict) for an active webhook subscribed to `events`."""
    result = WebhookService.create(admin, {"name": "Middleware", "url": url, "events": list(events)})
    assert result["success"], result["message"]
    return result["data"]["secret"], result["data"]


class RecordingEndpoint:
    """A stand-in for the consumer's HTTP endpoint.

    Records every request `WebhookService.deliver` makes and answers with a queue of
    statuses, so a test can say "fail twice, then succeed" without a socket.
    """

    def __init__(self, statuses=(200,)):
        self.statuses = list(statuses)
        self.requests: list = []

    def __call__(self, request, timeout=None):  # urlopen(request, timeout=…)
        self.requests.append(
            {
                "url": request.full_url,
                "body": request.data,
                "headers": {k.lower(): v for k, v in request.headers.items()},
            }
        )
        status = self.statuses.pop(0) if self.statuses else 200
        if isinstance(status, Exception):
            raise status
        return _Response(status)


class _Response:
    def __init__(self, status):
        self.status = status

    def read(self, size=None):
        return b'{"ok":true}'

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def stub_webhook_delivery(monkeypatch, endpoint=None) -> RecordingEndpoint:
    """Run deliveries inline against a fake endpoint: no broker, no network.

    `apply_async` is patched rather than `delay` because the service schedules with a
    countdown — and the countdown is dropped here on purpose, so a retry test does
    not have to wait 30 seconds of wall clock to prove the backoff was recorded.
    """
    endpoint = endpoint or RecordingEndpoint()
    from integration import services as integration_services
    from integration import tasks

    monkeypatch.setattr(tasks.deliver_webhook, "apply_async", lambda args=None, countdown=0, **kw: integration_services.WebhookService.deliver(args[0]))
    monkeypatch.setattr(integration_services.urllib.request, "urlopen", endpoint)
    return endpoint
