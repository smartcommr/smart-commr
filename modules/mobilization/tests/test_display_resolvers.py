"""Entity resolvers this module registers with forms_engine.display (from ready())."""

import pytest

from forms_engine import display
from identity.enums import Permission
from identity.tests.factories import assign_to_project, user_with_permissions
from mobilization.services import DIPService, dip_day_labels, stakeholder_labels
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory

from .factories import StakeholderFactory

pytestmark = pytest.mark.django_db


def test_stakeholder_labels_resolves_names_in_one_query(django_assert_num_queries):
    community = make_community()
    first = StakeholderFactory(community=community, name="Alhaji Musa")
    second = StakeholderFactory(community=community, name="Hajiya Amina")

    with django_assert_num_queries(1):
        got = stakeholder_labels([first.id, second.id, first.id])

    assert got == {str(first.id): "Alhaji Musa", str(second.id): "Hajiya Amina"}


def test_stakeholder_labels_tolerates_junk():
    assert stakeholder_labels([]) == {}
    assert stakeholder_labels([None, ""]) == {}
    assert stakeholder_labels(["0190f3a1-77c4-7a3d-9f10-b2e5cc001111"]) == {}


def test_dip_day_labels_names_the_settlement_and_the_date():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.REVIEW_SUBMISSIONS)
    ward = WardFactory()
    project = ProjectFactory()
    plan = {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T1"}
    dip = DIPService.create_dip(editor, plan)["data"]
    assign_to_project(editor, project.id)
    day = {"day_date": "2026-09-01", "assigned_to": str(editor.id), "settlement_name": "Zone A", "transport": "walk", "households_planned": 40}
    days = DIPService.save_days(editor, dip["id"], [day])["data"]["days"]

    assert dip_day_labels([days[0]["id"]]) == {days[0]["id"]: "Zone A · 2026-09-01"}


def test_dip_day_labels_tolerates_junk():
    assert dip_day_labels([]) == {}
    assert dip_day_labels(["0190f3a1-77c4-7a3d-9f10-b2e5cc001111"]) == {}


def test_both_entities_are_registered_with_the_display_seam():
    """Proves MobilizationConfig.ready() wired them, not just that they exist."""
    assert display._ENTITY_RESOLVERS["stakeholder"] is stakeholder_labels
    assert display._ENTITY_RESOLVERS["dip_day"] is dip_day_labels
