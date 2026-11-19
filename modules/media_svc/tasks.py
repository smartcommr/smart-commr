"""Celery tasks for media_svc — call services, never duplicate their logic."""

from celery import shared_task

from .services import process_image


@shared_task
def process_image_task(media_id: str):
    """EXIF-strip + thumbnail an uploaded image (delegates to the service core)."""
    return process_image(media_id)
