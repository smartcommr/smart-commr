"""
An activity's **payment** sheet reaches its Activity Report, beside the attendance
register it was matched against (W-REP-015).

An activity leaves two pieces of signed paper. Phase 39 got the first one into the
report: a cited attendance session prints its roster, and phase 41's bundles print the
photographed pages under it. The second one — the sheet people signed for their money —
stayed inside the payments tool, where a `finalized` disbursement record could be read
by finance and by nobody else. So an Activity Report asserted that an activity happened
while the strongest evidence that it did sat behind a permission most of its readers do
not hold.

Three properties are what this module pins:

  1. **Only a finalized sheet is offered.** `draft` is still being corrected,
     `awaiting_attendance` has not passed W-REP-013's control, `rejected` failed it.
     The review gate (SAD §7.5) admits none of the three.
  2. **A cited sheet prints as the sheet** — the payees as a table, unmasked, and every
     photographed page under it, in Word and in PDF.
  3. **The audit trail follows the data.** W-REP-015.1 suspended W-REP-006's masking
     for this surface and kept its financial-PII audit class, so a report that shows or
     exports bank details writes a row — and that row never quotes an account number.
"""

import io

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.enums import ActivitySource
from monitoring.services import AttendanceService, ImplementationTrackerService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import PaymentService, ReportService

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-31"}
ACCOUNT = "0123456700"


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


def _author():
    """One user holding both hats, so a test can build the setting and then read it.

    The *separation* of the hats is W-REP-006's business and is tested in
    `test_payments.py`; what is under test here is that a report carries the sheet,
    not who may hold a report and a payment sheet at once.
    """
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.MANAGE_PAYMENTS,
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


def _session(user, project, community, row):
    return AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Community dialogue",
            "activity_start": "2026-08-04",
            "activity_end": "2026-08-04",
            "activity_source": ActivitySource.ACTION_PLAN.value,
            "activity_row_id": row["row_id"],
            "attendees": [
                {"full_name": "Aisha Bello", "sex": "female", "designation": "WDC chair", "organization": "Ward Development Cttee", "phone": "08031234567", "signature_present": True},
                {"full_name": "Musa Yusuf", "sex": "male", "designation": "Mobilizer", "organization": "eHA", "phone": "08039876543", "signature_present": True},
            ],
        },
    )["data"]


def _sheet(user, session, *, finalize=True, exclude=None):
    """A payment sheet over the session, filled in and (by default) frozen."""
    created = PaymentService.create_from_session(user, {"attendance_session": session["id"]})
    assert created["success"], created
    sheet = created["data"]
    patches = []
    for index, row in enumerate(sheet["rows"]):
        patch = {"id": row["id"], "account_name": row["full_name"], "account_number": f"012345670{index}", "bank_name": "First Bank", "amount": 5000, "signature_present": True}
        if exclude and row["full_name"] in exclude:
            patch.update({"excluded": True, "exclusion_reason": "Absent at disbursement"})
        patches.append(patch)
    updated = PaymentService.update_sheet(user, sheet["id"], {"rows": patches})
    assert updated["success"], updated
    if finalize:
        frozen = PaymentService.finalize(user, sheet["id"])
        assert frozen["success"], frozen
        return frozen["data"]
    return updated["data"]


def _report(user, project, community, row):
    created = ReportService.create_report(
        user, "activity", {"project": str(project.id), **PERIOD, "scope": {"tracker_row": row["row_id"], "community": str(community.id)}}
    )
    assert created["success"], created
    return created["data"]["id"]


def _facts(report_id) -> dict:
    from reporting.models import ReportFacts, ReportInstance

    report = ReportInstance.objects.get(id=report_id)
    return ReportFacts.objects.get(report=report, version=report.current_facts_version).document


def _approved(user, project, community, row):
    report_id = _report(user, project, community, row)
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


def _cite_payment_pages(report_id, media_ids: list) -> None:
    """Put page ids on the cited payment sheet in the stored facts, as committing a
    photographed bundle does.

    Written with `update()` because a facts version is immutable through the model
    (`ImmutableFactsError`) — which is the right rule, and exactly why this stands in
    for the paper pipeline: what is under test is what the export does with a document
    that carries pages, not how the document came to carry them. Its attendance twin in
    `test_activity_attendance_mov.py` does the same for the same reason.
    """
    from reporting.models import ReportFacts, ReportInstance

    report = ReportInstance.objects.get(id=report_id)
    facts = ReportFacts.objects.get(report=report, version=report.current_facts_version)
    document = facts.document
    for item in document["evidence"]:
        if item["kind"] == "payment_sheet":
            item["sheet_images"] = [{"page_number": i + 1, "media_id": m} for i, m in enumerate(media_ids)]
    ReportFacts.objects.filter(pk=facts.pk).update(document=document)


