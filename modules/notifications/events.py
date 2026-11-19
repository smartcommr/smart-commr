"""
The subscriptions (phase 56). Wired once from `NotificationsConfig.ready()`.

A handler does no work inline: it runs inside the publisher's transaction, so it
only schedules the fan-out for *after* that transaction commits. A rolled-back
approval therefore notifies nobody, and a slow recipient lookup never holds up a
reviewer's click or a device's sync batch.
"""

import logging

from django.db import transaction

from common import events

logger = logging.getLogger(__name__)

EVENTS = (
    "submission.received",
    "submission.reviewed",
    "report.submitted",
    "report.gate_signed",
    "report.approved",
    "report.comment_added",
)


def _enqueue(event: str):
    def handler(payload: dict) -> None:
        from .tasks import fan_out

        data = dict(payload or {})
        transaction.on_commit(lambda: fan_out.delay(event, data))

    handler.__name__ = f"notify_{event.replace('.', '_')}"
    return handler


#: Built once so `register()` is idempotent (`events.subscribe` de-dupes on identity).
_HANDLERS = {event: _enqueue(event) for event in EVENTS}


def register() -> None:
    for event, handler in _HANDLERS.items():
        events.subscribe(event, handler)
