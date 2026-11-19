"""Celery tasks for syncapi — call services, never duplicate their logic."""

from celery import shared_task

from .services import SyncapiService


@shared_task
def purge_expired_sync_batches_task():
    """Drop cached batch responses past their 7-day replay window (architecture §7.1)."""
    return SyncapiService.purge_expired_batches()
