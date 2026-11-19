"""
Where the layering is repaid: `integration` subscribes to the approval events that
lower modules publish (`common.events`), so `workflow`, `reporting` and `monitoring`
never learn that outbound webhooks exist.

Wired once from `IntegrationConfig.ready()`. Each handler does the minimum —
`WebhookService.dispatch` writes delivery rows and queues the HTTP call — because it
runs inside the approving service's transaction, and an approval must never wait on,
or be undone by, somebody else's endpoint.
"""

import logging

from common import events

from .enums import SCHEDULED_EVENTS, WebhookEvent

logger = logging.getLogger(__name__)


def _dispatch(event: str):
    def handler(payload: dict) -> None:
        from .services import WebhookService

        delivered = WebhookService.dispatch(event, payload)
        if delivered:
            logger.info("queued %s webhook deliveries for %s", len(delivered), event)

    handler.__name__ = f"dispatch_{event.replace('.', '_')}"
    return handler


#: Built once at import so `register()` is idempotent — `events.subscribe` de-dupes
#: on identity, and a fresh closure per call would subscribe the same work twice.
_HANDLERS = {event: _dispatch(event) for event in WebhookEvent.values if event not in SCHEDULED_EVENTS}


def register() -> None:
    """Subscribe one dispatcher per event in the registry (idempotent)."""
    for event, handler in _HANDLERS.items():
        events.subscribe(event, handler)
