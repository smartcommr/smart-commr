"""A report as a Word document (W-REP-010): approved only, letterhead, the
worker's grids and words, the approval stamp, page numbers."""

import io
import zipfile

import pytest

from reporting.report_render import paragraphs_of
from reporting.services import ReportService

from .field_helpers import field_report, payload, reviewer, setting, worker

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def _text_of(docx_bytes: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(docx_bytes))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    for section in document.sections:
        parts.extend(p.text for p in section.header.paragraphs)
        parts.extend(p.text for p in section.footer.paragraphs)
    return "\n".join(parts)


def test_paragraphs_of_turns_rich_text_into_plain_paragraphs():
    assert paragraphs_of("<p>One &amp; two.</p><p>Three</p>") == ["One & two.", "Three"]
    assert paragraphs_of("Plain<br>text") == ["Plain", "text"]
    assert paragraphs_of("") == []


def test_only_an_approved_report_renders_to_word():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()
    refused = ReportService.export_docx(boss, report.id, template="weekly")
    assert refused["success"] is False and refused["error_code"] == "VALIDATION_ERROR"


def test_the_word_document_is_valid_ooxml_and_carries_letterhead_grids_prose_and_approval():
    project, community, _ = setting()
    report = field_report(worker(), project, community, tool_code="rep02_monthly")
    boss = reviewer()
    approved = ReportService.approve(boss, report.id, template="monthly", signatory={"name": "L. Ibrahim", "role": "Programme Manager"})
    assert approved["success"], approved

    result = ReportService.export_docx(boss, report.id, template="monthly")
    assert result["success"], result
    data = result["data"]
    assert data["content_type"].endswith("wordprocessingml.document")
    assert data["filename"].startswith("monthly_Unguwar-Rimi_2026-08-01_Amina-Yusuf") and data["filename"].endswith(".docx")
    with zipfile.ZipFile(io.BytesIO(data["bytes"])) as archive:
        assert "word/document.xml" in archive.namelist()

    text = _text_of(data["bytes"])
    assert "Monthly Narrative Report" in text
    assert "Unguwar Rimi" in text
    assert "Amina Yusuf" in text  # submitted from the field by
    assert "Health workshop" in text  # the worker's activities grid
    assert "August focused on the measles campaign lead-up." in text
    assert "As reported from the field" in text
    assert "L. Ibrahim" in text and "Programme Manager" in text
    assert "Page " in text and " of " in text


def test_the_pdf_and_word_exports_share_one_context():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()
    assert ReportService.approve(boss, report.id, template="weekly")["success"]
    report.refresh_from_db()
    context, spec = ReportService._render_context(boss, report)
    assert spec.template == "weekly"
    assert context["community"]["name"] == "Unguwar Rimi"
    assert context["submitted_by"]["name"] == "Amina Yusuf"
    assert any("Filed from the field" in line for line in context["provenance_lines"])
    assert any("Approved by" in line for line in context["provenance_lines"])
    assert context["footer_label"].startswith("Weekly Report · Unguwar Rimi")
    labels = [s["label"] for s in context["sections"]]
    assert "Means of verification (MOV)" in labels


def test_the_enhanced_variant_needs_a_finished_enhancement():
    project, community, _ = setting()
    report = field_report(worker(), project, community)
    boss = reviewer()
    assert ReportService.approve(boss, report.id, template="weekly")["success"]
    refused = ReportService.export_docx(boss, report.id, template="weekly", variant="enhanced")
    assert refused["error_code"] == "VALIDATION_ERROR"

    report.refresh_from_db()
    report.enhancement = {
        "status": "ready",
        "model_tag": "stub:7b",
        "prompt_version": "enhance.weekly@v1",
        "facts_version": 1,
        "sections": {"successes": {"text": "<p>The traditional leader's public endorsement marked the week.</p>", "flags": []}},
    }
    report.save(update_fields=["enhancement"])
    result = ReportService.export_docx(boss, report.id, template="weekly", variant="enhanced")
    assert result["success"], result
    assert result["data"]["filename"].endswith("_enhanced.docx")
    text = _text_of(result["data"]["bytes"])
    assert "public endorsement marked the week" in text
    assert "AI-enhanced narrative" in text
    assert "enhanced by stub:7b" in text.lower()


def test_a_web_authored_report_also_renders_to_word():
    boss = reviewer()
    project, _community, _ = setting()
    created = ReportService.create_report(boss, "weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13", "title": "Week 37"})
    assert created["success"], created
    ReportService.run_facts_build(created["data"]["id"])
    ReportService.update_report(boss, created["data"]["id"], {"sections": {"successes": {"text": "<p>All good.</p>"}}}, template="weekly")
    assert ReportService.submit_for_review(boss, created["data"]["id"], template="weekly")["success"]
    assert ReportService.approve(boss, created["data"]["id"], template="weekly")["success"]
    result = ReportService.export_docx(boss, created["data"]["id"], template="weekly")
    assert result["success"], result
    text = _text_of(result["data"]["bytes"])
    assert "Week 37" in text
    # Phase 38: a generated roll-up names its scope and its sources on the document
    # (labels print upper-cased in the information table). An empty grid is skipped.
    assert "SCOPE" in text and "Whole project" in text
    assert "Rolled up from 0 approved activity reports" in text
    assert "Activities reported this week" not in text
    _ = payload  # the golden payloads are the field half; this one is authored on the web


def test_a_roll_up_with_sources_prints_its_activities_grid():
    from .field_helpers import approved_activity_report

    boss = reviewer()
    project, community, _ = setting()
    approved_activity_report(project, community, period=("2026-09-07", "2026-09-13"), start="2026-09-09", end="2026-09-09", nd_female=3)
    created = ReportService.create_report(boss, "weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13"})
    assert created["success"], created
    assert ReportService.submit_for_review(boss, created["data"]["id"], template="weekly")["success"]
    assert ReportService.approve(boss, created["data"]["id"], template="weekly")["success"]
    text = _text_of(ReportService.export_docx(boss, created["data"]["id"], template="weekly")["data"]["bytes"])
    assert "Activities reported this week" in text
    assert "Community dialogue" in text and "Amina Yusuf" in text
    assert "Rolled up from 1 approved activity report" in text


def test_a_scoped_roll_up_prints_its_scope_line():
    boss = reviewer()
    project, community, _ = setting()
    created = ReportService.create_report(boss, "weekly", {"project": str(project.id), "period_start": "2026-09-07", "period_end": "2026-09-13", "scope": {"community": str(community.id)}})
    assert created["success"], created
    assert ReportService.submit_for_review(boss, created["data"]["id"], template="weekly")["success"]
    assert ReportService.approve(boss, created["data"]["id"], template="weekly")["success"]
    text = _text_of(ReportService.export_docx(boss, created["data"]["id"], template="weekly")["data"]["bytes"])
    assert "SCOPE" in text and "Unguwar Rimi" in text
    assert "Weekly Report · Unguwar Rimi ·" in text  # the footer names the scope, not the project
