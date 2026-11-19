"""REP-02 Monthly Narrative Report — the two prefill-grids and the sign-off block.

Since phase 38 the grids roll up the month's **approved activity reports**: one
activities row per report, indicator rows summed from them (targets stay the
author's to set), and the month's approved weekly reports carried as narrative
context. A grid cell is still edited through the same justification machinery as
a scalar prefilled value (W-REP-005).
"""

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import FactsState
from reporting.services import ReportService

from .field_helpers import approved_activity_report

pytestmark = pytest.mark.django_db

# A calendar month — the cadence REP-02 reports on.
PERIOD = {"period_start": "2026-09-01", "period_end": "2026-09-30"}
WEEK = ("2026-09-07", "2026-09-13")


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    call_command("seed_form_schemas", verbosity=0)


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
        Permission.REVIEW_SUBMISSIONS,
    )


def _project_month(user):
    """A project-month with one approved activity report: 3 participants (2 women,
    one of them with a disability; 1 man), ₦20,000 budgeted and spent."""
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    report = approved_activity_report(
        project, community, title="Household sensitisation", start="2026-09-10", end="2026-09-10", period=WEEK, nd_female=1, d_female=1, nd_male=1, budgeted=20000, spent=20000
    )
    return project, community, report, None


def _report(user, project, **overrides):
    result = ReportService.create_report(user, "monthly", {"project": str(project.id), **PERIOD, **overrides})
    assert result["success"], result
    return ReportService.get_report(user, result["data"]["id"], template="monthly")["data"]


def _grid(report, path):
    return next(g for g in report["grids"] if g["path"] == path)


# --- Basic info + sections -------------------------------------------------- #
def test_monthly_prefills_basic_info_and_declares_five_prose_sections():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    prefill = {r["path"]: r for r in report["prefill"]}

    assert report["facts_state"] == FactsState.READY
    assert prefill["basic_info.program_name"]["value"] == "Kano Measles Campaign"
    assert prefill["basic_info.reporting_month"]["value"] == "September 2026"
    assert prefill["basic_info.location"]["value"] == "Unguwar Rimi"
    # Submission date is the author's to state — nothing computes it.
    assert prefill["basic_info.submission_date"]["manual"] is True
    assert [s["key"] for s in report["sections"]] == ["introduction", "outcomes", "challenges", "lessons_learned", "recommendations_next_steps", "program_performance", "photos_materials"]


# --- Activities grid -------------------------------------------------------- #
def test_activities_grid_carries_each_activitys_participant_count():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    grid = _grid(_report(user, project), "activities.rows")

    assert [c["key"] for c in grid["columns"]] == ["activity", "community_name", "start_date", "status", "participants", "activity_description"]
    assert len(grid["rows"]) == 1
    cells = grid["rows"][0]["cells"]
    assert cells["activity"]["value"] == "Household sensitisation"
    assert cells["community_name"]["value"] == "Unguwar Rimi"
    assert cells["start_date"]["value"] == "2026-09-10"
    assert cells["status"]["value"] == "completed"
    assert cells["participants"]["value"] == 3
    assert cells["activity_description"]["value"].startswith("A dialogue with caregivers")
    assert grid["rows"][0]["label"] == "Household sensitisation"


# --- program_performance (acceptance) --------------------------------------- #
def test_performance_rows_sum_the_months_approved_activity_reports_only():
    """An activity report still in review contributes nothing; approving it makes
    its figures appear on the achieved side (§7.5, W-DASH-040). Targets have no
    source in an activity report and stay the author's to set."""
    user = _author()
    project, community, _report_, _ = _project_month(user)
    pending = approved_activity_report(project, community, title="Market day outreach", start="2026-09-18", end="2026-09-18", period=("2026-09-14", "2026-09-20"), nd_male=4, approve=False)

    by_indicator = {r["cells"]["indicator"]["value"]: r["cells"] for r in _grid(_report(user, project), "program_performance.rows")["rows"]}
    assert by_indicator["Activities reported"]["achieved"]["value"] == 1
    assert by_indicator["Activities completed"]["achieved"]["value"] == 1
    assert by_indicator["Participants reached"]["achieved"]["value"] == 3
    assert by_indicator["Participants — female"]["achieved"]["value"] == 2
    assert by_indicator["Participants with a special need"]["achieved"]["value"] == 1
    assert by_indicator["Amount spent (₦)"]["achieved"]["value"] == 20000
    assert by_indicator["Activities reported"]["target"]["value"] is None
    assert "Market day outreach" not in by_indicator

    assert ReportService.approve(user, pending.id, template="activity")["success"]

    after = {r["cells"]["indicator"]["value"]: r["cells"] for r in _grid(_report(user, project), "program_performance.rows")["rows"]}
    assert after["Activities reported"]["achieved"]["value"] == 2
    assert after["Participants reached"]["achieved"]["value"] == 7
    assert after["Participants — male"]["achieved"]["value"] == 5
    assert after["Market day outreach"]["achieved"]["value"] == 4


