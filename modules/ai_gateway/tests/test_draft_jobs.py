"""AIDraftJob lifecycle: provenance pinning, failure handling, the NONE escape."""

import pytest
from django.test import override_settings

from ai_gateway.client import InferenceError
from ai_gateway.enums import DraftStatus
from ai_gateway.models import AIDraftJob
from ai_gateway.services import AIGatewayService
from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions

from .factories import StubClient

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def tier_a():
    """Every test in this file runs on an instance with Tier A enabled."""
    with override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b"):
        yield


SUBJECT = "01930000-0000-7000-8000-000000000001"
SPEC = {"key": "successes", "label": "Successes", "help_text": "What went well."}
FACTS = {"achieved": {"households_visited": 42}}


def _draft(user, **overrides):
    return AIGatewayService.draft_section(
        user,
        permission=Permission.MANAGE_REPORTS,
        subject_id=SUBJECT,
        report_template="weekly",
        section_spec=SPEC,
        facts_document=FACTS,
        facts_version=3,
        **overrides,
    )


@pytest.fixture
def author():
    return user_with_permissions(Permission.MANAGE_REPORTS)


def test_a_queued_job_pins_its_provenance_at_request_time(author, stub_client):
    job = AIDraftJob.objects.get(id=_draft(author)["data"]["id"])

    assert job.model_tag == "stub-model:7b"
    assert job.prompt_version == "weekly@v2/v1"
    assert job.facts_version == 3
    assert job.section == "successes"
    assert job.status == DraftStatus.DONE  # ran inline: no broker in tests


def test_the_stored_payload_is_what_was_sent(author, stub_client):
    """The row records the literal prompt, so `prompt_version` can never drift from
    the text it names — and the guardrail is checkable against the database."""
    job = AIDraftJob.objects.get(id=_draft(author)["data"]["id"])

    assert stub_client.last["system"] == job.system_prompt
    assert stub_client.last["prompt"] == job.prompt


def test_a_finished_job_carries_the_drafted_text(author, stub_client):
    stub_client.response = "The team reached 42 households."

    assert _draft(author)["data"]["draft_text"] == "The team reached 42 households."


def test_the_model_answering_NONE_lands_as_an_empty_draft(author, stub_client):
    """Guardrail rule 3 — omit absent topics. "NONE" is the model's way of saying
    the facts support nothing here, and the honest result is no prose, not the word
    NONE dropped into a donor report."""
    stub_client.response = "none"

    result = _draft(author)

    assert result["data"]["status"] == DraftStatus.DONE
    assert result["data"]["draft_text"] == ""


def test_an_unreachable_server_fails_the_job_rather_than_raising(author, monkeypatch):
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: StubClient(raises=InferenceError("Could not reach the inference server")))

    result = _draft(author)
    job = AIDraftJob.objects.get(subject_id=SUBJECT)

    # The request itself succeeds — the job was queued — and the failure is a
    # recorded state the Studio shows, not an exception lost in a worker log.
    assert result["success"] is True
    assert job.status == DraftStatus.FAILED
    assert "Could not reach" in job.error
    assert job.finished_at is not None


def test_an_unexpected_exception_also_fails_closed(author, monkeypatch):
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: StubClient(raises=ValueError("boom")))

    _draft(author)

    assert AIDraftJob.objects.get(subject_id=SUBJECT).status == DraftStatus.FAILED


def test_a_finished_job_is_not_re_run(author, stub_client):
    job_id = _draft(author)["data"]["id"]

    AIGatewayService.run_draft_job(job_id, client=stub_client)

    assert len(stub_client.calls) == 1


def test_the_request_is_audited_with_its_provenance(author, stub_client):
    job_id = _draft(author)["data"]["id"]

    events = AuditService.search(filters={"entity_type": "ai_gateway.AIDraftJob", "entity_id": job_id})["data"]["results"]

    assert len(events) == 1
    assert events[0]["metadata"]["model_tag"] == "stub-model:7b"
    assert events[0]["metadata"]["prompt_version"] == "weekly@v2/v1"
    assert events[0]["metadata"]["facts_version"] == 3


def test_jobs_are_fetched_by_id_for_the_calling_surface(author, stub_client):
    job_id = _draft(author)["data"]["id"]

    fetched = AIGatewayService.jobs(author, permission=Permission.MANAGE_REPORTS, job_ids=[job_id])

    assert [job["id"] for job in fetched["data"]["jobs"]] == [job_id]


def test_fetching_jobs_is_permission_gated(stub_client):
    assert AIGatewayService.jobs(user_with_permissions(), permission=Permission.MANAGE_REPORTS, job_ids=[])["error_code"] == "FORBIDDEN"
