"""Celery tasks for notifications — call services, never duplicate their logic."""

import logging
import smtplib

from celery import shared_task

from .services import NotificationService

logger = logging.getLogger(__name__)


@shared_task
def fan_out(event: str, payload: dict):
    """Turn one domain event into notification rows for the people it concerns."""
    try:
        return NotificationService.handle_event(event, payload)
    except Exception:  # noqa: BLE001 — a lost notice must never retry-storm the queue
        logger.exception("notification fan-out failed event=%s", event)
        return 0


@shared_task
def purge_read_notifications():
    """Nightly: read notifications older than 90 days are deleted."""
    return NotificationService.purge_read(days=90)


@shared_task(bind=True, autoretry_for=(smtplib.SMTPException, OSError), retry_backoff=60, retry_backoff_max=3600, retry_jitter=True, max_retries=6)
def send_notification_email(self, notification_id: str):
    """Email one immediate notification. A mail server that is down or slow is
    retried with backoff (about an hour in all); the row is stamped only once sent."""
    return NotificationService.send_immediate(notification_id)


@shared_task
def send_notification_digests():
    """The digest run (every NOTIFICATIONS_DIGEST_MINUTES, Celery beat)."""
    return NotificationService.send_digests()
