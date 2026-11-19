"""
Facts-grounded AI drafting end-to-end (SAD §7.3, FR-W-070 step 3, W-REP-003).

Two halves, and the second is the important one:

  * with the tier enabled, a draft lands watermarked with full provenance and the
    approval carries it (P-QA-7);
  * with the tier absent, the entire flow is unchanged — which is why the rest of
    the reporting suite runs at `AI_TIER=none` and is not touched by this phase.

Every test drives a stubbed inference server. The point of the numeric post-check
is that it does not trust the model, so the tests do not need a real one to prove
the guardrail holds — they need a model that misbehaves on demand, which a stub
does better.
"""

import pytest
from django.core.management import call_command
from django.test import override_settings

from ai_gateway.tests.factories import StubClient
from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FlagStatus, ReportState
from reporting.services import ReportService

from .field_helpers import approved_activity_report

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-07"}
SECTION = "summary_of_activities"


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    """The field activity reports the weekly rolls up arrive through the sync path,
    which validates against the published `rep05_activity` schema."""
    call_command("seed_form_schemas", verbosity=0)


@pytest.fixture
def tier_a():
    with override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b"):
        yield


@pytest.fixture
def model(monkeypatch):
    """The stubbed inference server. Tests set `.response` to whatever the case is
    about — grounded prose, an invented figure, a refusal."""
    client = StubClient(response="The team ran a community dialogue and reached 3 participants.")
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: client)
    return client


def _author():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _approver():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _project(user):
    """A week with one approved activity report: 3 participants, 2 female, 1 with a
    special need (phase 38 — the weekly rolls up activity reports)."""
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=WardFactory(), settlement_name="Unguwar Rimi")
    approved_activity_report(project, community, nd_female=2, d_male=1)
    return project


def _report(user, project):
    created = ReportService.create_report(user, "weekly", {"project": str(project.id), **PERIOD})
    assert created["success"], created
    return created["data"]["id"]


def _section(detail: dict, key: str = SECTION) -> dict:
    return next(section for section in detail["sections"] if section["key"] == key)


# --- graceful degradation (W-NFR-008, ADD-REP §1.1) ------------------------- #
def test_without_the_tier_drafting_is_refused_and_the_flow_is_unchanged():
    """`AI_TIER=none` — the default. The editor still opens, prose still starts
    empty, and the report can still be written and approved by hand."""
    author = _author()
    report_id = _report(author, _project(author))

    result = ReportService.draft_section(author, report_id, SECTION, template="weekly")

    assert result["success"] is False
    assert result["error_code"] == "SERVICE_UNAVAILABLE"

    detail = ReportService.get_report(author, report_id, template="weekly")["data"]
    assert _section(detail)["text"] == ""
    assert _section(detail)["ai_drafted"] is False
    assert detail["ai_drafted_sections"] == []


def test_a_blank_section_body_declares_the_provenance_fields_on_every_instance():
    """Present and empty whether or not the tier exists: an approved report is asked
    to account for what wrote it, and a missing key is a worse answer than `false`."""
    author = _author()
    detail = ReportService.get_report(author, _report(author, _project(author)), template="weekly")["data"]

    body = _section(detail)
    assert body["ai_drafted"] is False
    assert body["model_tag"] == ""
    assert body["prompt_version"] == ""
    assert body["facts_version"] == 0
    assert body["edited_after_draft"] is False


# --- a draft lands watermarked (FR-W-070 step 3) ---------------------------- #
def test_a_draft_lands_watermarked_with_full_provenance(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))

    result = ReportService.draft_section(author, report_id, SECTION, template="weekly")
    assert result["success"], result

    body = _section(result["data"])
    assert body["text"] == "The team ran a community dialogue and reached 3 participants."
    assert body["ai_drafted"] is True
    assert body["model_tag"] == "stub-model:7b"
    assert body["prompt_version"] == "weekly@v2/v1"
    assert body["facts_version"] == result["data"]["facts_version"]
    assert body["ai_job"]["status"] == "applied"


def test_only_the_facts_and_the_section_brief_reach_the_model(tier_a, model):
    """The guardrail, asserted at the calling surface as well as inside the gateway:
    what the reporting module hands over carries no submissions and no PII beyond
    what the facts document itself contains (the attendees' names are aggregated
    away by the facts builder, so they must not appear)."""
    author = _author()
    ReportService.draft_section(author, _report(author, _project(author)), SECTION, template="weekly")

    sent = model.last["prompt"]
    assert "Summary of activities" in sent  # the section brief
    assert '"total": 3' in sent  # the facts document
    for pii in ("Aisha Bello", "Hauwa Sani", "Musa Yusuf"):
        assert pii not in sent


