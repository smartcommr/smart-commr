"""Roll-up generation (phase 38, W-REP-012): the scope a weekly or monthly is
generated over, the source preview the create dialog reads, the staleness signal
the editor shows, and the gallery order that puts the Activity Report first.

Service-level, like the rest of the suite; the route is pinned in
test_report_endpoints.
"""

import uuid

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from projects.services import CommunityService
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from reporting.models import ReportInstance
from reporting.services import ReportService

from .field_helpers import approved_activity_report, worker

pytestmark = pytest.mark.django_db

PERIOD = {"period_start": "2026-08-01", "period_end": "2026-08-07"}


@pytest.fixture(autouse=True)
def seeded_reporting_schemas(db):
    call_command("seed_form_schemas", verbosity=0)


def _author():
    return user_with_permissions(Permission.MANAGE_REPORTS, Permission.APPROVE_REPORTS, Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)


def _project():
    project = ProjectFactory(name="Kano Polio Mobilization")
    a = make_community(project=project, ward=WardFactory(), settlement_name="Unguwar Rimi")
    b = make_community(project=project, ward=WardFactory(), settlement_name="Sabon Gari")
    return project, a, b


def _geo(user, project, community):
    row = next(c for c in CommunityService.list_communities(user, project_id=str(project.id))["data"] if c["id"] == str(community.id))
    return row["state"], row["lga"]


def _create(user, project, template="weekly", **extra):
    return ReportService.create_report(user, template, {"project": str(project.id), **PERIOD, **extra})


# --- Gallery order ----------------------------------------------------------- #
def test_the_activity_report_is_the_first_card_and_the_roll_ups_follow():
    """What the field files comes first; the two reports generated from it next."""
    gallery = ReportService.templates(_author())["data"]
    assert [row["template"] for row in gallery] == ["activity", "weekly", "monthly", "project_synthesis", "handover"]
    by_template = {row["template"]: row for row in gallery}
    assert by_template["weekly"]["rollup"] is True and by_template["monthly"]["rollup"] is True
    assert by_template["activity"]["rollup"] is False and by_template["handover"]["rollup"] is False


# --- Scope validation and labelling ------------------------------------------ #
def test_a_whole_project_roll_up_carries_the_default_label_and_no_community():
    user = _author()
    project, _a, _b = _project()
    created = _create(user, project)
    assert created["success"], created
    assert created["data"]["scope"] == {"label": "Whole project"}
    assert created["data"]["community"] is None


def test_one_community_pins_the_fk_and_keeps_the_legacy_key():
    """The community-hub Reports tab still sends `scope.community`; it must keep
    working, and a single community still denormalises to the FK."""
    user = _author()
    project, a, _b = _project()
    created = _create(user, project, scope={"community": str(a.id)})
    assert created["success"], created
    assert created["data"]["scope"] == {"communities": [str(a.id)], "community": str(a.id), "label": "Unguwar Rimi"}
    assert created["data"]["community"]["name"] == "Unguwar Rimi"
    assert [r["id"] for r in ReportService.list_reports(user, "weekly", {"community": str(a.id)})["data"]] == [created["data"]["id"]]


def test_several_communities_are_labelled_and_set_no_fk():
    user = _author()
    project, a, b = _project()
    created = _create(user, project, scope={"communities": [str(b.id), str(a.id)]})
    assert created["success"], created
    assert created["data"]["scope"]["communities"] == sorted([str(a.id), str(b.id)])
    assert created["data"]["scope"]["label"] == "2 communities: Sabon Gari, Unguwar Rimi"
    assert "community" not in created["data"]["scope"]
    assert created["data"]["community"] is None
    # Listed under either community.
    for community in (a, b):
        assert [r["id"] for r in ReportService.list_reports(user, "weekly", {"community": str(community.id)})["data"]] == [created["data"]["id"]]


def test_lga_state_and_officer_scopes_are_resolved_and_named():
    user = _author()
    project, a, _b = _project()
    officer = worker()
    approved_activity_report(project, a, filer=officer, nd_female=2)
    state, lga = _geo(user, project, a)

    by_lga = _create(user, project, scope={"lga": lga})
    assert by_lga["success"], by_lga
    assert by_lga["data"]["scope"]["lga"] == lga and by_lga["data"]["scope"]["label"].startswith("LGA: ")

    by_state = _create(user, project, scope={"state": state, "submitted_by": str(officer.pk)})
    assert by_state["success"], by_state
    assert by_state["data"]["scope"]["state"] == state
    assert by_state["data"]["scope"]["label"].startswith("State: ") and by_state["data"]["scope"]["label"].endswith("· Officer: Amina Yusuf")
    assert by_state["data"]["facts"]["document"]["participants"]["total"] == 2