# --------------------------------------------------------------------------- #
# the review gate: only a frozen disbursement record is evidence
# --------------------------------------------------------------------------- #
def test_a_finalized_sheet_is_a_candidate_and_is_pre_selected():
    """Anchored on the very session the GESI block was built from, so the sheet cited
    is always the sheet for the attendance cited beside it — and pre-ticked for the
    same reason phase 39 pre-ticks the session: the commonest MOV is the one authors
    forget."""
    user = _author()
    project, community, row = _setting(user)
    session = _session(user, project, community, row)
    _sheet(user, session)
    report_id = _report(user, project, community, row)

    item = next(e for e in _facts(report_id)["evidence"] if e["kind"] == "payment_sheet")
    assert item["anchored"] is True
    assert item["payees"] == 2
    assert item["total_amount"] == 10000

    options = ReportService.evidence_options(user, report_id, template="activity")
    assert options["success"], options
    candidate = next(c for c in options["data"]["elements"][0]["candidates"] if c["kind"] == "payment_sheet")
    assert candidate["selected"] is True


def test_a_draft_sheet_is_not_offered():
    """A draft is still being corrected. Citing one would put a figure in a report that
    the person who owns it has not agreed is final — the leak the review gate exists to
    prevent (SAD §7.5)."""
    user = _author()
    project, community, row = _setting(user)
    session = _session(user, project, community, row)
    sheet = _sheet(user, session, finalize=False)
    assert sheet["status"] == "draft"

    report_id = _report(user, project, community, row)

    assert [e["kind"] for e in _facts(report_id)["evidence"]] == ["attendance_session"]


def test_a_sheet_for_another_activity_is_not_offered():
    """The anchor is the point: two activities in one community do not pool their
    disbursements any more than they pool their attendees."""
    user = _author()
    project, community, row = _setting(user)
    other = ImplementationTrackerService.add_row(
        user, community.id, {"activity": "Market outreach", "status": "completed", "start_date": "2026-08-06", "end_date": "2026-08-06"}
    )["data"]["row"]
    _sheet(user, _session(user, project, community, other))
    _session(user, project, community, row)

    report_id = _report(user, project, community, row)

    assert [e["kind"] for e in _facts(report_id)["evidence"]] == ["attendance_session"]


def test_only_a_payment_sheet_gets_payee_rows():
    """The twin of the attendance assertion: a supervision visit or an attached file
    carrying a payee table would mean the splice is keyed wrong."""
    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row))
    report_id = _report(user, project, community, row)

    for item in _facts(report_id)["evidence"]:
        assert ("payee_rows" in item) == (item["kind"] == "payment_sheet"), item["kind"]


# --------------------------------------------------------------------------- #
# the export prints the sheet, unmasked
# --------------------------------------------------------------------------- #
def test_the_word_export_prints_the_payees_in_full():
    """W-REP-015.1: every column, unmasked, by explicit decision — so the account
    number is asserted here rather than a masked tail."""
    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row))
    report_id = _approved(user, project, community, row)

    result = ReportService.export_docx(user, report_id, template="activity")
    assert result["success"], result
    text = _docx_text(result["data"]["bytes"])

    for header in ("ACCOUNT NAME", "ACCOUNT NUMBER", "BANK", "AMOUNT"):
        assert header in text, header
    assert ACCOUNT in text
    assert "First Bank" in text
    assert "₦5,000" in text
    assert "2 payees paid · ₦10,000 total." in text
    # Beside the roster, never instead of it.
    assert "2 attendees on this sheet." in text


def test_an_excluded_row_is_counted_and_not_printed():
    """Nobody was paid on it, so it is not a payee — but dropping it silently would
    make the sheet read as if that person was never on the paper."""
    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row), exclude={"Musa Yusuf"})
    report_id = _approved(user, project, community, row)

    text = _docx_text(ReportService.export_docx(user, report_id, template="activity")["data"]["bytes"])

    assert "1 payee paid · ₦5,000 total · 1 row excluded and not paid." in text
    # He is still on the attendance roster above it — he attended, he was not paid.
    assert "Musa Yusuf" in text


