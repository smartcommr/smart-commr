"""Celery tasks for reporting — call services, never duplicate their logic."""

from celery import shared_task

from .services import ExportService, ReportService


@shared_task
def run_export_job(job_id: str):
    """Render a large tabular export in the background (W-SYS-031)."""
    ExportService.run_job_by_id(job_id)


@shared_task
def build_report_facts(report_id: str):
    """Assemble a report's facts document off the request thread (FR-W-070 step 1).
    The service writes progress onto the instance as each source completes, which
    is what the Studio's progress bar polls."""
    ReportService.run_facts_build(report_id)
