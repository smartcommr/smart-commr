"""The official pool — approved reports, their export, and the report chips.

The pool is the set of reports that may leave the platform, so the property under
test is the review gate (architecture §7.5): unapproved instances stay out of the
default list and out of every export, whatever the caller filters by.
"""

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.enums import ReportState
from reporting.services import DashboardService, ExportService, ReportService

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    call_command("seed_form_schemas", verbosity=0)


def _author():
    return user_with_permissions(
        Permission.MANAGE_REPORTS,
        Permission.APPROVE_REPORTS,
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
    )


def _project(user, name="Kano Polio Mobilization"):
    ward = WardFactory()
    project = ProjectFactory(name=name)
    # No activity report: the pool tests count approved instances, and a weekly with
    # nothing to roll up is still a report. The roll-up itself is covered in
    # test_report_facts.
    make_community(project=project, ward=ward, settlement_name="Unguwar Rimi")
    return project


def _weekly(user, project, *, period=("2026-08-01", "2026-08-07"), approve=False, title=""):
    created = ReportService.create_report(
        user,
        "weekly",
        {"project": str(project.id), "period_start": period[0], "period_end": period[1], "title": title},
    )
    assert created["success"], created
    report_id = created["data"]["id"]
    if approve:
        assert ReportService.submit_for_review(user, report_id, template="weekly")["success"]
        assert ReportService.approve(user, report_id, template="weekly", signatory={"name": "L. Ibrahim", "role": "State PM"})["success"]
    return report_id


# --- The pool list ---------------------------------------------------------- #
def test_the_pool_holds_approved_reports_only_by_default():
    user = _author()
    project = _project(user)
    approved = _weekly(user, project, approve=True, title="Week 31")
    draft = _weekly(user, project, period=("2026-08-08", "2026-08-14"))

    pool = ReportService.official_pool(user)
    assert pool["success"], pool
    ids = {report["id"] for report in pool["data"]["reports"]}
    assert approved in ids
    assert draft not in ids
    assert pool["data"]["state"] == ReportState.APPROVED
    assert pool["data"]["count"] == 1


def test_a_state_filter_widens_the_pool_to_the_pipeline():
    user = _author()
    project = _project(user)
    approved = _weekly(user, project, approve=True)
    draft = _weekly(user, project, period=("2026-08-08", "2026-08-14"))

    drafts = ReportService.official_pool(user, {"state": "drafting"})
    assert {r["id"] for r in drafts["data"]["reports"]} == {draft}

    everything = ReportService.official_pool(user, {"state": "all"})
    assert {r["id"] for r in everything["data"]["reports"]} == {approved, draft}


def test_the_pool_filters_by_template_project_and_period():
    user = _author()
    project_a, project_b = _project(user), _project(user, name="Jigawa Measles")
    august = _weekly(user, project_a, approve=True)
    september = _weekly(user, project_b, period=("2026-09-01", "2026-09-07"), approve=True)

    assert {r["id"] for r in ReportService.official_pool(user, {"template": "weekly"})["data"]["reports"]} == {august, september}
    assert ReportService.official_pool(user, {"template": "monthly"})["data"]["count"] == 0
    assert {r["id"] for r in ReportService.official_pool(user, {"project": str(project_a.id)})["data"]["reports"]} == {august}
    # The period filter is an overlap: "reports covering September" includes any
    # report whose period touches the window.
    assert {r["id"] for r in ReportService.official_pool(user, {"period_from": "2026-09-01"})["data"]["reports"]} == {september}
    assert {r["id"] for r in ReportService.official_pool(user, {"period_to": "2026-08-31"})["data"]["reports"]} == {august}


