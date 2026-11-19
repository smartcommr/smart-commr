"""Fixtures for the integration suite."""

import pytest


@pytest.fixture
def reporting_inline(monkeypatch):
    """Build report facts synchronously.

    Same reasoning as `reporting/tests/conftest.py`: the Studio hands the build to
    Celery, so without this a facts version would depend on whether the developer
    happens to have a worker running. The public surface asserts on facts versions,
    so it needs the same determinism.
    """
    from reporting import tasks
    from reporting.services import ReportService

    monkeypatch.setattr(tasks.build_report_facts, "delay", lambda report_id: ReportService.run_facts_build(report_id))
