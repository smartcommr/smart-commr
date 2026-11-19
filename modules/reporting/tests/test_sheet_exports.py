"""
The digitized sheets as Excel, in eHA's own template (W-REP-016).

An activity leaves two pieces of signed paper, and each exists in two states worth
exporting: the transcription a reviewer is working through, and the committed record it
becomes. Finance had the last of those four; these are the other three, and the shared
builder that keeps all four looking like one product.

What the tests hold:

  1. **The template's geometry, not one invented here.** eHA supplied `Payment
     template` and the export follows it: a gutter column, the title at D3, a
     medium-ruled header box of label/value rows, then a grid whose first column is
     `SN`. If the shape drifts, a finance officer reconciling our file against theirs
     is the one who finds out.
  2. **A draft transcription says so, in the file.** An extract export is unreviewed
     data leaving the platform. A spreadsheet outlives the screen it came from, so the
     warning has to be in the cells.
  3. **The two columns the template lacks are still there.** Gender, because phase 41
     added `sex` to the payment contract for the GESI datum the real form prints; and
     Status, because FR-W-071 requires an excluded payee stay on the sheet *with their
     reason* rather than vanish.
"""

from io import BytesIO

import pytest
from django.test import override_settings

from ai_gateway.tests.factories import StubClient, sheet_image_bytes
from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.services import AttendanceExtractService, AttendanceService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.services import ExportService, PaymentExtractService, PaymentService

pytestmark = pytest.mark.django_db

TIER_B = override_settings(AI_TIER="b", AI_TEXT_MODEL="stub-model:7b", AI_VISION_MODEL="stub-vlm:7b")

ATTENDEES = [
    {"full_name": "Aisha Bello", "sex": "female", "designation": "WDC chair", "organization": "Ward Development Cttee", "phone": "08031234567", "email": "aisha@wdc.ng", "signature_present": True},
    {"full_name": "Musa Yusuf", "sex": "male", "designation": "Mobilizer", "organization": "eHA", "phone": "08039876543", "special_need": True, "signature_present": False},
]


