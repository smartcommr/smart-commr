"""
The attendance for an activity reaches its Activity Report — and prints as a table
(W-MON-04-040, W-REP-010).

Three things were wrong before phase 39 and are fixed together, because fixing any
one alone leaves the feature not working:

  1. **The match was a guess.** A session belonged to a report when it sat in the
     same community inside overlapping dates. Since MON-04 v2 a session records the
     plan row it was signed for, so the match can be exact — and an activity that ran
     a fortnight late is still that activity.
  2. **Nobody ticked it.** The MOV picker offered the session as one candidate among
     the period's; the commonest means of verification in the product was the one
     authors forgot to cite.
  3. **The export printed a line, not a sheet.** "Attendance session: Community
     dialogue — 2026-08-04" verifies nothing. The people who were there is the
     evidence, so the roster prints as a table in Word and in the PDF.
"""

import io

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.enums import ActivitySource
from monitoring.services import AttendanceService, ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import ReportService

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-31"}


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
    )


def _setting(user):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
    row = ImplementationTrackerService.add_row(
        user, community.id, {"activity": "Community dialogue", "status": "completed", "start_date": "2026-08-04", "end_date": "2026-08-04"}
    )["data"]["row"]
    return project, community, row


def _session(user, project, community, *, title="Community dialogue", start="2026-08-04", source=ActivitySource.UNPLANNED, row_id=None, attendees=None):
    return AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": title,
            "activity_start": start,
            "activity_end": start,
            "activity_source": source.value if hasattr(source, "value") else source,
            "activity_row_id": row_id,
            "attendees": attendees
            or [
                {"full_name": "Aisha Bello", "sex": "female", "designation": "WDC chair", "organization": "Ward Development Cttee", "phone": "08031234567", "signature_present": True},
                {"full_name": "Musa Yusuf", "sex": "male", "designation": "Mobilizer", "organization": "eHA", "phone": "08039876543", "signature_present": False},
            ],
        },
    )["data"]


def _report(user, project, community, *, scope=None):
    created = ReportService.create_report(
        user,
        "activity",
        {"project": str(project.id), **PERIOD, "scope": scope or {"activity_title": "Community dialogue", "community": str(community.id)}},
    )
    assert created["success"], created
    return created["data"]["id"]


def _facts(user, report_id) -> dict:
    from reporting.models import ReportFacts, ReportInstance

    report = ReportInstance.objects.get(id=report_id)
    return ReportFacts.objects.get(report=report, version=report.current_facts_version).document


# --------------------------------------------------------------------------- #
# the match
# --------------------------------------------------------------------------- #
def test_an_anchored_session_counts_even_outside_the_activitys_dates():
    """The v2 inference would have missed this session entirely: the plan row says
    4 August and the session happened on the 30th. The row id does not care."""
    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, start="2026-08-30", source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})

    document = _facts(user, report_id)

    assert document["builder_version"] == "activity.v4"
    assert document["meta"]["anchor"]["mode"] == "row"
    assert document["gesi"]["total"] == 2
    assert document["gesi"]["session_count"] == 1


def test_a_session_in_the_window_that_names_another_activity_is_not_counted():
    """The other half of exactness: two activities in one community in one week no
    longer pool their attendees."""
    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    _session(user, project, community, title="Market outreach", attendees=[{"full_name": "Hauwa Sani", "sex": "female"}])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})

    document = _facts(user, report_id)

    assert document["gesi"]["total"] == 2
    assert [s["activity_title"] for s in document["gesi"]["sessions"]] == ["Community dialogue"]


def test_a_planned_activity_with_no_anchored_session_keeps_the_window_inference():
    """Every session captured before v2 reads as `unplanned`, so a report over those
    must still count them — otherwise upgrading the schema would empty old reports."""
    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community)  # unplanned, as a pre-v2 session reads
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})

    document = _facts(user, report_id)

    assert document["meta"]["anchor"]["mode"] == "inferred"
    assert document["gesi"]["total"] == 2


def test_an_unplanned_activity_marks_its_title_matches_as_anchored():
    user = _author()
    project, community, _row = _setting(user)
    session = _session(user, project, community)
    report_id = _report(user, project, community)

    document = _facts(user, report_id)

    assert document["meta"]["anchor"]["mode"] == "title"
    assert document["meta"]["anchor"]["session_ids"] == [session["id"]]
    assert [s["anchored"] for s in document["gesi"]["sessions"]] == [True]


