"""Reports, payment sheets and dashboards follow project assignment (phase 53)."""

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import assign_to_project, make_super_admin, user_with_permissions
from monitoring.services import AttendanceService
from projects.tests.factories import ProjectFactory, make_community
from reporting.services import DashboardService, PaymentService, ReportService

pytestmark = [pytest.mark.django_db, pytest.mark.project_scoped]

ATTENDEES = [{"full_name": "Aisha Bello", "sex": "female", "designation": "Ward focal person", "signature_present": True}]


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    call_command("seed_form_schemas", verbosity=0)


def _staff(project):
    user = user_with_permissions(
        Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.MANAGE_PAYMENTS, Permission.EDIT_COMMUNITY_MAPPING, Permission.VIEW_DASHBOARDS
    )
    assign_to_project(user, project.id)
    return user


def _weekly(user, project):
    created = ReportService.create_report(user, "weekly", {"project": str(project.id), "period_start": "2026-08-01", "period_end": "2026-08-07"})
    assert created["success"], created
    return created["data"]["id"]


def _sheet(user, project):
    community = make_community(project=project, settlement_name=f"Village {project.name}")
    session = AttendanceService.create(
        user,
        {"community": str(community.id), "project": str(project.id), "activity_title": "Dialogue", "activity_start": "2026-09-10", "attendees": ATTENDEES},
    )
    assert session["success"], session
    sheet = PaymentService.create_from_session(user, {"attendance_session": session["data"]["id"]})
    assert sheet["success"], sheet
    return sheet["data"]["id"]


def test_reports_on_other_projects_are_hidden_and_refused():
    mine, theirs = ProjectFactory(name="Mine"), ProjectFactory(name="Theirs")
    me, them = _staff(mine), _staff(theirs)
    own, other = _weekly(me, mine), _weekly(them, theirs)

    assert {r["id"] for r in ReportService.list_reports(me, "weekly")["data"]} == {own}
    pool = ReportService.official_pool(me, {"state": "all"})["data"]["reports"]
    assert {r["id"] for r in pool} == {own}
    refused = ReportService.get_report(me, other, template="weekly")
    assert refused["error_code"] == "FORBIDDEN"


def test_payment_sheets_on_other_projects_are_hidden_and_refused():
    mine, theirs = ProjectFactory(name="Mine"), ProjectFactory(name="Theirs")
    me, them = _staff(mine), _staff(theirs)
    own, other = _sheet(me, mine), _sheet(them, theirs)

    assert {s["id"] for s in PaymentService.list_sheets(me)["data"]} == {own}
    assert PaymentService.get_sheet(me, other)["error_code"] == "FORBIDDEN"


def test_a_dashboard_for_another_project_is_refused():
    mine, theirs = ProjectFactory(), ProjectFactory()
    me = _staff(mine)
    assert DashboardService.mobilization(me, mine.id)["success"]
    assert DashboardService.mobilization(me, theirs.id)["error_code"] == "FORBIDDEN"


def test_an_instance_super_admin_sees_every_project():
    mine, theirs = ProjectFactory(name="Mine"), ProjectFactory(name="Theirs")
    own, other = _weekly(_staff(mine), mine), _weekly(_staff(theirs), theirs)
    holder = make_super_admin()

    assert {own, other} <= {r["id"] for r in ReportService.list_reports(holder, "weekly")["data"]}
    assert ReportService.get_report(holder, other, template="weekly")["success"]
    assert DashboardService.mobilization(holder, theirs.id)["success"]
