"""mob04 materializer: approved Community Mapping submission → Community anchor
(+ influencers, organizations), idempotent, duplicate flagged not blocked
(W-MOB04-010/040). Stub carrier avoids importing workflow.models across layers."""

import uuid
from types import SimpleNamespace

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.models import Community
from projects.services import CommunityService, materialize_community
from refdata.tests.factories import WardFactory

from .factories import ProjectFactory, cover_states

pytestmark = pytest.mark.django_db


def _submission(project, ward, name="Unguwar Rimi", sid=None):
    return SimpleNamespace(
        id=sid or uuid.uuid4(),
        project_id=project.id,
        created_by=UserFactory(),
        payload={
            "state": str(ward.lga.state_id),
            "lga": str(ward.lga_id),
            "ward": str(ward.id),
            "settlement_name": name,
            "estimated_population": 2500,
            "accessibility_status": "accessible",
            "security_situation": "stable",
            "location": {"lat": 11.99, "lng": 8.53, "accuracy_m": 12.5},
            "structures": [{"structure_type": "schools", "description": "Primary school", "functional": True}],
            "road_accessibility": "dry_season_only",
            "influencers": [{"name": "Mai Unguwa", "title_role": "Ward head", "influence_level": "high_influence"}],
            "organizations": [{"org_name": "Rimi Youth CBO", "org_type": "cbo", "active": True}],
            "volunteer_count": 4,
            "priority_needs": {"health": "No clinic"},
        },
    )


def test_materializes_community_with_children():
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)
    materialize_community(sub)

    community = Community.objects.get(source_submission_id=sub.id)
    assert community.settlement_name == "Unguwar Rimi"
    assert community.geo_latitude == 11.99 and community.geo_accuracy_m == 12.5
    assert community.profile["structures"][0]["structure_type"] == "schools"
    assert community.profile["priority_needs"] == {"health": "No clinic"}
    assert community.influencers.count() == 1
    assert community.organizations.count() == 1
    assert community.volunteer_count == 4


def test_materializer_is_idempotent():
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)
    materialize_community(sub)
    materialize_community(sub)  # re-approval path
    assert Community.objects.filter(source_submission_id=sub.id).count() == 1
    assert Community.objects.get(source_submission_id=sub.id).influencers.count() == 1


def test_a_duplicate_capture_resolves_to_the_existing_community(monkeypatch):
    """Phase 52: a community is mapped once per project. A capture that duplicates
    one (approved before the push-time rule, or racing another capture of the same
    village) creates nothing, and the records filed against it are anchored to the
    community that exists."""
    from common import events

    published = []
    monkeypatch.setattr(events, "publish", lambda name, payload: published.append((name, payload)))
    project, ward = ProjectFactory(), WardFactory()
    materialize_community(_submission(project, ward, name="Duplicated"))
    second = _submission(project, ward, name="  duplicated ")
    materialize_community(second)
    communities = Community.objects.filter(project=project, ward=ward)
    assert communities.count() == 1
    assert published[-1][0] == "community.materialized"
    assert published[-1][1]["community"] == str(communities.get().id)
    assert published[-1][1]["source_submission"] == str(second.id)


def test_unresolved_geo_never_raises():
    project = ProjectFactory()
    payload = {"state": str(uuid.uuid4()), "lga": str(uuid.uuid4()), "ward": str(uuid.uuid4()), "settlement_name": "X"}
    sub = SimpleNamespace(id=uuid.uuid4(), project_id=project.id, created_by=UserFactory(), payload=payload)
    materialize_community(sub)  # logs a warning, does not raise
    assert not Community.objects.filter(source_submission_id=sub.id).exists()


def test_serialized_community_carries_its_source_submission():
    """The link a handset needs to recognise the community it mapped itself.

    Its local row is keyed on the capture's client_uuid; `Community.id` is
    minted here, at approval, and no pull carries it before then. Without this
    key the two identifiers never meet, the device treats its own community as
    a new one, and the settlement is listed twice — once "Waiting to send" and
    once "Sent". Same shape as D4: a link only makeable with an identifier one
    side never sees.
    """
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)
    materialize_community(sub)

    community = Community.objects.get(source_submission_id=sub.id)
    assert CommunityService._serialize(community)["source_submission_id"] == str(sub.id)


def test_a_v1_road_answer_lands_in_the_v2_vocabulary():
    """A capture made under mob04 v1 still materializes, folded onto yes/no.

    v1 stays published, so a submission that sat in a device's outbox across the
    v2 release arrives with one of the five old codes and is approved long after.
    The payload keeps its own word — it validated against v1 and must keep
    validating — while the projection speaks the one vocabulary a filter can use.
    """
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)  # payload says "dry_season_only"
    materialize_community(sub)

    community = Community.objects.get(source_submission_id=sub.id)
    assert community.profile["road_accessibility"] == "yes"  # a road, seasonally
    assert sub.payload["road_accessibility"] == "dry_season_only"  # capture untouched


def test_an_unrecognised_road_answer_is_blank_rather_than_no():
    """Free text from before the codes landed says nothing, so it claims nothing."""
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)
    sub.payload["road_accessibility"] = "bad in the rains"
    materialize_community(sub)

    assert Community.objects.get(source_submission_id=sub.id).profile["road_accessibility"] == ""


@pytest.mark.parametrize(
    "captured,stored",
    [
        (["motorcycle", "boat"], ["motorcycle", "boat"]),  # v2 multi-select
        (None, []),                                        # question skipped
        ("", []),
        ("Motorbike, vehicle", ["Motorbike, vehicle"]),    # pre-list free text
    ],
)
def test_transport_means_is_always_a_list(captured, stored):
    """The default was "" while the field was already an array.

    A reader iterating the column got nothing from "" and four characters from a
    stray "boat" — neither an error, which is what made it worth pinning.
    """
    project, ward = ProjectFactory(), WardFactory()
    sub = _submission(project, ward)
    sub.payload["transport_means"] = captured
    materialize_community(sub)

    assert Community.objects.get(source_submission_id=sub.id).profile["transport_means"] == stored


def test_web_crud_normalizes_the_profile_it_is_handed():
    """Both doors write the same vocabulary — the column cannot tell them apart."""
    mapper = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    ward = WardFactory()
    project = ProjectFactory()
    cover_states(project, ward.lga.state)
    res = CommunityService.create_community(
        mapper, project.id,
        {
            "state": ward.lga.state_id, "lga": ward.lga_id, "ward": ward.id,
            "settlement_name": "Kofar Mata",
            "profile": {"road_accessibility": "waterway", "transport_means": "boat"},
        },
    )
    assert res["success"]
    community = Community.objects.get(id=res["data"]["id"])
    assert community.profile == {"road_accessibility": "no", "transport_means": ["boat"]}


def test_a_web_made_community_serializes_a_null_source_submission():
    # No capture behind it, and the device must not read the absence as a match.
    mapper = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    ward = WardFactory()
    project = ProjectFactory()
    cover_states(project, ward.lga.state)
    res = CommunityService.create_community(
        mapper, project.id,
        {"state": ward.lga.state_id, "lga": ward.lga_id, "ward": ward.id, "settlement_name": "Kofar Wambai"},
    )
    assert res["success"]
    assert res["data"]["source_submission_id"] is None
