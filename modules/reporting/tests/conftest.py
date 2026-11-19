"""Fixtures shared by the reporting test suite."""

import pytest


@pytest.fixture(autouse=True)
def facts_build_runs_inline(monkeypatch):
    """Run the facts build synchronously in tests.

    `ReportService` hands the build to Celery (FR-W-070 step 1) and only falls back
    to an inline build when no broker is reachable — which would make a report's
    facts version depend on whether the developer happens to have redis and a
    worker running. Pinning the task to run inline keeps every assertion about
    version numbers deterministic; the enqueue-and-fallback wiring itself is
    exercised by `test_facts_build_falls_back_to_inline_without_a_broker`.
    """
    from reporting import tasks
    from reporting.services import ReportService

    monkeypatch.setattr(tasks.build_report_facts, "delay", lambda report_id: ReportService.run_facts_build(report_id))


@pytest.fixture(autouse=True)
def ai_draft_runs_inline(monkeypatch):
    """Same reasoning for AI drafting (phase 22): the gateway hands the job to
    Celery, so without this a drafted section's outcome would depend on whether a
    worker is up. Every test drafts against a stub — CI never needs a model."""
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_draft_job, "delay", lambda job_id: AIGatewayService.run_draft_job(job_id))
