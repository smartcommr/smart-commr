"""Celery tasks for ai_gateway — call services, never duplicate their logic."""

from celery import shared_task

from .services import AIGatewayService


@shared_task
def run_draft_job(job_id: str):
    """Call the local model off the request thread (SAD §7.3). CPU inference is
    minutes-per-draft on the reference hardware, so this never runs in a view."""
    AIGatewayService.run_draft_job(job_id)


@shared_task
def run_extract_job(job_id: str):
    """Preprocess a photographed sheet and transcribe it (Tier B, SAD §13). Same
    reason as above, more so: a VLM pass over a full-page image is the slowest thing
    the platform asks of a model."""
    AIGatewayService.run_extract_job(job_id)
