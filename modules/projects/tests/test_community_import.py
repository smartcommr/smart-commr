"""Communities from a spreadsheet (phase 52): template, dry run, commit, and the
duplicate rule applied against the project *and* within the file."""

import io

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.models import Community
from projects.services import CommunityImportService, CommunityService
from refdata.tests.factories import LGAFactory, StateFactory, WardFactory

from .factories import ProjectFactory, cover_states

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _options(db):
    from django.core.management import call_command

    call_command("seed_option_lists", only=["accessibility_status", "security_situation"], verbosity=0)


def _mapper():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)


def _geo():
    state = StateFactory(name_en="Kano")
    lga = LGAFactory(state=state, name_en="Gwarzo")
    ward = WardFactory(lga=lga, name_en="Getso")
    project = ProjectFactory()
    cover_states(project, state)
    return project, ward


def _row(**kw):
    return {"ward": "Getso / Gwarzo / Kano", "community_name": "Unguwar Rimi", **kw}


def test_dry_run_reports_and_writes_nothing():
    project, _ = _geo()
    res = CommunityImportService.import_rows(_mapper(), project.id, [_row()], commit=False)
    assert res["success"], res
    assert res["data"] == {"target": "communities", "total": 1, "valid": 1, "error_count": 0, "errors": [], "committed": False}
    assert not Community.objects.exists()


def test_commit_creates_with_coded_and_numeric_cells():
    project, ward = _geo()
    rows = [
        _row(estimated_population="1,250", accessibility_status="Hard to reach", volunteer_count="3", geo_latitude="11.9", geo_longitude="8.5"),
        {"state": "Kano", "lga": "Gwarzo", "ward": "Getso", "community_name": "Gidan Kwano", "accessibility_status": "accessible"},
    ]
    res = CommunityImportService.import_rows(_mapper(), project.id, rows, commit=True)
    assert res["success"] and res["data"]["committed"] and res["data"]["created"] == 2, res
    rimi = Community.objects.get(settlement_name="Unguwar Rimi")
    assert (rimi.ward_id, rimi.estimated_population, rimi.accessibility_status, rimi.volunteer_count) == (ward.id, 1250, "hard_to_reach", 3)
    assert Community.objects.get(settlement_name="Gidan Kwano").accessibility_status == "accessible"


def test_a_community_already_mapped_is_refused():
    project, ward = _geo()
    CommunityService.create_community(_mapper(), project.id, {"state": ward.lga.state_id, "lga": ward.lga_id, "ward": ward.id, "settlement_name": "Unguwar Rimi"})
    res = CommunityImportService.import_rows(_mapper(), project.id, [_row(community_name="unguwar  RIMI")], commit=True)
    assert res["data"]["committed"] is False
    assert "already mapped" in res["data"]["errors"][0]["error"]
    assert Community.objects.count() == 1


def test_the_same_village_twice_in_one_file_is_refused():
    project, _ = _geo()
    res = CommunityImportService.import_rows(_mapper(), project.id, [_row(), _row(community_name="Unguwar Rimi ")], commit=True)
    assert res["data"]["error_count"] == 1
    assert res["data"]["errors"][0]["row"] == 2
    assert "row 1" in res["data"]["errors"][0]["error"]
    assert not Community.objects.exists()  # all-or-nothing


def test_unknown_geo_bad_numbers_and_unlisted_codes_are_reported_per_row():
    project, _ = _geo()
    rows = [
        _row(ward="Nowhere"),
        _row(community_name="A", estimated_population="many"),
        _row(community_name="B", accessibility_status="by helicopter"),
        _row(community_name=""),
        _row(community_name="C", lga="Dala"),
    ]
    errors = CommunityImportService.import_rows(_mapper(), project.id, rows, commit=False)["data"]["errors"]
    assert [e["row"] for e in errors] == [1, 2, 3, 4, 5]
    assert "not found" in errors[0]["error"]
    assert "whole number" in errors[1]["error"]
    assert "not one of the listed values" in errors[2]["error"]
    assert "community_name is required" in errors[3]["error"]
    assert "does not match" in errors[4]["error"]


def test_a_ward_outside_the_projects_states_is_not_found():
    project, _ = _geo()
    WardFactory(name_en="Elsewhere")  # its own state, not covered
    errors = CommunityImportService.import_rows(_mapper(), project.id, [_row(ward="Elsewhere")], commit=False)["data"]["errors"]
    assert "not found in this project's states" in errors[0]["error"]


def test_import_needs_the_mapping_permission():
    project, _ = _geo()
    assert CommunityImportService.import_rows(UserFactory(), project.id, [_row()], commit=True)["error_code"] == "FORBIDDEN"
    assert CommunityImportService.build_template(UserFactory(), project.id)["error_code"] == "FORBIDDEN"


def test_the_template_offers_the_projects_wards_as_a_dropdown():
    from openpyxl import load_workbook

    project, _ = _geo()
    res = CommunityImportService.build_template(_mapper(), project.id)
    assert res["success"], res
    wb = load_workbook(io.BytesIO(res["data"]["bytes"]))
    assert [c.value for c in wb["communities"][1]][:4] == ["ward", "state", "lga", "community_name"]
    assert wb["wards"]["A2"].value == "Getso / Gwarzo / Kano"
    assert wb["communities"].data_validations.dataValidation  # the ward dropdown is armed


def test_the_template_round_trips_through_the_parser():
    """What the template says is what the importer reads back."""
    from openpyxl import load_workbook

    from common.xlsx_import import parse_upload

    project, _ = _geo()
    wb = load_workbook(io.BytesIO(CommunityImportService.build_template(_mapper(), project.id)["data"]["bytes"]))
    wb["communities"].append(["Getso / Gwarzo / Kano", "", "", "Unguwar Rimi", 1200])
    out = io.BytesIO()
    wb.save(out)
    upload = io.BytesIO(out.getvalue())
    upload.name = "communities.xlsx"
    rows, source = parse_upload(upload)
    assert rows[0]["community_name"] == "Unguwar Rimi" and rows[0]["estimated_population"] == "1200"
    assert CommunityImportService.import_rows(_mapper(), project.id, rows, commit=True)["data"]["created"] == 1
