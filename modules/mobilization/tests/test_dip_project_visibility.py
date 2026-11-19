"""DIPs follow project assignment (phase 53)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, assign_to_project, user_with_permissions
from mobilization.services import DIPService
from projects.tests.factories import ProjectFactory
from refdata.tests.factories import WardFactory

pytestmark = [pytest.mark.django_db, pytest.mark.project_scoped]


def _dip(user, project):
    ward = WardFactory()
    payload = {"project": str(project.id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id), "ward": str(ward.id), "team_code": "T1"}
    res = DIPService.create_dip(user, payload)
    assert res["success"], res
    return res["data"]["id"]


def test_dips_on_other_projects_are_hidden():
    admin = UserFactory(is_superuser=True)
    mine, theirs = ProjectFactory(), ProjectFactory()
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    assign_to_project(editor, mine.id)
    own, other = _dip(editor, mine), _dip(admin, theirs)

    assert {d["id"] for d in DIPService.list_dips(editor)["data"]} == {own}
    assert DIPService.get_dip(editor, own)["success"]
    assert not DIPService.get_dip(editor, other)["success"]
    assert {own, other} <= {d["id"] for d in DIPService.list_dips(admin)["data"]}


def test_a_dip_cannot_be_created_on_an_unassigned_project():
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)
    ward = WardFactory()
    res = DIPService.create_dip(editor, {"project": str(ProjectFactory().id), "round_type": "ipd", "year": 2026, "state": str(ward.lga.state_id), "lga": str(ward.lga_id)})
    assert not res["success"]