def _finance():
    return user_with_permissions(Permission.MANAGE_PAYMENTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _setting(user):
    ward = WardFactory()
    project = ProjectFactory(name="Kano Polio Mobilization")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    session = AttendanceService.create(
        user,
        {
            "community": str(community.id),
            "project": str(project.id),
            "activity_title": "Deployment of WDC",
            "activity_location": "At their wards",
            "activity_start": "2026-09-10",
            "attendees": ATTENDEES,
        },
    )
    assert session["success"], session
    return project, community, session["data"]


def _cells(blob: bytes) -> list:
    ws = load(blob)
    return [cell.value for row in ws.iter_rows() for cell in row if cell.value not in (None, "")]


def load(blob: bytes):
    from openpyxl import load_workbook

    return load_workbook(BytesIO(blob)).active


def _header_row(ws, first_label: str) -> int:
    """The row the grid's headings sit on, found by its first column heading."""
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == first_label:
                return cell.row
    raise AssertionError(f"no {first_label!r} heading in the workbook")


# --------------------------------------------------------------------------- #
# the template's geometry
# --------------------------------------------------------------------------- #
def test_the_payment_export_follows_ehas_template():
    """Column A is the gutter, the title sits at D3, the header box names the four
    fields eHA's form names — including `Acivity Title`, whose spelling is theirs and
    is deliberately not corrected."""
    user = _finance()
    _project, _community, session = _setting(user)
    sheet = PaymentService.create_from_session(user, {"attendance_session": session["id"]})["data"]

    result = ExportService.render_payment_sheet(user, sheet["id"], "xlsx")
    assert result["success"], result
    ws = load(result["data"]["bytes"])

    assert ws["D3"].value == "Payment template"
    assert ws["D3"].font.size == 36 and ws["D3"].font.bold
    assert ws.column_dimensions["A"].width == 8.75
    assert [ws.cell(row=r, column=2).value for r in (6, 8, 10, 12)] == ["Organization (Name):", "Acivity Title", "Activity Location:", "Activity Date(s):"]
    assert ws.cell(row=8, column=3).value == "Deployment of WDC"
    assert ws.cell(row=10, column=3).value == "At their wards"

    header_row = _header_row(ws, "SN")
    labels = [ws.cell(row=header_row, column=c).value for c in range(2, 13)]
    assert labels[0] == "SN"
    assert labels[1].startswith("Full Name")
    # The template's own nine, in its order, plus the two it does not print.
    assert labels[2:] == ["Gender", "Designation", "Phone Number", "Account Name", "Account Number", "Bank Name", "Amount (=N=)", "Signature", "Status"]
    assert ws.cell(row=header_row, column=2).border.left.style == "thin"
    assert ws.freeze_panes == ws.cell(row=header_row + 1, column=2).coordinate


def test_the_attendance_export_uses_the_same_shape_with_its_own_columns():
    """eHA supplied a payment template and no attendance one, so the register borrows
    the geometry — one product, not two."""
    user = _finance()
    _project, _community, session = _setting(user)

    result = ExportService.render_attendance_session(user, session["id"])
    assert result["success"], result
    ws = load(result["data"]["bytes"])

    assert ws["D3"].value == "Attendance register"
    assert ws.cell(row=8, column=2).value == "Acivity Title"
    header_row = _header_row(ws, "SN")
    labels = [ws.cell(row=header_row, column=c).value for c in range(2, 13)]
    assert labels[2:] == ["Gender", "Location / Community", "Organization", "Designation", "Phone Number", "Email", "Special Need", "Signature", "Status"]

    values = _cells(result["data"]["bytes"])
    assert "Aisha Bello" in values and "Musa Yusuf" in values
    assert "aisha@wdc.ng" in values
    assert "Unguwar Rimi" in values  # the community, resolved for the header box
    assert result["data"]["filename"].endswith(".xlsx")


def test_the_attendance_export_carries_the_gesi_counts_and_refuses_a_missing_session():
    user = _finance()
    _project, _community, session = _setting(user)

    values = _cells(ExportService.render_attendance_session(user, session["id"])["data"]["bytes"])
    # The counts live in the header box rather than in a totals row: a register's
    # total is a row count, and repeating it under the grid says nothing new.
    assert any(isinstance(v, str) and "2 on the sheet" in v and "1 female" in v and "1 male" in v for v in values)
    assert any(isinstance(v, str) and "1 with a special need" in v for v in values)

    # The export adds no read of its own — it refuses exactly where `get_session`
    # refuses, which is where the geo scoping and the PII check already live.
    import uuid

    assert ExportService.render_attendance_session(user, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_an_excluded_payee_keeps_their_row_and_their_reason():
    """FR-W-071's alternate flow: the sheet stays a complete account of the session.
    The template prints no Status column, which is exactly why one was added."""
    user = _finance()
    _project, _community, session = _setting(user)
    sheet = PaymentService.create_from_session(user, {"attendance_session": session["id"]})["data"]
    PaymentService.update_sheet(user, sheet["id"], {"rows": [{"id": sheet["rows"][1]["id"], "excluded": True, "exclusion_reason": "Absent at disbursement"}]})

    values = _cells(ExportService.render_payment_sheet(user, sheet["id"], "xlsx")["data"]["bytes"])

    assert "Musa Yusuf" in values
    assert "Excluded — Absent at disbursement" in values
    assert "For payment" in values


# --------------------------------------------------------------------------- #
# the transcriptions — unreviewed data, and the file says so
# --------------------------------------------------------------------------- #
class _Vision(StubClient):
    """One authored response per page, as a bundle is one job per page."""

    def __init__(self, payloads):
        super().__init__()
        self._payloads = list(payloads)

    def extract_json(self, *args, **kwargs):
        payload = self._payloads.pop(0) if self._payloads else {"header": {}, "rows": []}
        usage = {"prompt_tokens": 10, "answer_tokens": 10, "context_tokens": 4096, "max_answer_tokens": 512, "done_reason": "stop", "seconds": 0.0, "headroom_tokens": 0}
        return payload, usage


@pytest.fixture(autouse=True)
def extraction_runs_inline(monkeypatch):
    from ai_gateway import tasks
    from ai_gateway.services import AIGatewayService

    monkeypatch.setattr(tasks.run_extract_job, "delay", lambda job_id: AIGatewayService.run_extract_job(job_id))
    monkeypatch.setattr("media_svc.services.MediaService.read_bytes", staticmethod(lambda media_id: sheet_image_bytes((600, 800))))


def _vision(monkeypatch, payloads):
    monkeypatch.setattr("ai_gateway.services.build_vision_client", lambda: _Vision(payloads))


def _park_payment(user, community) -> dict:
    """The device half then the read — `PaymentExtractService` has no one-shot
    `request`, deliberately: parking the photograph needs neither `manage_payments` nor
    an AI tier, and transcribing it needs both."""
    parked = PaymentExtractService.park(
        user,
        {
            "source_image": str(MediaObjectFactory(created_by=user).id),
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
            "activity_location": "At their wards",
            "activity_start": "2026-09-10",
        },
    )
    assert parked["success"], parked
    assert PaymentExtractService.digitize(user, parked["data"]["id"])["success"]
    return PaymentExtractService.get(user, parked["data"]["id"])["data"]


def _attendance_page(rows):
    return {
        "header": {"stated_total": {"value": len(rows), "confidence": 1.0}},
        "rows": [
            {"index": i, "cells": {"s_no": {"value": s, "confidence": 1.0}, "full_name": {"value": n, "confidence": 1.0}, "phone": {"value": p, "confidence": 1.0}}}
            for i, (s, n, p) in enumerate(rows)
        ],
    }


def _payment_page(rows):
    return {
        "header": {},
        "rows": [
            {
                "index": i,
                "cells": {
                    "s_no": {"value": s, "confidence": 1.0},
                    "full_name": {"value": n, "confidence": 1.0},
                    "amount": {"value": a, "confidence": 1.0},
                    "account_number": {"value": "0123456700", "confidence": 1.0},
                },
            }
            for i, (s, n, a) in enumerate(rows)
        ],
    }


@TIER_B
def test_the_attendance_transcription_export_announces_itself_as_a_draft(monkeypatch):
    """Unreviewed data leaving the platform. The review gate keeps it out of dashboards
    and reports; letting it out as a file a reviewer asked for is fine, letting it out
    silently is not."""
    user = _finance()
    _project, community, _session = _setting(user)
    _vision(monkeypatch, [_attendance_page([(1, "Aisha Bello", "08031234567"), (2, "Musa Yusuf", "08039876543")])])
    extract = AttendanceExtractService.request(
        user,
        {
            "source_images": [str(MediaObjectFactory(created_by=user).id)],
            "community": str(community.id),
            "activity_title": "Deployment of WDC",
            "activity_location": "At their wards",
            "activity_start": "2026-09-10",
        },
    )["data"]

    result = ExportService.render_attendance_extract(user, extract["id"])
    assert result["success"], result
    values = _cells(result["data"]["bytes"])

    assert any(isinstance(v, str) and v.startswith("DRAFT TRANSCRIPTION — NOT COMMITTED") for v in values)
    assert "Aisha Bello" in values
    # Every row traceable to the photograph it was read from.
    ws = load(result["data"]["bytes"])
    header_row = _header_row(ws, "S/No")
    assert [ws.cell(row=header_row, column=c).value for c in range(2, 5)][:2] == ["S/No", "Name"]
    assert "Page" in [cell.value for cell in ws[header_row]]
    assert "Checked" in [cell.value for cell in ws[header_row]]


@TIER_B
def test_the_payment_transcription_totals_the_cells_not_the_header(monkeypatch):
    """The point of the printed total is that it may disagree with the rows, so the
    export sums what the reviewer is looking at."""
    user = _finance()
    _project, community, _session = _setting(user)
    _vision(monkeypatch, [_payment_page([(1, "Aisha Bello", 5000), (2, "Musa Yusuf", 7500)])])
    extract = _park_payment(user, community)

    result = ExportService.render_payment_extract(user, extract["id"])
    assert result["success"], result
    values = _cells(result["data"]["bytes"])

    assert 12500 in values
    assert any(isinstance(v, str) and v.startswith("Transcribed total over 2 row") for v in values)
    # Finance-only, so the NUBAN is written in full — the file exists to be checked
    # against the photograph, which a masked account number defeats.
    assert "0123456700" in values


@TIER_B
def test_a_payment_transcription_is_refused_without_the_payments_role(monkeypatch):
    user = _finance()
    _project, community, _session = _setting(user)
    _vision(monkeypatch, [_payment_page([(1, "Aisha Bello", 5000)])])
    extract = _park_payment(user, community)

    stranger = user_with_permissions(Permission.MANAGE_REPORTS)

    assert ExportService.render_payment_extract(stranger, extract["id"])["error_code"] == "FORBIDDEN"


def test_every_sheet_export_is_audited():
    """W-REP-006's audit class, and W-SYS-002's for the register — an export of either
    sheet is a PII read and has to leave a row."""
    from audit.services import AuditService

    user = _finance()
    _project, _community, session = _setting(user)
    sheet = PaymentService.create_from_session(user, {"attendance_session": session["id"]})["data"]

    assert ExportService.render_attendance_session(user, session["id"])["success"]
    assert ExportService.render_payment_sheet(user, sheet["id"], "xlsx")["success"]

    for entity in ("monitoring.AttendanceSession", "reporting.PaymentSheet"):
        found = AuditService.search(filters={"entity_type": entity, "verb": "export"}, limit=50)["data"]["results"]
        assert found, entity
        assert found[0]["metadata"]["format"] == "xlsx"
