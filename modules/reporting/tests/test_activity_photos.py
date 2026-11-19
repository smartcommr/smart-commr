"""
An Activity Report carries the field officer's pictures of the activity (phase 49).

The pictures travel like a photographed sheet (contract §7.18 after §7.7): outside the
batch, named by the push record's `client_uuid`. What this module pins:

  1. **They reach the right report** — the device names its record by client_uuid,
     and a client_uuid is unique per device, so the lookup is narrowed to the filer.
  2. **A retried upload is a no-op**, and a picture that outruns its record is linked
     when the report is next read.
  3. **They print** — a two-up "Activity pictures" grid in Word and in PDF, captioned.
  4. **Scope and anchor rules are the sheet's** — a community outside the caller's area
     is refused, and a plan row from another community is refused.
"""

import io
import uuid

import pytest

from ai_gateway.tests.factories import sheet_image_bytes
from media_svc.tests.factories import MediaObjectFactory
from reporting.models import ActivityPhoto
from reporting.services import ActivityPhotoService, ReportService
from reporting.tests.field_helpers import activity_payload, push, reviewer, setting, worker
from reporting.models import ReportInstance

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((400, 300))))
    monkeypatch.setattr(
        "media_svc.services.MediaService.resolve_display_urls",
        staticmethod(lambda ids: {str(i): {"url": f"https://media.test/{i}", "thumbnail_url": f"https://media.test/{i}?t"} for i in ids}),
    )


def _filed(user, project, community, **extra):
    client_uuid = uuid.uuid4()
    result = push(user, project, community, "rep05_activity", activity_payload(), client_uuid=client_uuid, **extra)
    assert result["success"], result
    report = ReportInstance.objects.get(submission_id=result["data"]["id"])
    return report, client_uuid


def _attach(user, project, community, client_uuid, count=2, **extra):
    media = [str(MediaObjectFactory(created_by=user).id) for _ in range(count)]
    data = {
        "media_ids": media,
        "captions": [f"Picture {n}" for n in range(1, count + 1)],
        "report_client_uuid": client_uuid,
        "community": str(community.id),
        "project": str(project.id),
        "activity_title": "Community dialogue",
        **extra,
    }
    return ActivityPhotoService.attach(user, data), media


def _docx_text(blob: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(blob))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(p.text for p in cell.paragraphs)
    return "\n".join(parts)


def test_pictures_attach_to_the_report_the_device_named():
    filer = worker()
    project, community, _ = setting()
    report, client_uuid = _filed(filer, project, community)

    result, media = _attach(filer, project, community, client_uuid)

    assert result["success"], result
    assert result["data"]["created"] == 2
    assert {str(p.submission_id) for p in ActivityPhoto.objects.all()} == {str(report.submission_id)}
    photos = ActivityPhotoService.for_report_urls(report)
    assert [p["media_id"] for p in photos] == media
    assert [p["caption"] for p in photos] == ["Picture 1", "Picture 2"]


def test_a_retried_upload_creates_nothing_new():
    filer = worker()
    project, community, _ = setting()
    _, client_uuid = _filed(filer, project, community)
    first, media = _attach(filer, project, community, client_uuid)
    again = ActivityPhotoService.attach(
        filer, {"media_ids": media, "report_client_uuid": client_uuid, "community": str(community.id), "project": str(project.id)}
    )
    assert first["success"] and again["success"]
    assert again["data"]["created"] == 0
    assert ActivityPhoto.objects.count() == 2


def test_another_users_client_uuid_is_not_theirs():
    """A client_uuid is unique per device, not per instance: someone else's never
    resolves to this filer's report."""
    filer = worker()
    project, community, _ = setting()
    report, client_uuid = _filed(filer, project, community)
    other = worker()
    result, _ = _attach(other, project, community, client_uuid)
    assert result["success"]
    assert result["data"]["submission_id"] is None
    assert ActivityPhotoService.for_report_urls(report) == []


def test_a_picture_that_outran_its_record_is_linked_on_read():
    filer = worker()
    project, community, _ = setting()
    client_uuid = uuid.uuid4()
    result, _ = _attach(filer, project, community, client_uuid)
    assert result["data"]["submission_id"] is None

    pushed = push(filer, project, community, "rep05_activity", activity_payload(), client_uuid=client_uuid)
    report = ReportInstance.objects.get(submission_id=pushed["data"]["id"])

    assert len(ActivityPhotoService.for_report_urls(report)) == 2
    assert ActivityPhoto.objects.filter(submission_id=report.submission_id).count() == 2