def test_a_multi_community_weekly_is_in_each_of_its_communities_pool():
    """A weekly rolled up over three communities is *about* each of them (phase 38):
    the community filter finds it through `scope.communities`, not only the single
    `scope.community` anchor a one-community report carries."""
    user = _author()
    project = _project(user)
    ward = WardFactory()
    a = make_community(project=project, ward=ward, settlement_name="Sabon Gari")
    b = make_community(project=project, ward=ward, settlement_name="Kofar Mata")
    created = ReportService.create_report(user, "weekly", {"project": str(project.id), "period_start": "2026-08-01", "period_end": "2026-08-07", "scope": {"communities": [str(a.id), str(b.id)]}})
    assert created["success"], created
    report_id = created["data"]["id"]
    assert ReportService.submit_for_review(user, report_id, template="weekly")["success"]
    assert ReportService.approve(user, report_id, template="weekly")["success"]

    for community in (a, b):
        pool = ReportService.official_pool(user, {"community": str(community.id)})["data"]
        assert [r["id"] for r in pool["reports"]] == [report_id], community.settlement_name
        listed = ReportService.list_reports(user, "weekly", {"community": str(community.id)})["data"]
        assert [r["id"] for r in listed] == [report_id]
    # And not in a community it was never about.
    other = make_community(project=project, ward=ward, settlement_name="Tudun Wada")
    assert ReportService.official_pool(user, {"community": str(other.id)})["data"]["reports"] == []


def test_unknown_filters_are_refused_rather_than_ignored():
    user = _author()
    assert ReportService.official_pool(user, {"state": "published"})["error_code"] == "VALIDATION_ERROR"
    assert ReportService.official_pool(user, {"template": "quarterly"})["error_code"] == "NOT_FOUND"


def test_the_pool_is_permission_gated():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS, email="donor@test.local")
    assert ReportService.official_pool(donor)["error_code"] == "FORBIDDEN"


# --- The pool export (W-SYS-031) -------------------------------------------- #
def test_the_export_carries_approved_reports_and_their_provenance():
    user = _author()
    project = _project(user)
    _weekly(user, project, approve=True, title="Week 31")
    _weekly(user, project, period=("2026-08-08", "2026-08-14"))  # draft — must not appear

    result = ExportService.start_export(user, "reports", "csv")
    assert result["success"], result
    assert result["data"]["row_count"] == 1

    headers, rows = ReportService.export_rows(user, {})
    assert "approved_by" in headers
    assert len(rows) == 1
    assert rows[0]["title"] == "Week 31"
    assert rows[0]["project"] == "Kano Polio Mobilization"
    assert rows[0]["approved_by"] == "L. Ibrahim"
    assert rows[0]["facts_version"] == 1


def test_the_export_stays_approved_only_even_when_asked_for_drafts():
    user = _author()
    project = _project(user)
    _weekly(user, project)  # drafting

    assert ReportService.export_count(user, {"state": "all"}) == 0


def test_the_export_resource_is_permission_gated():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS, email="donor@test.local")
    result = ExportService.start_export(donor, "reports", "csv")
    assert (result["success"], result["error_code"]) == (False, "FORBIDDEN")


# --- Report chips ----------------------------------------------------------- #
def test_the_chips_count_instances_by_template_and_state():
    user = _author()
    project = _project(user)
    _weekly(user, project, approve=True)
    _weekly(user, project, period=("2026-08-08", "2026-08-14"))

    chips = DashboardService.reports(user)
    assert chips["success"], chips
    weekly = next(row for row in chips["data"]["by_template"] if row["template"] == "weekly")
    assert (weekly["total"], weekly["approved"], weekly["drafting"]) == (2, 1, 1)
    # Every template in the catalogue is listed, so the pool's shape is visible.
    assert {row["template"] for row in chips["data"]["by_template"]} == {"weekly", "activity", "monthly", "handover", "project_synthesis"}
    assert chips["data"]["by_state"] == {"drafting": 1, "in_review": 0, "approved": 1, "superseded": 0}
    assert chips["data"]["total"] == 2


def test_the_chips_narrow_to_one_project():
    user = _author()
    project_a, project_b = _project(user), _project(user, name="Jigawa Measles")
    _weekly(user, project_a, approve=True)
    _weekly(user, project_b, period=("2026-09-01", "2026-09-07"))

    chips = DashboardService.reports(user, str(project_a.id))
    assert chips["data"]["total"] == 1
    assert chips["data"]["by_state"]["approved"] == 1


def test_the_chips_are_gated_by_the_studios_permissions_not_the_dashboards():
    donor = user_with_permissions(Permission.VIEW_DASHBOARDS, email="donor@test.local")
    assert DashboardService.reports(donor)["error_code"] == "FORBIDDEN"