def test_a_per_activity_target_has_no_source_and_stays_blank():
    """No activity report carries a target, so the activity rows offer only the
    achieved side; the target is the author's to supply."""
    user = _author()
    project, _community, _report_, _ = _project_month(user)
    rows = {r["cells"]["indicator"]["value"]: r["cells"] for r in _grid(_report(user, project), "program_performance.rows")["rows"]}

    assert rows["Household sensitisation"]["target"]["value"] is None
    assert rows["Household sensitisation"]["achieved"]["value"] == 3
    assert rows["Participants reached"]["achieved"]["value"] == 3


# --- The weekly reports of the month ride along (phase 38) ------------------ #
def _approved_weekly(user, project, scope=None):
    created = ReportService.create_report(user, "weekly", {"project": str(project.id), "period_start": WEEK[0], "period_end": WEEK[1], "scope": scope or {}})
    assert created["success"], created
    ReportService.update_report(user, created["data"]["id"], {"sections": {"successes": {"text": "<p>Caregivers welcomed the evening visits.</p>"}}}, template="weekly")
    assert ReportService.submit_for_review(user, created["data"]["id"], template="weekly")["success"]
    assert ReportService.approve(user, created["data"]["id"], template="weekly")["success"]
    return created["data"]["id"]


def test_the_monthly_carries_the_months_approved_weekly_reports_as_context():
    user = _author()
    project, community, _report_, _ = _project_month(user)
    weekly_id = _approved_weekly(user, project)
    draft = ReportService.create_report(user, "weekly", {"project": str(project.id), "period_start": "2026-09-14", "period_end": "2026-09-20"})["data"]

    document = _report(user, project)["facts"]["document"]
    assert document["builder_version"] == "monthly.v2"
    assert document["sources"]["weekly_report_count"] == 1
    entry = document["weekly_reports"][0]
    assert (entry["id"], entry["template"], entry["scope_label"]) == (weekly_id, "weekly", "Whole project")
    assert entry["sections"]["successes"] == "Caregivers welcomed the evening visits."
    assert draft["id"] not in {w["id"] for w in document["weekly_reports"]}  # drafting: not approved
    assert document["basic_info"]["location"] == "Unguwar Rimi"
    assert document["meta"]["sources"] == ["rep05", "rep01", "mon02"]


def test_a_weekly_about_other_communities_stays_out_of_a_community_monthly():
    """A project-wide weekly always meets a monthly's scope; a community weekly meets
    it only when the communities intersect."""
    user = _author()
    project, community, _report_, _ = _project_month(user)
    other = make_community(project=project, ward=WardFactory(), settlement_name="Sabon Gari")
    approved_activity_report(project, other, title="Sabon Gari dialogue", start="2026-09-09", end="2026-09-09", period=WEEK, nd_female=2)
    project_wide = _approved_weekly(user, project)
    theirs = _approved_weekly(user, project, scope={"communities": [str(other.id)]})
    ours = _approved_weekly(user, project, scope={"community": str(community.id)})

    document = ReportService.create_report(user, "monthly", {"project": str(project.id), **PERIOD, "scope": {"communities": [str(community.id)]}})["data"]["facts"]["document"]
    assert {w["id"] for w in document["weekly_reports"]} == {project_wide, ours}
    assert theirs not in {w["id"] for w in document["weekly_reports"]}
    assert [r["community"] for r in document["reports"]] == ["Unguwar Rimi"]
    assert document["scope"]["label"] == "Unguwar Rimi"


