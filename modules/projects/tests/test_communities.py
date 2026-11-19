"""Community mapping: duplicate guard, geo scoping, reference-count (MOB-04, W-SYS-021/022)."""

import pytest
from django.db.models import ProtectedError

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, user_with_permissions
from projects.services import CommunityService
from refdata.tests.factories import StateFactory, WardFactory

from .factories import ProjectFactory, cover_states, make_community

pytestmark = pytest.mark.django_db


def _mapper():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)


def _payload(ward, **kw):
    return {"state": ward.lga.state_id, "lga": ward.lga_id, "ward": ward.id, "settlement_name": kw.pop("settlement_name", "Kofar Wambai"), **kw}


def _project_covering(ward):
    """A project that declares the ward's state, as a real one must (W-SYS-023)."""
    project = ProjectFactory()
    cover_states(project, ward.lga.state)
    return project


def test_create_requires_edit_permission():
    ward = WardFactory()
    assert CommunityService.create_community(UserFactory(), _project_covering(ward).id, _payload(ward))["error_code"] == "FORBIDDEN"


def test_create_community_happy_with_children():
    mapper = _mapper()
    ward = WardFactory()
    project = _project_covering(ward)
    data = _payload(ward, estimated_population=1200, influencers=[{"name": "Chief"}], organizations=[{"org_name": "CBO A", "org_type": "cbo"}])
    res = CommunityService.create_community(mapper, project.id, data)
    assert res["success"] and res["http_status"] == 201
    assert len(res["data"]["influencers"]) == 1
    assert len(res["data"]["organizations"]) == 1


def test_community_outside_the_projects_states_is_refused():
    """W-SYS-023: a project's declared footprint is the boundary for its mapping."""
    mapper = _mapper()
    ward = WardFactory()
    elsewhere = WardFactory()  # its own state, which the project does not cover
    project = _project_covering(ward)

    res = CommunityService.create_community(mapper, project.id, _payload(elsewhere))
    assert res["success"] is False
    assert res["error_code"] == "VALIDATION_ERROR"
    # The refusal names what *would* be accepted — "wrong state" alone is a dead end.
    assert ward.lga.state.name_en in res["message"]


def test_project_with_no_declared_states_refuses_mapping():
    """The empty set fails closed, not open (W-SYS-023)."""
    mapper = _mapper()
    ward = WardFactory()
    res = CommunityService.create_community(mapper, ProjectFactory().id, _payload(ward))
    assert res["success"] is False
    assert "no states assigned" in res["message"]


def test_duplicate_guard_same_settlement_ward_in_project():
    mapper = _mapper()
    ward = WardFactory()
    project = _project_covering(ward)
    assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Dutse"))["success"]

    dup = CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Dutse"))
    assert dup["error_code"] == "DUPLICATE"
    # Phase 52: a hard block — there is no override, and the refusal names the
    # community that already holds the place.
    assert dup["data"]["existing"]


def test_duplicate_guard_ignores_case_and_spacing():
    """Two people typing one village are one village (phase 52)."""
    mapper = _mapper()
    ward = WardFactory()
    project = _project_covering(ward)
    assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Unguwar Rimi"))["success"]
    for typed in ("unguwar rimi", "  Unguwar   Rimi ", "UNGUWAR RIMI"):
        assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name=typed))["error_code"] == "DUPLICATE"


def test_same_name_in_another_ward_is_not_a_duplicate():
    mapper = _mapper()
    ward = WardFactory()
    other = WardFactory(lga=ward.lga)
    project = _project_covering(ward)
    assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Dutse"))["success"]
    assert CommunityService.create_community(mapper, project.id, _payload(other, settlement_name="Dutse"))["success"]


def test_renaming_onto_an_existing_community_is_refused():
    mapper = _mapper()
    ward = WardFactory()
    project = _project_covering(ward)
    assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Dutse"))["success"]
    other = CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Gidan Kwano"))["data"]
    res = CommunityService.update_community(mapper, other["id"], {"settlement_name": "dutse"})
    assert res["error_code"] == "DUPLICATE"


def test_duplicate_guard_scoped_to_project():
    mapper = _mapper()
    ward = WardFactory()
    p1, p2 = _project_covering(ward), _project_covering(ward)
    assert CommunityService.create_community(mapper, p1.id, _payload(ward, settlement_name="Dutse"))["success"]
    # Same settlement+ward in a DIFFERENT project is not a duplicate.
    assert CommunityService.create_community(mapper, p2.id, _payload(ward, settlement_name="Dutse"))["success"]


def test_list_respects_geo_scope():
    viewer = UserFactory()
    state_a = StateFactory()
    ward_a = WardFactory(lga__state=state_a)
    ward_b = WardFactory()
    ca = make_community(ward=ward_a, settlement_name="A")
    make_community(ward=ward_b, settlement_name="B")
    assign_geo_scope(viewer, state_id=state_a.id)

    ids = {c["id"] for c in CommunityService.list_communities(viewer)["data"]}
    assert str(ca.id) in ids
    assert len(ids) == 1  # only the scoped state's community


def test_community_reference_blocks_geo_hard_delete():
    # projects.apps.ready registered the checker: a state with a community is "referenced".
    community = make_community()
    state = community.state  # FK access — no direct refdata.models import
    with pytest.raises(ProtectedError):
        state.delete()  # PROTECT at the DB level
    from refdata.services import reference_count

    assert reference_count(state) >= 1  # checker sees the community


def test_names_by_ids_resolves_communities_in_one_query(django_assert_num_queries):
    """The read seam `forms_engine.display` uses to name a `community` reference."""
    first = make_community(settlement_name="Kwanar Dawaki")
    second = make_community(settlement_name="Rurum")

    with django_assert_num_queries(1):
        got = CommunityService.names_by_ids([first.id, second.id, first.id])

    assert got == {str(first.id): "Kwanar Dawaki", str(second.id): "Rurum"}


def test_names_by_ids_tolerates_junk_and_unknown_ids():
    assert CommunityService.names_by_ids([]) == {}
    assert CommunityService.names_by_ids([None, ""]) == {}
    assert CommunityService.names_by_ids(["0190f3a1-77c4-7a3d-9f10-b2e5cc001111"]) == {}


def test_the_database_refuses_a_duplicate_the_service_did_not_see():
    """The constraint is the backstop for two writers racing (phase 52)."""
    from django.db import IntegrityError, transaction

    from common.db import assert_constraints
    from projects.models import Community

    mapper = _mapper()
    ward = WardFactory()
    project = _project_covering(ward)
    assert CommunityService.create_community(mapper, project.id, _payload(ward, settlement_name="Dutse Makaranta"))["success"]
    with pytest.raises(IntegrityError), transaction.atomic():
        Community.objects.create(project=project, state_id=ward.lga.state_id, lga_id=ward.lga_id, ward=ward, settlement_name="  dutse   MAKARANTA ")
        assert_constraints()
