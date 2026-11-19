"""Plan grids from a spreadsheet (phase 52): every grid's template is generated from
its own definition, rows are appended through the ordinary save, and MOB-19's fixed
areas are updated in place."""

import io

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization import plan_schemas
from mobilization.services import PlanImportService, PlanService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)


@pytest.mark.parametrize("kind", sorted(plan_schemas.ROW_SCHEMAS))
def test_every_plan_has_a_template_headed_by_its_grid_labels(kind):
    from openpyxl import load_workbook

    res = PlanImportService.build_template(_editor(), make_community().id, kind)
    assert res["success"], res
    sheet = load_workbook(io.BytesIO(res["data"]["bytes"])).worksheets[0]
    assert [c.value for c in sheet[1]] == [label for _, label in plan_schemas.PLAN_COLUMNS[kind]]


def test_action_rows_are_appended_by_label_or_code():
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Existing", "status": "planned"}]})
    rows = [{"Activity": "Town hall", "Status": "Ongoing", "Timeline": "Q3"}, {"activity": "Radio jingle", "status": "completed"}]

    dry = PlanImportService.import_rows(editor, community.id, "action", rows, commit=False)
    assert dry["data"]["valid"] == 2 and not dry["data"]["committed"]

    res = PlanImportService.import_rows(editor, community.id, "action", rows, commit=True)
    assert res["data"]["committed"] and res["data"]["created"] == 2, res
    plan = PlanService.get_plan(editor, community.id, "action")["data"]
    assert [r["activity"] for r in plan["rows"]] == ["Existing", "Town hall", "Radio jingle"]
    assert [r["status"] for r in plan["rows"]][1:] == ["ongoing", "completed"]
    assert all(r.get("row_id") for r in plan["rows"])  # identity minted, as on any save


def test_a_multi_value_column_takes_labels_separated_by_semicolons():
    editor, community = _editor(), make_community()
    rows = [{"Objectives": "Fund the clinic", "Mobilization strategies": "Meeting; community dialogue"}]
    res = PlanImportService.import_rows(editor, community.id, "resource_mobilization", rows, commit=True)
    assert res["data"]["committed"], res
    row = PlanService.get_plan(editor, community.id, "resource_mobilization")["data"]["rows"][0]
    assert row["mobilization_strategies"] == ["meeting", "community_dialogue"]


def test_invalid_rows_block_the_whole_file():
    editor, community = _editor(), make_community()
    rows = [{"Activity": "Fine"}, {"Activity": "", "Status": "Ongoing"}, {"Activity": "Odd", "Status": "Sometimes"}]
    res = PlanImportService.import_rows(editor, community.id, "action", rows, commit=True)
    assert not res["data"]["committed"]
    assert sorted({e["row"] for e in res["data"]["errors"]}) == [2, 3]
    assert PlanService.get_plan(editor, community.id, "action")["data"]["rows"] == []


def test_a_finalized_plan_must_be_reopened_first():
    editor, community = _editor(), make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Outreach", "status": "planned"}]}, finalize=True)
    res = PlanImportService.import_rows(editor, community.id, "action", [{"Activity": "More"}], commit=True)
    assert res["error_code"] == "VALIDATION_ERROR"
    assert "Reopen" in res["message"]


def test_sustainability_updates_the_areas_it_names():
    editor, community = _editor(), make_community()
    area = plan_schemas.SUSTAINABILITY_AREA_CODES[0]
    label = dict(plan_schemas.SUSTAINABILITY_AREAS)[area]
    res = PlanImportService.import_rows(editor, community.id, "sustainability", [{"Sustainability area": label, "Readiness": "Partly", "Gap identified": "No budget line"}], commit=True)
    assert res["data"]["committed"], res
    rows = PlanService.get_plan(editor, community.id, "sustainability")["data"]["rows"]
    assert len(rows) == len(plan_schemas.SUSTAINABILITY_AREA_CODES)  # still the fixed ten
    target = next(r for r in rows if r["area"] == area)
    assert (target["readiness_status"], target["gap_identified"]) == ("partly", "No budget line")


def test_import_needs_the_plan_permission():
    community = make_community()
    assert PlanImportService.import_rows(UserFactory(), community.id, "action", [{"Activity": "x"}], commit=True)["error_code"] == "FORBIDDEN"


def test_an_unknown_plan_kind_is_not_found():
    assert PlanImportService.build_template(_editor(), make_community().id, "nonsense")["error_code"] == "NOT_FOUND"