def test_the_word_export_prints_every_photographed_payment_page(monkeypatch):
    """A payment bundle runs to sixteen continuation sheets on the form this was built
    for, so all of them print — the table says who was paid, the photographs are what
    they signed."""
    from ai_gateway.tests.factories import sheet_image_bytes
    from media_svc.tests.factories import MediaObjectFactory

    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row))
    report_id = _approved(user, project, community, row)
    _cite_payment_pages(report_id, [str(MediaObjectFactory(created_by=user).id) for _ in range(3)])
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))

    result = ReportService.export_docx(user, report_id, template="activity")

    assert result["success"], result
    from docx import Document

    assert len(Document(io.BytesIO(result["data"]["bytes"])).inline_shapes) == 3
    text = _docx_text(result["data"]["bytes"])
    for n in (1, 2, 3):
        assert f"Page {n} of the signed sheet." in text


def test_a_sheet_typed_on_the_web_prints_its_table_and_no_images():
    """Only the paper route has photographs. A sheet keyed in from the desk must still
    cite — with no images, and without the image path raising on their absence."""
    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row))
    report_id = _approved(user, project, community, row)

    item = next(e for e in _facts(report_id)["evidence"] if e["kind"] == "payment_sheet")
    assert item["sheet_images"] == []

    text = _docx_text(ReportService.export_docx(user, report_id, template="activity")["data"]["bytes"])
    assert "2 payees paid" in text
    assert "of the signed sheet." not in text


def test_the_pdf_prints_the_payee_table(monkeypatch):
    user = _author()
    project, community, row = _setting(user)
    _sheet(user, _session(user, project, community, row))
    report_id = _approved(user, project, community, row)

    from reporting import services

    captured: dict = {}
    original = services.render_to_string

    def spy(template_name, context=None, *args, **kwargs):
        if template_name == "reporting/report.html":
            captured.update(context or {})
        return original(template_name, context, *args, **kwargs)

    monkeypatch.setattr(services, "render_to_string", spy)
    assert ReportService.export_pdf(user, report_id, template="activity")["success"]

    item = next(i for i in captured["evidence"] if i["kind"] == "payment_sheet")
    assert item["payee_rows"][0]["account_number"] == ACCOUNT
    assert item["payee_rows"][0]["amount_label"] == "₦5,000"
    assert item["total_amount_label"] == "₦10,000"


# --------------------------------------------------------------------------- #
# the half of W-REP-006 that was kept
# --------------------------------------------------------------------------- #
def _payment_audit_rows():
    """The financial-PII rows this report wrote, through the audit module's own read
    seam — `audit.models` is private, and the point of `AuditService.search` is that
    a caller never has to reach past it (W-BE-001)."""
    from audit.services import AuditService

    found = AuditService.search(filters={"entity_type": "reporting.PaymentSheet"}, limit=200)
    return [r for r in found["data"]["results"] if (r.get("metadata") or {}).get("via") == "report"]


def test_the_audit_row_names_the_sheet_and_not_the_account():
    """W-REP-015.1 suspended the masking and kept the audit class. The clause that was
    never suspended is W-REP-013's "no audit row quotes an account number", and a
    careless `metadata={...}` is exactly how that would be lost."""
    user = _author()
    project, community, row = _setting(user)
    sheet = _sheet(user, _session(user, project, community, row))
    report_id = _approved(user, project, community, row)

    assert ReportService.evidence_options(user, report_id, template="activity")["success"]
    assert ReportService.export_docx(user, report_id, template="activity")["success"]

    rows = _payment_audit_rows()
    assert {r["verb"] for r in rows} == {"view", "export"}
    for entry in rows:
        assert entry["metadata"]["sheets"] == [sheet["id"]]
        assert entry["metadata"]["payees"] == 2
        assert entry["metadata"]["masked"] is False
        blob = str(entry["metadata"])
        assert ACCOUNT not in blob
        assert "08031234567" not in blob


def test_a_report_citing_no_payment_sheet_writes_no_financial_audit_row():
    """The financial-PII class must stay a useful query. Every activity report writing
    into it would make it noise."""
    user = _author()
    project, community, row = _setting(user)
    _session(user, project, community, row)
    report_id = _approved(user, project, community, row)

    assert ReportService.evidence_options(user, report_id, template="activity")["success"]
    assert ReportService.export_docx(user, report_id, template="activity")["success"]

    assert _payment_audit_rows() == []
