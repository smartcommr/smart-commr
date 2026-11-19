"""Phase 58: the community facts projects contributes to the CoMM-R indicator push."""

import datetime as dt

import pytest
from django.utils import timezone

from projects.enums import CommunityFact
from projects.models import Community
from projects.services import CommunityService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db

OCT = (dt.date(2026, 10, 1), dt.date(2026, 10, 31))


def _mapped_on(community, day):
    Community.objects.filter(pk=community.pk).update(created_at=timezone.make_aware(dt.datetime.combine(day, dt.time(12))))


def _facts(**kwargs):
    return {(f["fact"], f["value"]) for f in CommunityService.approved_indicator_facts(*OCT, **kwargs)}


def test_a_mapped_community_reports_population_volunteers_and_facilities():
    community = make_community(
        estimated_population=1200,
        volunteer_count=4,
        profile={
            "structures": [
                {"structure_type": "health_facilities", "functional": "yes"},
                {"structure_type": "health_facilities", "functional": False},
                {"structure_type": "schools", "functional": "yes"},
            ]
        },
    )
    _mapped_on(community, dt.date(2026, 10, 3))
    assert _facts() == {
        (CommunityFact.MAPPED, 1),
        (CommunityFact.POPULATION, 1200),
        (CommunityFact.VOLUNTEERS, 4),
        (CommunityFact.HF_EXISTING, 2),
        (CommunityFact.HF_FUNCTIONAL, 1),
    }


def test_communities_outside_the_window_or_the_scope_are_not_counted():
    inside = make_community(settlement_name="Inside")
    _mapped_on(inside, dt.date(2026, 10, 5))
    earlier = make_community(settlement_name="Earlier")
    _mapped_on(earlier, dt.date(2026, 9, 30))
    assert [f["community_id"] for f in CommunityService.approved_indicator_facts(*OCT)] == [str(inside.id)]
    assert CommunityService.approved_indicator_facts(*OCT, community_ids=set()) == []


def test_geo_codes_key_a_community_on_its_lga_state_and_project():
    community = make_community()
    codes = CommunityService.geo_codes([community.id])[str(community.id)]
    assert codes == {
        "project_id": str(community.project_id),
        "project_name": community.project.name,
        "lga_code": community.lga.code,
        "state_code": community.state.code,
        "ward_code": community.ward.code,  # phase 61: values are published per settlement
        "settlement_code": "",
        "settlement_name": "Village",
    }
    assert CommunityService.geo_codes([]) == {}
