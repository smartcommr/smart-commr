"""Fixtures for the ai_gateway suite — every test drives a stubbed inference server."""

import pytest

from .factories import StubClient, StubVisionClient, sheet_image_bytes


@pytest.fixture(autouse=True)
def draft_runs_inline(monkeypatch):
    """Run drafting and extraction synchronously in tests.

    `_enqueue` hands the job to Celery and only falls back to running inline when no
    broker is reachable — so on a developer machine with redis up, the job would sit
    queued and every assertion about its outcome would depend on whether a worker
    happens to be running. Pinning the tasks inline makes the outcome deterministic;
    the enqueue-and-fallback wiring itself is covered in the reporting suite.
    """
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_draft_job, "delay", lambda job_id: AIGatewayService.run_draft_job(job_id))
    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))


@pytest.fixture
def stub_client(monkeypatch):
    """Substitute the whole client. Patching `build_client` rather than a transport
    keeps the seam at the one place production code resolves it, so a test cannot
    accidentally pass while real HTTP is still wired up.

    Both clients are stubbed together: `capabilities()` probes the vision tag too on
    Tier B, and a test that stubbed only the text client would open a real socket.
    """
    client = StubClient()
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: client)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: StubVisionClient())
    return client


@pytest.fixture
def stub_client_unavailable(monkeypatch):
    client = StubClient(available=False)
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: client)
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: StubVisionClient(available=False))
    return client


@pytest.fixture
def stub_vision_client(monkeypatch):
    """A stubbed VLM plus a stubbed object store: an extraction job reads its image
    through `media_svc`, and no test may depend on a running MinIO."""
    client = StubVisionClient()
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: client)
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes()))
    return client
