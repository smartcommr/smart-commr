"""Celery tasks for integration — call services, never duplicate their logic."""

from celery import shared_task

from .services import WebhookService


@shared_task
def deliver_webhook(delivery_id: str):
    """POST one outbound notification off the request thread.

    Retries are *not* Celery's `self.retry`: the delivery row is the retry ledger
    (attempts, next attempt, last response), so the service re-queues this task with
    the next backoff after recording the failure. That way a re-queue survives a
    worker restart and an operator can see exactly where a chain stands.
    """
    WebhookService.deliver(delivery_id)


@shared_task
def push_indicator_snapshot():
    """The daily CoMM-R indicator push (phase 58), fired by beat at
    `INDICATOR_PUSH_HOUR`. A no-op — not even computed — when nothing subscribes."""
    from .services import IndicatorPushService

    IndicatorPushService.run_scheduled()
