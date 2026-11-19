"""
In-process domain-event bus — the one seam that lets a **lower** module tell a
**higher** one that something happened, without importing it (W-BE-001).

`integration` is the topmost layer: it may import `workflow`, `reporting` and
`monitoring` services, and they may not import it. But outbound webhooks are
triggered by exactly those modules' approvals (`submission.approved`,
`report.approved`, `tally.approved`). Rather than invert the layering, the
approving service *publishes* a named event into this bus and the integration
module *subscribes* to it in its `AppConfig.ready()`. The publisher knows a
string and a dict; it never learns who is listening or whether anyone is.

The same idiom as `workflow.register_materializer` / `refdata.register_reference_checker`:
a registry the owning phase populates, kept in `common/` because both sides need it.

Two guarantees the callers depend on:

  * **publish() never raises.** A subscriber that blows up is logged and skipped —
    a failing webhook endpoint must never roll back the approval that triggered it
    (phase 24 acceptance).
  * **Delivery is synchronous but the work is not.** Subscribers are expected to
    enqueue, not to do I/O; the webhook subscriber writes delivery rows and hands
    the HTTP call to Celery.
"""

import logging
from collections import defaultdict
from typing import Callable

logger = logging.getLogger(__name__)

_SUBSCRIBERS: dict[str, list[Callable[[dict], None]]] = defaultdict(list)


def subscribe(event: str, fn: Callable[[dict], None]) -> None:
    """Register `fn` for `event`. Idempotent — re-registering the same callable
    (an app re-import under the test runner) does not double-deliver."""
    if fn not in _SUBSCRIBERS[event]:
        _SUBSCRIBERS[event].append(fn)


def unsubscribe(event: str, fn: Callable[[dict], None]) -> None:
    """Drop a subscription (tests; hot-reload)."""
    if fn in _SUBSCRIBERS[event]:
        _SUBSCRIBERS[event].remove(fn)


def subscribers(event: str) -> list:
    """The callables currently registered for `event` (introspection/tests)."""
    return list(_SUBSCRIBERS.get(event, []))


def publish(event: str, payload: dict) -> None:
    """Fan `payload` out to every subscriber of `event`, swallowing their failures."""
    for fn in list(_SUBSCRIBERS.get(event, [])):
        try:
            fn(payload)
        except Exception:  # noqa: BLE001 — a subscriber must never break its publisher
            logger.exception("event subscriber failed event=%s subscriber=%s", event, getattr(fn, "__name__", fn))
