"""DIP days from a spreadsheet (phase 52): added to a draft plan under the planner's
own rules — a date, a field user on the project (by email), one day per person per date."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPDayImportService, DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = pytest.mark.django_db


def _setting():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, email="planner@test.local")
    ward = WardFactory()
    project = ProjectFactory()
    header = {"project": str(project.id), "round_type": "ipd", "year": 2026, "team_code": "T1"}
    dip = DIPService.create_dip(editor, {**header, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id)})["data"]
    assign_to_project(editor, project.id)
    officer = UserFactory(email="amina@test.local")
    assign_to_project(officer, project.id)
    return editor, officer, dip


def _row(**kw):
    return {
        "Date": "2026-10-12",
        "Field user (email)": "amina@test.local",
        "Settlement": "Zone A",
        "Transport": "Motorcycle",
        "High risk (Yes/No)": "yes",
        "Households planned": "1,040",
        "Important places (; separated)": "Mosque; Market",
        **kw,
    }


def test_days_are_added_with_every_cell_resolved():
    editor, officer, dip = _setting()
    res = DIPDayImportService.import_rows(editor, dip["id"], [_row(), _row(Date="2026-10-13")], commit=True)
    assert res["data"]["committed"] and res["data"]["created"] == 2, res
    days = DIPService.get_dip(editor, dip["id"])["data"]["days"]
    first = next(d for d in days if d["day_date"] == "2026-10-12")
    assert first["assigned_to"]["id"] == str(officer.id)
    assert (first["transport"], first["high_risk"], first["households_planned"], first["important_places"]) == ("motorcycle", True, 1040, ["Mosque", "Market"])


def test_a_person_cannot_be_booked_twice_on_one_date_counting_existing_days():
    editor, officer, dip = _setting()
    DIPService.save_days(editor, dip["id"], [{"day_date": "2026-10-12", "assigned_to": str(officer.id)}])
    res = DIPDayImportService.import_rows(editor, dip["id"], [_row()], commit=True)
    assert not res["data"]["committed"]
    assert "already has a day on this date" in res["data"]["errors"][0]["error"]


def test_unknown_people_bad_dates_and_flags_are_reported():
    editor, _, dip = _setting()
    rows = [_row(**{"Field user (email)": "stranger@test.local"}), _row(Date="next week"), _row(**{"High risk (Yes/No)": "maybe"})]
    errors = DIPDayImportService.import_rows(editor, dip["id"], rows, commit=False)["data"]["errors"]
    assert {e["row"] for e in errors} == {1, 2, 3}
    assert any("not a field user" in e["error"] for e in errors)
    assert any("not a date" in e["error"] for e in errors)
    assert any("Yes or No" in e["error"] for e in errors)


def test_only_a_draft_plan_takes_an_import():
    editor, officer, dip = _setting()
    DIPService.save_days(editor, dip["id"], [{"day_date": "2026-10-01", "assigned_to": str(officer.id)}])
    assert DIPService.submit(editor, dip["id"])["success"]
    assert DIPDayImportService.import_rows(editor, dip["id"], [_row()], commit=True)["error_code"] == "VALIDATION_ERROR"


def test_the_template_lists_the_projects_field_users():
    import io

    from openpyxl import load_workbook

    editor, _, dip = _setting()
    wb = load_workbook(io.BytesIO(DIPDayImportService.build_template(editor, dip["id"])["data"]["bytes"]))
    emails = [row[0].value for row in wb["field users"].iter_rows(min_row=2)]
    assert "amina@test.local" in emails