def test_drafting_needs_facts_to_be_grounded_in(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))
    from reporting.enums import FactsState
    from reporting.models import ReportInstance

    ReportInstance.objects.filter(id=report_id).update(facts_state=FactsState.BUILDING, current_facts_version=0)

    result = ReportService.draft_section(author, report_id, SECTION, template="weekly")

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    assert model.calls == []


def test_an_unknown_section_is_refused(tier_a, model):
    author = _author()

    result = ReportService.draft_section(author, _report(author, _project(author)), "not-a-section", template="weekly")

    assert result["error_code"] == "VALIDATION_ERROR"


def test_an_approved_report_cannot_be_drafted_into(tier_a, model):
    author, approver = _author(), _approver()
    project = _project(author)
    report_id = _report(author, project)
    ReportService.submit_for_review(author, report_id, template="weekly")
    ReportService.approve(approver, report_id, template="weekly")

    result = ReportService.draft_section(author, report_id, SECTION, template="weekly")

    assert result["error_code"] == "INVALID_TRANSITION"


def test_drafting_is_permission_gated(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))

    result = ReportService.draft_section(user_with_permissions(), report_id, SECTION, template="weekly")

    assert result["error_code"] == "FORBIDDEN"


# --- the post-check is mechanical enforcement on machine prose (W-REP-003) --- #
def test_an_invented_numeral_in_a_draft_is_flagged_and_blocks_approval(tier_a, model):
    """The model does arithmetic it was told not to do — 3 participants become 300
    households. Nothing about the draft path trusts it: the same post-check that
    reads typed prose flags the numeral, and approval is refused until it is
    corrected or justified."""
    model.response = "The team visited 300 households and reached 3 participants."
    author, approver = _author(), _approver()
    project = _project(author)
    report_id = _report(author, project)

    drafted = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]

    flags = _section(drafted)["flags"]
    assert [flag["canonical"] for flag in flags] == ["300"]
    assert flags[0]["status"] == FlagStatus.OPEN
    assert drafted["open_flags"] == 1

    ReportService.submit_for_review(author, report_id, template="weekly")
    refused = ReportService.approve(approver, report_id, template="weekly")
    assert refused["success"] is False
    assert refused["error_code"] == "VALIDATION_ERROR"

    # Resolved either way the flag allows: correcting the prose clears it…
    fixed = ReportService.update_report(author, report_id, {"sections": {SECTION: {"text": "The team reached 3 participants."}}}, template="weekly")
    assert fixed["data"]["open_flags"] == 0
    assert ReportService.approve(approver, report_id, template="weekly")["success"] is True


def test_a_justified_override_also_unblocks_a_drafted_section(tier_a, model):
    model.response = "The team visited 300 households."
    author, approver = _author(), _approver()
    report_id = _report(author, _project(author))
    ReportService.draft_section(author, report_id, SECTION, template="weekly")

    justified = ReportService.justify_flag(author, report_id, SECTION, "300", "Counted from the LGA paper register.", template="weekly")

    assert justified["data"]["open_flags"] == 0
    ReportService.submit_for_review(author, report_id, template="weekly")
    assert ReportService.approve(approver, report_id, template="weekly")["success"] is True


# --- provenance survives editing and reaches the approval audit (P-QA-7) ---- #
def test_editing_a_draft_records_the_edit_without_erasing_the_draft(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))
    ReportService.draft_section(author, report_id, SECTION, template="weekly")

    edited = ReportService.update_report(author, report_id, {"sections": {SECTION: {"text": "Rewritten by a human."}}}, template="weekly")

    body = _section(edited["data"])
    assert body["ai_drafted"] is True  # a rewrite does not unmake the machine draft
    assert body["edited_after_draft"] is True
    assert body["model_tag"] == "stub-model:7b"


def test_approval_records_the_facts_prompt_model_and_approver(tier_a, model):
    author, approver = _author(), _approver()
    report_id = _report(author, _project(author))
    ReportService.draft_section(author, report_id, SECTION, template="weekly")
    ReportService.submit_for_review(author, report_id, template="weekly")

    approved = ReportService.approve(approver, report_id, template="weekly")["data"]

    assert approved["state"] == ReportState.APPROVED
    stamp = approved["approvals"][0]
    assert stamp["user"] == str(approver.pk)
    assert stamp["facts_version"] == approved["facts_version"]
    assert stamp["ai_drafted_sections"] == [
        {"section": SECTION, "model_tag": "stub-model:7b", "prompt_version": "weekly@v2/v1", "facts_version": approved["facts_version"], "edited_after_draft": False}
    ]

    events = AuditService.search(filters={"entity_type": "reporting.ReportInstance", "entity_id": str(report_id), "verb": "review"})["data"]["results"]
    recorded = next(event["metadata"] for event in events if event.get("metadata", {}).get("ai_drafted_sections"))
    assert recorded["ai_drafted_sections"][0]["model_tag"] == "stub-model:7b"
    assert recorded["facts_version"] == approved["facts_version"]


