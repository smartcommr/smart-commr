"""Project visibility (phase 53): a user sees only the projects they are assigned
to, and the data that belongs to them; super admins see everything."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, make_super_admin, user_with_permissions
from projects.services import CommunityService, ProjectService
from refdata.tests.factories import StateFactory

from .factories import ProjectFactory, make_community

pytestmark = [pytest.mark.django_db, pytest.mark.project_scoped]


def _ids(result):
    return {row["id"] for row in result["data"]}


def test_the_list_shows_only_assigned_projects():
    mine, other = ProjectFactory(), ProjectFactory()
    user = UserFactory()
    assign_to_project(user, mine.id)
    assert _ids(ProjectService.list_projects(user)) == {str(mine.id)}
    assert str(other.id) not in _ids(ProjectService.list_projects(user))


def test_a_user_assigned_to_nothing_sees_nothing():
    ProjectFactory()
    assert ProjectService.list_projects(UserFactory())["data"] == []


def test_opening_an_unassigned_project_is_forbidden():
    project = ProjectFactory()
    res = ProjectService.get_project(UserFactory(), project.id)
    assert res["error_code"] == "FORBIDDEN"
    assert "permission" in res["message"]


def test_editing_an_unassigned_project_is_forbidden_even_with_manage_projects():
    project = ProjectFactory()
    pm = user_with_permissions(Permission.MANAGE_PROJECTS)
    assert ProjectService.update_project(pm, project.id, {"name": "Renamed"})["error_code"] == "FORBIDDEN"


def test_super_admins_see_every_project():
    a, b = ProjectFactory(), ProjectFactory()
    holder = make_super_admin()
    for admin in (UserFactory(is_superuser=True), holder):
        assert {str(a.id), str(b.id)} <= _ids(ProjectService.list_projects(admin))
        assert ProjectService.get_project(admin, a.id)["success"]


def test_the_creator_of_a_project_is_assigned_to_it():
    pm = user_with_permissions(Permission.MANAGE_PROJECTS)
    created = ProjectService.create_project(pm, {"name": "Fresh", "state_ids": [StateFactory().id]})
    assert ProjectService.get_project(pm, created["data"]["id"])["success"]


def test_communities_follow_their_project():
    mine, other = ProjectFactory(), ProjectFactory()
    here, there = make_community(project=mine), make_community(project=other, settlement_name="Elsewhere")
    user = UserFactory()
    assign_to_project(user, mine.id)

    assert _ids(CommunityService.list_communities(user)) == {str(here.id)}
    assert CommunityService.get_community(user, here.id)["success"]
    assert CommunityService.get_community(user, there.id)["error_code"] == "FORBIDDEN"
    assert CommunityService.in_scope(user, here.id)
    assert not CommunityService.in_scope(user, there.id)
    assert CommunityService.in_scope_ids(user, [here.id, there.id]) == {str(here.id)}
