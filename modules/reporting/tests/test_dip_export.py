"""DIP Excel export (MOB-13): bespoke formatted workbook mirroring the sheet's day-plan section."""

import io

import pytest
from openpyxl import load_workbook

from audit.services import AuditService
from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.enums import SignOffRole
from mobilization.services import DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory
from reporting.services import ExportService

pytestmark = pytest.mark.django_db


def _approved_dip():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)
    ward = WardFactory()
    project = ProjectFactory()
    payload = {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "TEAM-A"}
    created = DIPService.create_dip(editor, payload)
    dip_id = created["data"]["id"]
    assign_to_project(editor, project.id)
    DIPService.save_days(editor, dip_id, [{"day_date": "2026-09-01", "assigned_to": str(editor.id), "settlement_name": "Zone A", "transport": "motorcycle", "households_planned": 45}])
    day_id = DIPService.get_dip(editor, dip_id)["data"]["days"][0]["id"]
    DIPService.save_places(editor, dip_id, [{"day": day_id, "settlement": "Ariaria Primary School", "school_primary": True, "market_type": "weekly", "number_target": 120}])
    DIPService.submit(editor, dip_id)
    DIPService.approve(editor, dip_id, SignOffRole.TEAM_SUPERVISOR)
    return editor, dip_id, ward


def test_render_dip_xlsx_produces_openable_workbook_mirroring_the_sheet():
    editor, dip_id, ward = _approved_dip()
    res = ExportService.render_dip_xlsx(editor, dip_id)
    assert res["success"] is True
    assert res["data"]["content_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert res["data"]["filename"].endswith(".xlsx")
    assert res["data"]["bytes"]

    wb = load_workbook(io.BytesIO(res["data"]["bytes"]))
    ws = wb["DIP"]
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    # Header block: round + geo + team.
    assert "IPD" in text and "2026" in text
    assert ward.lga.name_en in text  # LGA name resolved (not a UUID)
    assert "TEAM-A" in text
    # Transposed day grid: field labels + a day column with the value.
    assert "Number of Households Planned to be visited" in text
    assert "Day 1" in text and "Zone A" in text and "Motorcycle" in text
    # Place-listing table.
    assert "Listing of Important Places to be covered" in text
    assert "Ariaria Primary School" in text
    # Sign-off rendered with the signer's name.
    assert "Team Supervisor" in text
    # Tally sheet is deferred (footnote), never rendered as data.
    assert "Monitoring component" in text


def test_render_dip_xlsx_records_export_audit():
    editor, dip_id, _ = _approved_dip()
    ExportService.render_dip_xlsx(editor, dip_id)
    assert AuditService.exists(entity_type="mobilization.DIPlan", verb="export", metadata__format="xlsx")


def test_render_dip_xlsx_not_found():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    import uuid

    assert ExportService.render_dip_xlsx(editor, uuid.uuid4())["error_code"] == "NOT_FOUND"