def test_a_community_outside_the_callers_area_is_refused(monkeypatch):
    filer = worker()
    project, community, _ = setting()
    monkeypatch.setattr("projects.services.CommunityService.in_scope", staticmethod(lambda requester, community_id: False))
    result, _ = _attach(filer, project, community, uuid.uuid4())
    assert not result["success"]
    assert result["error_code"] == "FORBIDDEN"


def test_a_plan_row_from_another_community_is_refused():
    filer = worker()
    project, community, row = setting(with_plan=True)
    from projects.tests.factories import make_community
    from refdata.tests.factories import WardFactory

    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Somewhere else")
    result, _ = _attach(filer, project, elsewhere, uuid.uuid4(), activity_source="action_plan", activity_row_id=row["row_id"])
    assert not result["success"]
    assert result["error_code"] == "NOT_FOUND"


def test_a_non_image_is_refused():
    filer = worker()
    project, community, _ = setting()
    pdf = MediaObjectFactory(created_by=filer, mime="application/pdf", original_filename="x.pdf")
    result = ActivityPhotoService.attach(filer, {"media_ids": [str(pdf.id)], "community": str(community.id), "project": str(project.id)})
    assert not result["success"]
    assert result["error_code"] == "VALIDATION_ERROR"


def test_the_word_export_prints_an_activity_pictures_grid():
    filer = worker()
    project, community, _ = setting()
    report, client_uuid = _filed(filer, project, community)
    _attach(filer, project, community, client_uuid, count=3)
    approver = reviewer()
    ReportService.run_facts_build(report.id)
    assert ReportService.approve(approver, report.id, template="activity")["success"]

    result = ReportService.export_docx(approver, report.id, template="activity")

    assert result["success"], result
    from docx import Document

    assert len(Document(io.BytesIO(result["data"]["bytes"])).inline_shapes) == 3
    text = _docx_text(result["data"]["bytes"])
    assert "Activity pictures" in text
    assert "Picture 3" in text


def test_the_pdf_context_carries_the_pictures(monkeypatch):
    filer = worker()
    project, community, _ = setting()
    report, client_uuid = _filed(filer, project, community)
    _attach(filer, project, community, client_uuid, count=2)
    approver = reviewer()
    ReportService.run_facts_build(report.id)
    assert ReportService.approve(approver, report.id, template="activity")["success"]

    from reporting import services

    captured: dict = {}
    original = services.render_to_string

    def spy(template, context):
        captured.update(context)
        return original(template, context)

    monkeypatch.setattr(services, "render_to_string", spy)
    monkeypatch.setattr(services, "_weasy_pdf", lambda html: b"%PDF-1.7")
    assert ReportService.export_pdf(approver, report.id, template="activity")["success"]
    assert [p["caption"] for p in captured["activity_photos"]] == ["Picture 1", "Picture 2"]
    assert all(p["data_uri"].startswith("data:image/jpeg;base64,") for p in captured["activity_photos"])
    html = original("reporting/report.html", captured)
    assert "Activity pictures" in html


def test_a_report_without_pictures_prints_no_section():
    filer = worker()
    project, community, _ = setting()
    report, _ = _filed(filer, project, community)
    approver = reviewer()
    ReportService.run_facts_build(report.id)
    assert ReportService.approve(approver, report.id, template="activity")["success"]
    text = _docx_text(ReportService.export_docx(approver, report.id, template="activity")["data"]["bytes"])
    assert "Activity pictures" not in text


def test_the_evidence_picker_shows_the_reports_pictures():
    filer = worker()
    project, community, _ = setting()
    report, client_uuid = _filed(filer, project, community)
    _attach(filer, project, community, client_uuid)
    ReportService.run_facts_build(report.id)
    data = ReportService.evidence_options(reviewer(), report.id, template="activity")["data"]
    assert [p["caption"] for p in data["activity_photos"]] == ["Picture 1", "Picture 2"]
    assert data["activity_photos"][0]["url"].startswith("https://media.test/")
