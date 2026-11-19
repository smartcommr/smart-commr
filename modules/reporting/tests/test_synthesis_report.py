"""The Project Synthesis Report (W-REP-011, FR-W-075): a digest of approved field
reports as facts, drafted with AI section by section — or all at once."""

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubClient
from reporting.enums import ReportSource
from reporting.facts import SynthesisFactsBuilder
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
    client = StubClient(response="Across Unguwar Rimi the team held two dialogues and the committee met.")
    monkeypatch.setattr("ai_gateway.services.build_client", lambda: client)
    return client


def _approved_field_reports(boss):
    project, community, _ = setting()
    user = worker()
    weekly = field_report(user, project, community, body={**payload("rep01_weekly"), "period": {"start": "2026-08-24", "end": "2026-08-30"}})
    monthly = field_report(user, project, community, tool_code="rep02_monthly")
    pending = field_report(user, project, community, body={**payload("rep01_weekly"), "period": {"start": "2026-08-31", "end": "2026-09-06"}})
    assert ReportService.approve(boss, weekly.id, template="weekly")["success"]
    assert ReportService.approve(boss, monthly.id, template="monthly")["success"]
    return project, community, weekly, monthly, pending


def test_the_synthesis_template_is_locked_without_the_tier():
    boss = reviewer()
    project, _community, _ = setting()
    result = ReportService.create_report(boss, "project_synthesis", {"project": str(project.id), "period_start": "2026-08-01", "period_end": "2026-08-31"})
    assert result["success"] is False and result["error_code"] == "SERVICE_UNAVAILABLE"
    gallery = {c["template"]: c for c in ReportService.templates(boss)["data"]}
    assert gallery["project_synthesis"]["available"] is False


def test_the_digest_holds_only_approved_field_reports_in_scope_attributed_by_community(tier_a):
    boss = reviewer()
    project, community, weekly, monthly, pending = _approved_field_reports(boss)

    document = SynthesisFactsBuilder.build(boss, project_id=str(project.id), period_start="2026-08-01", period_end="2026-09-30", scope={"templates": ["weekly", "monthly"]})
    ids = {r["id"] for r in document["reports"]}
    assert ids == {str(weekly.id), str(monthly.id)}
    assert str(pending.id) not in ids
    assert document["sources"] == {"report_count": 2, "reports_matched": 2, "reports_omitted": 0, "by_template": {"weekly": 1, "monthly": 1}}
    entry = next(r for r in document["reports"] if r["id"] == str(weekly.id))
    assert entry["community"] == "Unguwar Rimi" and entry["submitted_by"] == "Amina Yusuf"
    assert entry["period_start"] == "2026-08-24"
    assert entry["sections"]["successes"].startswith("Traditional leader endorsed")
    assert "<p>" not in entry["sections"]["successes"]
    assert document["meta"]["approved_only"] is True
    assert document["meta"]["notes"] == []

    narrowed = SynthesisFactsBuilder.build(boss, project_id=str(project.id), period_start="2026-08-01", period_end="2026-09-30", scope={"templates": ["monthly"]})
    assert [r["template"] for r in narrowed["reports"]] == ["monthly"]


def test_the_digest_budget_omits_reports_and_says_so(tier_a, settings):
    settings.SYNTHESIS_MAX_REPORTS = 1
    settings.SYNTHESIS_SECTION_CHARS = 20
    boss = reviewer()
    project, *_ = _approved_field_reports(boss)

    document = SynthesisFactsBuilder.build(boss, project_id=str(project.id), period_start="2026-08-01", period_end="2026-09-30", scope={})
    assert len(document["reports"]) == 1
    assert document["sources"]["reports_omitted"] == 1
    assert document["notes"]["truncated"]["reports_omitted"] == 1
    assert document["notes"]["truncated"]["sections_truncated"] >= 1
    assert any("omitted" in note for note in document["meta"]["notes"])
    assert all(len(text) <= 20 for text in document["reports"][0]["sections"].values())


def test_a_synthesis_report_is_created_from_the_filter_and_drafts_all_sections(tier_a, model):
    boss = reviewer()
    project, community, weekly, monthly, _pending = _approved_field_reports(boss)

    created = ReportService.create_report(
        boss,
        "project_synthesis",
        {
            "project": str(project.id),
            "period_start": "2026-08-01",
            "period_end": "2026-09-30",
            "title": "Q3 synthesis",
            "scope": {"templates": ["weekly", "monthly"], "community": str(community.id), "stray": "ignored"},
        },
    )
    assert created["success"], created
    report = created["data"]
    assert report["source"] == ReportSource.SYNTHESIS
    assert report["scope"] == {"templates": ["monthly", "weekly"], "community": str(community.id)}
    assert report["community"]["name"] == "Unguwar Rimi"
    assert report["facts_state"] == "ready"
    assert report["facts"]["document"]["sources"]["report_count"] == 2
    prefill = {row["path"]: row["value"] for row in report["prefill"]}
    assert prefill["sources.report_count"] == 2

    drafted = ReportService.draft_all_sections(boss, report["id"], template="project_synthesis")
    assert drafted["success"], drafted
    assert drafted["http_status"] == 202
    assert set(drafted["data"]["queued"]) == {"executive_summary", "activities_overview", "performance", "community_feedback", "challenges", "lessons", "recommendations"}
    # The stub answers inline, so every section landed as an AI draft against the digest.
    for section in drafted["data"]["sections"]:
        assert section["ai_drafted"] is True
        assert "Unguwar Rimi" in section["text"]
    prompts = [call["prompt"] for call in model.calls]
    assert any("This synthesises several approved field reports" in p for p in prompts)  # the template brief
    assert any("One paragraph." in p for p in prompts)  # the executive summary's own brief
    assert all(str(weekly.id) in p and str(monthly.id) in p for p in prompts)
    assert all("Traditional leader endorsed" in p for p in prompts)


def test_unknown_field_templates_in_the_scope_are_refused(tier_a):
    boss = reviewer()
    project, *_ = _approved_field_reports(boss)
    result = ReportService.create_report(boss, "project_synthesis", {"project": str(project.id), "period_start": "2026-08-01", "period_end": "2026-09-30", "scope": {"templates": ["handover"]}})
    assert result["success"] is False and result["error_code"] == "VALIDATION_ERROR"