def test_a_report_nobody_drafted_records_no_ai_provenance(tier_a, model):
    """Enabling the tier does not put an AI claim on hand-written reports."""
    author, approver = _author(), _approver()
    report_id = _report(author, _project(author))
    ReportService.update_report(author, report_id, {"sections": {SECTION: {"text": "Written by hand."}}}, template="weekly")
    ReportService.submit_for_review(author, report_id, template="weekly")

    approved = ReportService.approve(approver, report_id, template="weekly")["data"]

    assert approved["approvals"][0]["ai_drafted_sections"] == []


# --- re-drafting after the facts move (FR-W-070 alternate flow) ------------- #
def test_a_redraft_after_regeneration_is_grounded_in_the_new_facts(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))
    first = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]
    assert _section(first)["facts_version"] == 1

    ReportService.regenerate_facts(author, report_id, template="weekly")
    redrafted = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]

    assert redrafted["facts_version"] == 2
    assert _section(redrafted)["facts_version"] == 2
    assert len(model.calls) == 2


def test_a_failed_draft_surfaces_its_reason_and_leaves_the_prose_alone(tier_a, monkeypatch):
    from ai_gateway.services import InferenceError

    monkeypatch.setattr("ai_gateway.services.build_client", lambda: StubClient(raises=InferenceError("Could not reach the inference server at http://ollama:11434")))
    author = _author()
    report_id = _report(author, _project(author))

    detail = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]

    body = _section(detail)
    assert body["ai_drafted"] is False
    assert body["text"] == ""
    assert body["ai_job"]["status"] == "failed"
    assert "Could not reach" in body["ai_job"]["error"]


# --- the polled path: a worker finishes long after the request returns ------ #
@pytest.fixture
def queued_only(monkeypatch):
    """Stop the job from running on enqueue, so the test can drive the real
    production sequence: request returns → worker runs later → editor polls."""
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(AIGatewayService, "_enqueue", staticmethod(lambda job: None))


def test_a_draft_a_worker_finishes_later_is_collected_by_the_poll(tier_a, model, queued_only):
    from ai_gateway.services import AIGatewayService

    author = _author()
    report_id = _report(author, _project(author))

    queued = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]
    assert _section(queued)["ai_job"]["status"] == "pending"
    assert _section(queued)["text"] == ""  # nothing lands until the model answers
    assert ReportService.collect_ai_drafts(author, report_id, template="weekly")["data"]["running"] == 1

    AIGatewayService.run_draft_job(_section(queued)["ai_job"]["id"], client=model)
    collected = ReportService.collect_ai_drafts(author, report_id, template="weekly")["data"]

    assert collected["changed"] == [SECTION]
    assert collected["running"] == 0
    body = _section(ReportService.get_report(author, report_id, template="weekly")["data"])
    assert body["ai_drafted"] is True
    assert body["text"] == model.response


def test_a_second_request_while_one_is_running_does_not_queue_another(tier_a, model, queued_only):
    author = _author()
    report_id = _report(author, _project(author))
    first = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]

    again = ReportService.draft_section(author, report_id, SECTION, template="weekly")

    assert again["success"] is True
    assert _section(again["data"])["ai_job"]["id"] == _section(first)["ai_job"]["id"]


def test_a_draft_that_lands_after_approval_is_discarded_not_applied(tier_a, model, queued_only):
    """An approved report is the official-pool artifact — a late draft does not get
    to rewrite it (W-REP-004). The job's provenance is kept either way."""
    from ai_gateway.services import AIGatewayService

    author, approver = _author(), _approver()
    report_id = _report(author, _project(author))
    queued = ReportService.draft_section(author, report_id, SECTION, template="weekly")["data"]
    ReportService.submit_for_review(author, report_id, template="weekly")
    ReportService.approve(approver, report_id, template="weekly")

    AIGatewayService.run_draft_job(_section(queued)["ai_job"]["id"], client=model)
    ReportService.collect_ai_drafts(author, report_id, template="weekly")

    body = _section(ReportService.get_report(author, report_id, template="weekly")["data"])
    assert body["text"] == ""
    assert body["ai_drafted"] is False
    assert body["ai_job"]["status"] == "discarded"


def test_collecting_reports_what_is_still_running(tier_a, model):
    author = _author()
    report_id = _report(author, _project(author))
    ReportService.draft_section(author, report_id, SECTION, template="weekly")

    collected = ReportService.collect_ai_drafts(author, report_id, template="weekly")["data"]

    # The inline stub already finished, so nothing is outstanding and a second poll
    # changes nothing — collection has to be idempotent, the editor polls it.
    assert collected["running"] == 0
    assert collected["changed"] == []
    assert [job["section"] for job in collected["jobs"]] == [SECTION]
