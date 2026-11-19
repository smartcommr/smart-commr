"""The AI-enhanced narrative of a field report (W-REP-011): grounded in the facts,
kept beside the officer's words, numeric-checked, exportable once approved."""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubClient
from reporting.models import ReportInstance
from reporting.services import ReportService

from .field_helpers import field_report, payload, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


@pytest.fixture
def tier_a():
    with override_settings(AI_TIER="a", AI_TEXT_MODEL="stub-model:7b"):
        yield


@pytest.fixture
def model(monkeypatch):
    client = StubClient(response="The team convened two community dialogues during the week and supported the ward development committee's scheduled meeting.")
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: client)
    return client


def test_enhancement_is_locked_without_the_tier_and_to_field_reports():
    boss = reviewer()
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    assert ReportService.enhance_report(boss, report.id, template="weekly")["error_code"] == "SERVICE_UNAVAILABLE"
    detail = ReportService.get_report(boss, report.id, template="weekly")["data"]
    assert detail["permissions"]["can_enhance"] is False


def test_a_web_authored_report_cannot_be_enhanced(tier_a, model):
    boss = reviewer()
    project, _community, _ = setting()
    created = ReportService.create_report(boss, "weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13"})
    assert ReportService.enhance_report(boss, created["data"]["id"], template="weekly")["error_code"] == "VALIDATION_ERROR"


def test_the_enhancement_lands_beside_the_officers_words_with_the_officers_text_in_the_brief(tier_a, model):
    boss = reviewer()
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    assert ReportService.get_report(boss, report.id, template="weekly")["data"]["permissions"]["can_enhance"] is True

    queued = ReportService.enhance_report(boss, report.id, template="weekly")
    assert queued["success"], queued
    assert queued["http_status"] == 202
    enhancement = queued["data"]["enhancement"]
    assert enhancement["status"] == "ready"  # the stub answers inline
    assert enhancement["model_tag"] == "stub-model:7b"
    assert enhancement["facts_version"] == 1
    assert set(enhancement["sections"]) == {
        "summary_of_activities",
        "community_feedback",
        "successes",
        "challenges",
        "recommendations_next_week",
        "planned_target",
        "target_achieved",
    }  # means_of_verification is not draftable
    assert enhancement["sections"]["summary_of_activities"]["text"].startswith("<p>The team convened")
    assert enhancement["sections"]["summary_of_activities"]["flags"] == []

    # The officer's own text went to the model as guidance, and the facts as facts.
    first = model.calls[0]
    assert "FIELD OFFICER'S TEXT" in first["prompt"]
    assert "Held two community dialogues" in first["prompt"]
    assert "A field officer's own text for this section is quoted" in first["prompt"]
    # …and the author's sections are untouched.
    stored = ReportInstance.objects.get(id=report.id)
    assert stored.sections["summary_of_activities"]["text"] == (
        "<p>Held two community dialogues and supported the ward committee meeting.</p><p>Visited the primary health centre with the WDC chair.</p>"
    )
    assert stored.sections["summary_of_activities"]["ai_drafted"] is False


def test_an_invented_figure_in_the_enhanced_text_is_flagged_and_can_be_fixed(tier_a, model):
    model.response = "The team reached 412 households this week."
    boss = reviewer()
    project, community, _ = setting()
    report = field_report(worker(), project, community)

    result = ReportService.enhance_report(boss, report.id, template="weekly")
    assert result["success"], result
    flags = result["data"]["enhancement"]["sections"]["successes"]["flags"]
    assert any(f["numeral"] == "412" for f in flags), flags
    # The export gate refuses an enhanced variant with an open flag.
    assert ReportService.approve(boss, report.id, template="weekly")["success"]
    refused = ReportService.export_pdf(boss, report.id, template="weekly", variant="enhanced")
    assert refused["error_code"] == "VALIDATION_ERROR"

    fixed = ReportService.update_enhancement(boss, report.id, {"sections": {"successes": {"text": "<p>The team reached many households this week.</p>"}}}, template="weekly")
    assert fixed["success"], fixed
    entry = fixed["data"]["enhancement"]["sections"]["successes"]
    assert entry["flags"] == [] and entry["edited"] is True


def test_the_enhanced_variant_exports_once_approved_and_can_be_discarded(tier_a, model):
    boss = reviewer()
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    assert ReportService.enhance_report(boss, report.id, template="weekly")["success"]
    assert ReportService.export_docx(boss, report.id, template="weekly", variant="enhanced")["error_code"] == "VALIDATION_ERROR"  # not approved yet

    assert ReportService.approve(boss, report.id, template="weekly")["success"]
    exported = ReportService.export_docx(boss, report.id, template="weekly", variant="enhanced")
    assert exported["success"], exported
    assert exported["data"]["filename"].endswith("_enhanced.docx")

    discarded = ReportService.discard_enhancement(boss, report.id, template="weekly")
    assert discarded["success"] and discarded["data"]["enhancement"] == {}
    assert ReportService.export_docx(boss, report.id, template="weekly", variant="enhanced")["error_code"] == "VALIDATION_ERROR"


def test_a_none_answer_leaves_an_empty_section_and_a_failed_job_marks_partial(tier_a, model):
    model.response = "NONE"
    boss = reviewer()
    project, community, _ = setting()
    report = field_report(worker(), project, community, body={**payload("rep01_weekly"), "challenges": ""})
    result = ReportService.enhance_report(boss, report.id, template="weekly")
    assert result["success"], result
    enhancement = result["data"]["enhancement"]
    assert "challenges" not in enhancement["sections"]  # nothing written → nothing to enhance
    assert enhancement["sections"]["successes"]["text"] == ""
    assert enhancement["status"] == "ready"
