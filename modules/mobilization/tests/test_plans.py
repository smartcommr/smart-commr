"""Web-owned plan tools (MOB-08/14/15): row validation, prefill, roll-up, finalize."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization import plan_schemas
from mobilization.services import PlanService, PrefillService
from organization.services import OrganizationService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_ORGANIZATION)


# --- row-schema validation addresses (row, column) ------------------------- #

def test_validate_rows_maps_errors_to_row_and_column():
    rows = [
        {"activity": "Outreach", "status": "ongoing"},  # valid
        {"status": "bogus"},  # missing required 'activity' + bad enum 'status'
    ]
    # `kind` opts in the option-list check: the row schema no longer pins the status
    # vocabulary, refdata does (PLAN_OPTION_LISTS).
    errors = plan_schemas.validate_rows(rows, plan_schemas.ROW_SCHEMAS["action"], kind="action")
    assert all(e["row"] == 1 for e in errors)
    cols = {e["column"] for e in errors}
    assert "activity" in cols  # required-missing addressed to its column
    assert "status" in cols  # bad enum addressed to its column


def test_save_draft_persists_with_advisory_errors():
    editor = _editor()
    community = make_community()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": [{"objective": "no activity"}]}, finalize=False)
    assert res["success"] is True
    assert res["data"]["status"] == "draft"
    assert any(e["column"] == "activity" for e in res["data"]["errors"])  # advisory, still saved


def test_finalize_rejected_when_rows_invalid():
    editor = _editor()
    community = make_community()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": [{"objective": "no activity"}]}, finalize=True)
    assert res["error_code"] == "VALIDATION_ERROR"
    assert res["data"]["errors"]


def test_finalize_succeeds_when_valid():
    editor = _editor()
    community = make_community()
    res = PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Outreach", "status": "planned"}], "completed_by": "PO"}, finalize=True)
    assert res["success"] is True
    assert res["data"]["status"] == "final"


def test_plan_write_requires_permission():
    community = make_community()
    assert PlanService.save_plan(UserFactory(), community.id, "action", {"rows": []})["error_code"] == "FORBIDDEN"


def test_org_name_auto_filled():
    editor = _editor()
    OrganizationService.update_profile(editor, {"org_name": "eHealth Africa"})
    community = make_community()
    res = PlanService.get_plan(editor, community.id, "action")
    assert res["data"]["organization_name"] == "eHealth Africa"


# --- MOB-08 status roll-up ------------------------------------------------- #

def test_action_status_rollup_counts():
    editor = _editor()
    community = make_community()
    rows = [{"activity": "A", "status": "planned"}, {"activity": "B", "status": "ongoing"}, {"activity": "C", "status": "ongoing"}, {"activity": "D", "status": "completed"}]
    res = PlanService.save_plan(editor, community.id, "action", {"rows": rows}, finalize=True)
    assert res["data"]["status_rollup"] == {"planned": 1, "ongoing": 2, "completed": 1}


# --- MOB-15 progress chip -------------------------------------------------- #

def test_advocacy_progress_chip():
    editor = _editor()
    community = make_community()
    rows = [
        {"objective": "Funds", "progress_status": "completed", "actual_contribution": 50000},
        {"objective": "Vaccines", "progress_status": "ongoing", "actual_contribution": "20 cartons"},
        {"objective": "Space", "progress_status": "pending"},
    ]
    res = PlanService.save_plan(editor, community.id, "advocacy", {"rows": rows}, finalize=True)
    prog = res["data"]["progress"]
    assert prog["by_status"] == {"pending": 1, "ongoing": 1, "completed": 1}
    assert prog["contributions_total"] == 50000  # only the numeric one summed


# --- MOB-14 → MOB-15 prefill (W-BE-012, W-MOB15-010) ----------------------- #

def test_advocacy_prefill_from_final_mob14_only():
    editor = _editor()
    community = make_community()
    # A DRAFT MOB-14 must NOT feed prefill.
    PlanService.save_plan(editor, community.id, "resource_mobilization", {"rows": [{"objectives": "Draft goal", "stakeholder": "Draft SH"}]}, finalize=False)
    assert PrefillService.advocacy_prefill(editor, community.id)["data"]["objectives"] == []

    # Finalize with distinct + duplicate objectives/stakeholders.
    rows = [
        {"objectives": "Increase RI coverage", "stakeholder": "LGA Chairman"},
        {"objectives": "Increase RI coverage", "stakeholder": "Ward head"},  # dup objective
        {"objectives": "Build cold-chain", "stakeholder": "LGA Chairman"},  # dup stakeholder
    ]
    PlanService.save_plan(editor, community.id, "resource_mobilization", {"rows": rows}, finalize=True)
    data = PrefillService.advocacy_prefill(editor, community.id)["data"]
    assert data["objectives"] == ["Increase RI coverage", "Build cold-chain"]
    assert data["stakeholders"] == ["LGA Chairman", "Ward head"]


def test_unknown_plan_kind_is_not_found():
    editor = _editor()
    community = make_community()
    assert PlanService.get_plan(editor, community.id, "bogus")["error_code"] == "NOT_FOUND"


# --- Export (Excel/CSV rows + PDF context) --------------------------------- #

def test_export_rows_map_codes_and_join_multiselect():
    editor = _editor()
    community = make_community()
    rows = [{"objectives": "Fund RI", "stakeholder": "LGA", "mobilization_strategies": ["meeting", "advocacy"]}]
    PlanService.save_plan(editor, community.id, "resource_mobilization", {"rows": rows}, finalize=True)

    headers, out = PlanService.export_rows(editor, {"community": str(community.id)}, "resource_mobilization")
    assert "Objectives" in headers and "Mobilization strategies" in headers
    assert out[0]["Objectives"] == "Fund RI"
    assert out[0]["Mobilization strategies"] == "Meeting, Advocacy"  # codes → labels, joined


def test_export_rows_empty_when_no_plan():
    editor = _editor()
    community = make_community()
    headers, out = PlanService.export_rows(editor, {"community": str(community.id)}, "advocacy")
    assert out == [] and "Objective" in headers


def test_plan_export_context_status_and_labels():
    editor = _editor()
    community = make_community()
    # `donor_organisation`, not `donor`: the `advocacy_stakeholder_type` list owns the
    # codes now, and `plan_schemas` carried its own shorter spelling.
    PlanService.save_plan(editor, community.id, "advocacy", {"rows": [{"objective": "Funds", "type": "donor_organisation", "progress_status": "ongoing"}]}, finalize=True)
    ctx = PlanService.plan_export_context(editor, community.id, "advocacy")
    assert ctx["success"] is True
    assert ctx["data"]["status"] == "final"
    # Ordered cell list, labelled from refdata rather than from a second copy of the
    # vocabulary — so relabelling an option in the admin UI reaches the PDF.
    first = ctx["data"]["rows"][0]
    assert "Donor organisation" in first  # refdata's label, not the TextChoices copy's
    assert "Ongoing" in first


def test_plan_export_context_missing_plan():
    editor = _editor()
    community = make_community()
    assert PlanService.plan_export_context(editor, community.id, "action")["error_code"] == "NOT_FOUND"


# --- Phase 11: MOB-16/17/18/19 -------------------------------------------- #

def test_deployment_and_comms_finalize_map_multiselect_codes():
    editor = _editor()
    community = make_community()
    # `door_to_door_mobilization`, not `door_to_door`: the codes come from the
    # `communication_channels` option list now. `plan_schemas` used to carry its own
    # spelling — two of them, in fact, disagreeing with each other and with refdata.
    rows = [{"goal": "Reach 5 wards", "engagement_strategy": ["meetings", "mobilization"], "communication_channels": ["radio", "door_to_door_mobilization"]}]
    res = PlanService.save_plan(editor, community.id, "deployment", {"rows": rows}, finalize=True)
    assert res["success"] is True and res["data"]["status"] == "final"
    headers, out = PlanService.export_rows(editor, {"community": str(community.id)}, "deployment")
    # …and the labels come from refdata too, so an admin's relabel reaches the export.
    assert out[0]["Engagement strategy"] == "Meetings, Mobilization"
    assert out[0]["Communication channels"] == "Radio, Door-to-Door Mobilization"


def test_comms_header_dates_persist():
    editor = _editor()
    community = make_community()
    body = {"rows": [{"objectives": "Awareness"}], "activity_title": "RI Drive", "activity_start": "2026-01-01", "activity_end": "2026-03-31"}
    res = PlanService.save_plan(editor, community.id, "comms", body, finalize=True)
    assert res["data"]["activity_title"] == "RI Drive"
    assert res["data"]["activity_start"] == "2026-01-01"


# --- MOB-18 transition prefill (W-BE-012): approved MOB-08 activities only -- #

def test_transition_prefill_returns_final_action_activities_only():
    editor = _editor()
    community = make_community()
    # A DRAFT action plan must NOT feed prefill.
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Draft activity"}]}, finalize=False)
    assert PrefillService.transition_prefill(editor, community.id)["data"]["activities"] == []

    rows = [
        {"activity": "Sensitization meeting", "status": "planned"},
        {"activity": "Sensitization meeting", "status": "ongoing"},  # duplicate → collapsed
        {"activity": "Handover training", "status": "planned"},
    ]
    PlanService.save_plan(editor, community.id, "action", {"rows": rows}, finalize=True)
    data = PrefillService.transition_prefill(editor, community.id)["data"]
    assert data["activities"] == ["Sensitization meeting", "Handover training"]


# --- MOB-19 sustainability fixed-10 invariant + donut --------------------- #

def test_sustainability_seeds_ten_fixed_rows_on_create():
    editor = _editor()
    community = make_community()
    res = PlanService.get_plan(editor, community.id, "sustainability")
    rows = res["data"]["rows"]
    assert len(rows) == 10
    assert [r["area"] for r in rows] == plan_schemas.SUSTAINABILITY_AREA_CODES


def test_sustainability_row_deletion_rejected():
    editor = _editor()
    community = make_community()
    seeded = PlanService.get_plan(editor, community.id, "sustainability")["data"]["rows"]
    res = PlanService.save_plan(editor, community.id, "sustainability", {"rows": seeded[:9]})  # drop one area
    assert res["error_code"] == "VALIDATION_ERROR"
    # Adding an extra (unknown) area is likewise rejected.
    res_add = PlanService.save_plan(editor, community.id, "sustainability", {"rows": seeded + [{"area": "bogus", "readiness_status": "yes"}]})
    assert res_add["error_code"] == "VALIDATION_ERROR"


def test_sustainability_finalize_requires_readiness_per_row():
    editor = _editor()
    community = make_community()
    seeded = PlanService.get_plan(editor, community.id, "sustainability")["data"]["rows"]
    # Draft save with blank readiness is allowed (advisory errors only).
    draft = PlanService.save_plan(editor, community.id, "sustainability", {"rows": seeded}, finalize=False)
    assert draft["success"] is True and draft["data"]["status"] == "draft"
    assert draft["data"]["errors"]  # each blank readiness flagged
    # Finalize is blocked until every row has a readiness status.
    assert PlanService.save_plan(editor, community.id, "sustainability", {"rows": seeded}, finalize=True)["error_code"] == "VALIDATION_ERROR"


def test_sustainability_readiness_donut_counts():
    editor = _editor()
    community = make_community()
    seeded = PlanService.get_plan(editor, community.id, "sustainability")["data"]["rows"]
    statuses = ["yes", "yes", "yes", "partly", "partly", "no", "no", "no", "no", "yes"]
    for row, status in zip(seeded, statuses):
        row["readiness_status"] = status
    res = PlanService.save_plan(editor, community.id, "sustainability", {"rows": seeded}, finalize=True)
    assert res["success"] is True
    assert res["data"]["readiness"] == {"yes": 4, "partly": 2, "no": 4}