def test_out_of_reach_or_contradictory_scopes_are_refused():
    user = _author()
    project, a, _b = _project()
    stranger = make_community(project=ProjectFactory(name="Another programme"), ward=WardFactory(), settlement_name="Elsewhere")
    state, lga = _geo(user, project, a)

    assert _create(user, project, scope={"communities": [str(stranger.id)]})["error_code"] == "NOT_FOUND"
    assert _create(user, project, scope={"community": str(uuid.uuid4())})["error_code"] == "NOT_FOUND"
    assert _create(user, project, scope={"lga": str(uuid.uuid4())})["error_code"] == "NOT_FOUND"
    assert _create(user, project, scope={"state": state, "lga": lga})["error_code"] == "VALIDATION_ERROR"
    assert _create(user, project, scope={"state": "not-a-uuid"})["error_code"] == "VALIDATION_ERROR"
    # A web author who never filed from the field is not an officer scope.
    assert _create(user, project, scope={"submitted_by": str(user.pk)})["error_code"] == "NOT_FOUND"
    # Stray keys never become claims in the facts.
    created = _create(user, project, scope={"tracker_row": "x", "templates": ["weekly"]})
    assert created["success"] and created["data"]["scope"] == {"label": "Whole project"}
    assert ReportInstance.objects.filter(project=project).count() == 1


# --- Source preview ---------------------------------------------------------- #
def test_the_preview_counts_what_a_roll_up_would_digest():
    user = _author()
    project, a, b = _project()
    approved_activity_report(project, a, nd_female=2)
    approved_activity_report(project, a, title="Second dialogue", start="2026-08-05", end="2026-08-05", nd_male=1, approve=False)

    whole = ReportService.source_preview(user, "weekly", {"project": str(project.id), **PERIOD})
    assert whole["success"], whole
    assert whole["data"] == {
        "template": "weekly",
        "scope_label": "Whole project",
        "approved": 1,
        "in_review": 1,
        "communities_in_scope": 2,
        "communities_reporting": 1,
        "by_community": [{"id": str(b.id), "name": "Sabon Gari", "approved": 0}, {"id": str(a.id), "name": "Unguwar Rimi", "approved": 1}],
    }
    narrowed = ReportService.source_preview(user, "weekly", {"project": str(project.id), **PERIOD, "communities": f"{b.id}"})
    assert (narrowed["data"]["approved"], narrowed["data"]["communities_in_scope"], narrowed["data"]["scope_label"]) == (0, 1, "Sabon Gari")
    # Another week: nothing.
    empty = ReportService.source_preview(user, "weekly", {"project": str(project.id), "period_start": "2026-08-08", "period_end": "2026-08-14"})
    assert (empty["data"]["approved"], empty["data"]["in_review"]) == (0, 0)


def test_the_preview_refuses_what_create_would_refuse():
    user = _author()
    project, _a, _b = _project()
    assert ReportService.source_preview(user, "activity", {"project": str(project.id), **PERIOD})["error_code"] == "NOT_FOUND"
    assert ReportService.source_preview(user, "weekly", {"project": str(project.id), "period_start": "2026-08-07", "period_end": "2026-08-01"})["error_code"] == "VALIDATION_ERROR"
    assert ReportService.source_preview(user, "weekly", {"project": str(project.id)})["error_code"] == "VALIDATION_ERROR"
    assert ReportService.source_preview(user, "weekly", {"project": str(project.id), **PERIOD, "lga": str(uuid.uuid4())})["error_code"] == "NOT_FOUND"
    outsider = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assert ReportService.source_preview(outsider, "weekly", {"project": str(project.id), **PERIOD})["error_code"] == "FORBIDDEN"


# --- Staleness --------------------------------------------------------------- #
def test_the_editor_learns_when_activity_reports_were_approved_after_the_facts():
    user = _author()
    project, a, _b = _project()
    approved_activity_report(project, a, nd_female=2)
    created = _create(user, project)
    assert created["data"]["sources_current"] == {"matched": 1, "in_facts": 1, "new": 0}

    approved_activity_report(project, a, title="Second dialogue", start="2026-08-05", end="2026-08-05", nd_male=1)
    stale = ReportService.get_report(user, created["data"]["id"], template="weekly")["data"]
    assert stale["sources_current"] == {"matched": 2, "in_facts": 1, "new": 1}

    assert ReportService.regenerate_facts(user, created["data"]["id"], template="weekly")["success"]
    fresh = ReportService.get_report(user, created["data"]["id"], template="weekly")["data"]
    assert fresh["sources_current"] == {"matched": 2, "in_facts": 2, "new": 0}
    assert fresh["facts_version"] == 2

    # Once approved the report is frozen; the signal has nothing to ask for.
    assert ReportService.submit_for_review(user, created["data"]["id"], template="weekly")["success"]
    assert ReportService.approve(user, created["data"]["id"], template="weekly")["success"]
    assert ReportService.get_report(user, created["data"]["id"], template="weekly")["data"]["sources_current"] is None


def test_the_signal_is_only_for_generated_roll_ups():
    user = _author()
    project, a, _b = _project()
    activity = approved_activity_report(project, a, nd_female=2)
    assert ReportService.get_report(user, activity.id, template="activity")["data"]["sources_current"] is None