# --------------------------------------------------------------------------- #
# the roster travels on the facts document
# --------------------------------------------------------------------------- #
def test_the_facts_document_carries_the_attendee_roster():
    """The renderers read it from here rather than querying attendance: a renderer
    has no requester to scope with, and an export must not depend on who clicked it."""
    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})

    item = next(e for e in _facts(user, report_id)["evidence"] if e["kind"] == "attendance_session")

    assert item["anchored"] is True
    assert [r["full_name"] for r in item["attendee_rows"]] == ["Aisha Bello", "Musa Yusuf"]
    assert item["attendee_rows"][0]["designation"] == "WDC chair"
    # The count the FE has read since phase 20 is untouched.
    assert item["attendees"] == 2


# --------------------------------------------------------------------------- #
# the export prints the sheet
# --------------------------------------------------------------------------- #
def _approved_report(user, project, community, row):
    _session(user, project, community, source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})
    assert ReportService.submit_for_review(user, report_id, template="activity")["success"]
    approved = ReportService.approve(user, report_id, template="activity", signatory={"name": "L. Ibrahim", "role": "Programme Manager"})
    assert approved["success"], approved
    return report_id


def _docx_text(blob: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(blob))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for r in table.rows:
            parts.extend(cell.text for cell in r.cells)
    return "\n".join(parts)


def test_the_word_export_prints_the_attendance_as_a_table():
    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)

    result = ReportService.export_docx(user, report_id, template="activity")
    assert result["success"], result
    text = _docx_text(result["data"]["bytes"])

    assert "Means of verification" in text
    for header in ("FULL NAME", "SEX", "DESIGNATION", "ORGANIZATION", "PHONE", "SIGNATURE"):
        assert header in text, header
    assert "Aisha Bello" in text and "Musa Yusuf" in text
    assert "WDC chair" in text
    assert "Female" in text and "Male" in text
    assert "2 attendees on this sheet." in text


def test_the_pdf_context_and_the_word_document_read_the_same_roster(monkeypatch):
    """One shape for both exports, so a change cannot print two versions of the same
    sheet. `sex_label` is computed once, in the service."""
    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)

    from reporting import services

    captured: dict = {}
    original = services.render_to_string

    def spy(template_name, context=None, *args, **kwargs):
        if template_name == "reporting/report.html":
            captured.update(context or {})
        return original(template_name, context, *args, **kwargs)

    monkeypatch.setattr(services, "render_to_string", spy)
    assert ReportService.export_pdf(user, report_id, template="activity")["success"]

    item = next(e for e in captured["evidence"] if e["kind"] == "attendance_session")
    assert [r["full_name"] for r in item["attendee_rows"]] == ["Aisha Bello", "Musa Yusuf"]
    assert [r["sex_label"] for r in item["attendee_rows"]] == ["Female", "Male"]
    assert item["attendee_rows"][0]["signature_present"] is True


def test_only_an_attendance_sheet_gets_a_roster():
    """Only an attendance sheet has one. Nothing invents rows for the other kinds,
    and a report citing none prints no table at all."""
    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)

    from reporting.models import ReportFacts, ReportInstance

    report = ReportInstance.objects.get(id=report_id)
    document = ReportFacts.objects.get(report=report, version=report.current_facts_version).document
    for item in document["evidence"]:
        assert ("attendee_rows" in item) == (item["kind"] == "attendance_session"), item["kind"]


# --------------------------------------------------------------------------- #
# the export prints the photographed sheet, not only the transcription
# --------------------------------------------------------------------------- #
def _cite_sheet_pages(report_id, media_ids: list) -> None:
    """Put page ids on the cited session in the stored facts, as committing a
    photographed bundle does. From here on the reporting side is the real pipeline.

    Written with `update()` because a facts version is immutable through the model
    (`ImmutableFactsError`) — which is the right rule, and exactly why this stands in
    for the builder rather than re-running it: what is under test is what the export
    does with a document that carries pages, not how the document came to."""
    from reporting.models import ReportFacts, ReportInstance

    report = ReportInstance.objects.get(id=report_id)
    facts = ReportFacts.objects.get(report=report, version=report.current_facts_version)
    document = facts.document
    for item in document["evidence"]:
        if item["kind"] == "attendance_session":
            item["sheet_images"] = [{"page_number": i + 1, "media_id": m} for i, m in enumerate(media_ids)]
    ReportFacts.objects.filter(pk=facts.pk).update(document=document)


