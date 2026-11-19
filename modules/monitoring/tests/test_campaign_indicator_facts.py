"""
Phase 61: what the campaign tables contribute to the CoMM-R indicators (21–25).

Children immunized come from approved REP-07 tallies, split house-to-house and
out-of-house; absent and non-compliant children from the day's merged REP-06
households. Facts carry the DIP day's place (no community) and its project, and a
requester's pull is cut to its scope.
"""

import datetime as dt

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from monitoring.enums import IndicatorFact
from monitoring.services import MonitoringIndicatorService, materialize_noncompliance, materialize_tally
from projects.tests.factories import ProjectFactory

from .test_campaign_execution import _approved_dip_day, _FakeSubmission, _nc_payload, _tally_payload

pytestmark = pytest.mark.django_db

AUG = (dt.date(2026, 8, 1), dt.date(2026, 8, 31))


def _manager():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS, Permission.MANAGE_MONITORING, Permission.VIEW_DASHBOARDS)


def _by_fact(facts):
    out: dict = {}
    for f in facts:
        out[(f["fact"], f["category"])] = out.get((f["fact"], f["category"]), 0) + f["value"]
    return out


def _absent(n, absent, noncompliant=0, *, resolved=False):
    row = {"household_number": str(n), "children_absent_count": absent, "children_noncompliant_count": noncompliant, "revisited": "no"}
    if resolved:
        row.update({"revisited": "yes", "children_immunized_on_revisit": 1})
    return row


def test_tallies_and_households_become_the_five_campaign_facts():
    user = _manager()
    project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user, project.id))  # 6 in house, 3 out of house
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [_absent(1, 2, resolved=True), _absent(2, 3), _absent(3, 0, noncompliant=4)]), user, project.id))
    # The same household filed again by a later revisit counts once (merged by household number).
    materialize_noncompliance(_FakeSubmission(_nc_payload(day["id"], [_absent(2, 3)]), user, project.id))

    facts = MonitoringIndicatorService.approved_campaign_facts(*AUG)
    assert _by_fact(facts) == {
        (IndicatorFact.CHILDREN_IMMUNIZED, "in_house"): 6,
        (IndicatorFact.CHILDREN_IMMUNIZED, "out_of_house"): 3,
        (IndicatorFact.CHILDREN_NONCOMPLIANT, ""): 4,
        (IndicatorFact.CHILDREN_ABSENT, ""): 5,
        (IndicatorFact.CHILDREN_ABSENT_RESOLVED, ""): 2,
        (IndicatorFact.CHILDREN_ABSENT_PENDING, ""): 3,
    }
    fact = facts[0]
    assert fact["project_id"] == str(project.id) and fact["date"] == dt.date(2026, 8, 3)
    assert fact["place"]["level"] == "ward" and fact["place"]["settlement"] == "Unguwar Rimi"
    assert fact["place"]["ward_code"] and fact["place"]["lga_code"] and fact["place"]["state_code"]
    assert "community_id" not in fact


def test_campaign_facts_respect_the_window():
    user = _manager()
    project, day = _approved_dip_day(user)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user, project.id))
    assert MonitoringIndicatorService.approved_campaign_facts(dt.date(2026, 9, 1), dt.date(2026, 9, 30)) == []


@pytest.mark.project_scoped
def test_a_requester_sees_only_its_projects_campaign_facts():
    user = _manager()
    project = ProjectFactory()
    assign_to_project(user, project.id)
    project, day = _approved_dip_day(user, project=project)
    materialize_tally(_FakeSubmission(_tally_payload(day["id"]), user, project.id))

    outsider = user_with_permissions(Permission.VIEW_DASHBOARDS)
    assert MonitoringIndicatorService.approved_campaign_facts(*AUG, requester=outsider) == []
    assign_to_project(outsider, project.id)
    assert MonitoringIndicatorService.approved_campaign_facts(*AUG, requester=outsider)
    assert MonitoringIndicatorService.approved_campaign_facts(*AUG, requester=UserFactory()) == []