# --- Grid cell edits ride the scalar machinery (W-REP-005) ------------------ #
def test_a_grid_cell_edit_requires_a_justification_and_keeps_the_computed_value():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    path = _grid(report, "program_performance.rows")["rows"][0]["cells"]["achieved"]["path"]

    refused = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": path, "value": 44}]}, template="monthly")
    assert (refused["success"], refused["error_code"]) == (False, "VALIDATION_ERROR")

    accepted = ReportService.update_report(
        user,
        report["id"],
        {"prefill_overrides": [{"path": path, "value": 44, "justification": "Two teams' sheets were entered after the monthly cut-off."}]},
        template="monthly",
    )
    assert accepted["success"], accepted
    cell = _grid(accepted["data"], "program_performance.rows")["rows"][0]["cells"]["achieved"]
    assert (cell["value"], cell["deterministic_value"], cell["edited"]) == (44, 1, True)  # row 0: "Activities reported" = 1
    assert "monthly cut-off" in cell["justification"]


def test_an_unknown_grid_cell_path_is_rejected():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)

    for bad in ("program_performance.rows.0.nonsense", "program_performance.rows.notanindex.achieved", "activities.rows.0"):
        result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": bad, "value": 1, "justification": "x"}]}, template="monthly")
        assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR"), bad


def test_a_negative_grid_cell_is_rejected():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    path = _grid(report, "program_performance.rows")["rows"][0]["cells"]["target"]["path"]

    result = ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": path, "value": -1, "justification": "typo"}]}, template="monthly")
    assert (result["success"], result["error_code"]) == (False, "VALIDATION_ERROR")


def test_a_justified_grid_cell_grounds_that_number_in_prose():
    """The post-check must accept a figure the report itself now asserts."""
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    path = _grid(report, "program_performance.rows")["rows"][0]["cells"]["achieved"]["path"]

    ReportService.update_report(user, report["id"], {"prefill_overrides": [{"path": path, "value": 44, "justification": "Late entry."}]}, template="monthly")
    saved = ReportService.update_report(user, report["id"], {"sections": {"outcomes": {"text": "We visited 44 households in the month."}}}, template="monthly")
    assert saved["success"], saved
    outcomes = next(s for s in saved["data"]["sections"] if s["key"] == "outcomes")
    assert outcomes["flags"] == []


# --- Sign-off block (W-REP-004) --------------------------------------------- #
def test_the_monthly_gate_is_a_sign_off_block_recording_name_and_role():
    """REP-02 `sign_off`: name, role, date — an audited action, never an image."""
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    assert [g["key"] for g in report["gates"]] == ["sign_off"]

    ReportService.submit_for_review(user, report["id"], template="monthly")
    approved = ReportService.approve(user, report["id"], template="monthly", signatory={"name": "Dr. L. Ibrahim", "role": "State Programme Manager"})
    assert approved["success"], approved
    stamp = approved["data"]["approvals"][0]
    assert (stamp["gate"], stamp["signatory_name"], stamp["signatory_role"]) == ("sign_off", "Dr. L. Ibrahim", "State Programme Manager")
    assert stamp["facts_version"] == 1
    assert stamp["at"]
    assert approved["data"]["state"] == "approved"


def test_a_sign_off_without_a_named_signatory_falls_back_to_the_acting_user():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    ReportService.submit_for_review(user, report["id"], template="monthly")

    approved = ReportService.approve(user, report["id"], template="monthly")
    assert approved["data"]["approvals"][0]["signatory_name"] == approved["data"]["approvals"][0]["user_name"]


def test_monthly_exports_an_approved_pdf():
    user = _author()
    project, _community, _row, _day = _project_month(user)
    report = _report(user, project)
    ReportService.submit_for_review(user, report["id"], template="monthly")
    ReportService.approve(user, report["id"], template="monthly")

    pdf = ReportService.export_pdf(user, report["id"], template="monthly")
    assert pdf["success"], pdf
    assert pdf["data"]["bytes"][:5] == b"%PDF-"