def test_the_word_export_prints_every_photographed_page(monkeypatch):
    """A register runs to continuation sheets, so all of them print — the roster says
    who was there, the photographs are what they signed."""
    from ai_gateway.tests.factories import sheet_image_bytes
    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)
    media_ids = [str(MediaObjectFactory(created_by=user).id) for _ in range(3)]
    _cite_sheet_pages(report_id, media_ids)
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))

    result = ReportService.export_docx(user, report_id, template="activity")
    assert result["success"], result

    from docx import Document

    document = Document(io.BytesIO(result["data"]["bytes"]))
    text = _docx_text(result["data"]["bytes"])
    # Three photographs, each captioned with its page — beside the roster, not instead.
    assert len(document.inline_shapes) == 3
    for n in (1, 2, 3):
        assert f"Page {n} of the signed sheet." in text
    assert "Aisha Bello" in text


def test_a_page_whose_image_has_vanished_costs_its_page_not_the_export(monkeypatch):
    """Storage losing one object must not take the whole report with it."""
    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)
    _cite_sheet_pages(report_id, [str(MediaObjectFactory(created_by=user).id)])
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: None))

    result = ReportService.export_docx(user, report_id, template="activity")

    assert result["success"], result
    text = _docx_text(result["data"]["bytes"])
    assert "of the signed sheet." not in text
    # The roster it was read from still prints.
    assert "Aisha Bello" in text


def test_the_pdf_embeds_the_page_rather_than_linking_it(monkeypatch):
    """A data URI, not a signed URL: the URL would expire, and would make a printed
    report depend on object storage answering when somebody opened it."""
    from ai_gateway.tests.factories import sheet_image_bytes
    from media_svc.tests.factories import MediaObjectFactory
    from reporting import services

    user = _author()
    project, community, row = _setting(user)
    report_id = _approved_report(user, project, community, row)
    _cite_sheet_pages(report_id, [str(MediaObjectFactory(created_by=user).id)])
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))

    captured: dict = {}
    original = services.render_to_string

    def spy(template_name, context=None, *args, **kwargs):
        if template_name == "reporting/report.html":
            captured.update(context or {})
        return original(template_name, context, *args, **kwargs)

    monkeypatch.setattr(services, "render_to_string", spy)
    assert ReportService.export_pdf(user, report_id, template="activity")["success"]

    page = next(p for item in captured["evidence"] for p in (item.get("sheet_images") or []))
    assert page["page_number"] == 1
    assert page["data_uri"].startswith("data:image/")
    assert "base64," in page["data_uri"]


def test_the_picker_offers_the_pages_as_thumbnails(monkeypatch):
    """The author decides what to cite, so the picker shows what citing it publishes —
    the roster and the photographs both. URLs here, never bytes: the picker is a screen
    and the payload is JSON."""
    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})
    media_ids = [str(MediaObjectFactory(created_by=user).id) for _ in range(2)]
    _cite_sheet_pages(report_id, media_ids)
    monkeypatch.setattr(
        "media_svc.services.MediaService.resolve_display_urls",
        staticmethod(lambda ids: {str(i): {"url": f"https://minio/{i}", "thumbnail_url": f"https://minio/{i}/thumb"} for i in ids}),
    )

    options = ReportService.evidence_options(user, report_id, template="activity")
    assert options["success"], options

    element = options["data"]["elements"][0]
    session = next(c for c in element["candidates"] if c["kind"] == "attendance_session")
    assert [page["page_number"] for page in session["sheet_images"]] == [1, 2]
    assert session["sheet_images"][0]["thumbnail_url"] == f"https://minio/{media_ids[0]}/thumb"
    assert session["sheet_images"][0]["url"] == f"https://minio/{media_ids[0]}"
    # The roster is still there — the pages are beside it, not instead of it.
    assert [r["full_name"] for r in session["attendee_rows"]] == ["Aisha Bello", "Musa Yusuf"]


def test_a_page_the_picker_cannot_sign_is_left_out(monkeypatch):
    """A vanished object shows as one fewer page, never as a broken image."""
    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, source=ActivitySource.ACTION_PLAN, row_id=row["row_id"])
    report_id = _report(user, project, community, scope={"tracker_row": row["row_id"], "community": str(community.id)})
    media_ids = [str(MediaObjectFactory(created_by=user).id) for _ in range(2)]
    _cite_sheet_pages(report_id, media_ids)
    monkeypatch.setattr(
        "media_svc.services.MediaService.resolve_display_urls",
        staticmethod(lambda ids: {media_ids[1]: {"url": "https://minio/ok", "thumbnail_url": "https://minio/ok/thumb"}}),
    )

    options = ReportService.evidence_options(user, report_id, template="activity")

    session = next(c for c in options["data"]["elements"][0]["candidates"] if c["kind"] == "attendance_session")
    assert [page["media_id"] for page in session["sheet_images"]] == [media_ids[1]]
