"""Community get/update/delete + export rows + auth branches (MOB-04, W-SYS-031 feed)."""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.services import CommunityService, ProjectService
from refdata.tests.factories import WardFactory

from .factories import ProjectFactory, make_community

pytestmark = pytest.mark.django_db


def _mapper():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING)


def test_list_and_get_require_auth():
    from django.contrib.auth.models import AnonymousUser

    assert CommunityService.list_communities(AnonymousUser())["error_code"] == "UNAUTHORIZED"
    assert ProjectService.list_projects(AnonymousUser())["error_code"] == "UNAUTHORIZED"


def test_get_community_detail_and_not_found():
    viewer = UserFactory()
    community = make_community(settlement_name="Hub")
    got = CommunityService.get_community(viewer, community.id)
    assert got["success"] and got["data"]["settlement_name"] == "Hub"
    assert "influencers" in got["data"]
    assert CommunityService.get_community(viewer, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_update_community_changes_fields_and_children():
    mapper = _mapper()
    community = make_community(settlement_name="Old")
    res = CommunityService.update_community(mapper, community.id, {"settlement_name": "New", "security_situation": "Stable", "organizations": [{"org_name": "FBO X", "org_type": "fbo"}]})
    assert res["success"] is True
    assert res["data"]["settlement_name"] == "New"
    assert len(res["data"]["organizations"]) == 1


def test_update_missing_community_not_found():
    mapper = _mapper()
    assert CommunityService.update_community(mapper, uuid.uuid4(), {"settlement_name": "X"})["error_code"] == "NOT_FOUND"


def test_delete_community_requires_permission_and_works():
    community = make_community()
    assert CommunityService.delete_community(UserFactory(), community.id)["error_code"] == "FORBIDDEN"
    assert CommunityService.delete_community(_mapper(), community.id)["success"] is True


def test_get_project_detail_and_not_found():
    viewer = user_with_permissions(Permission.MANAGE_PROJECTS)
    project = ProjectFactory()
    assert ProjectService.get_project(viewer, project.id)["data"]["id"] == str(project.id)
    assert ProjectService.get_project(viewer, uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_export_rows_shape():
    ward = WardFactory()
    project = ProjectFactory()
    make_community(project=project, ward=ward, settlement_name="Exported", estimated_population=500)
    su = UserFactory(is_superuser=True, is_staff=True)
    headers, rows = CommunityService.export_rows(su, {"project": str(project.id)})
    assert "settlement_name" in headers and "state" in headers
    assert len(rows) == 1
    assert rows[0]["settlement_name"] == "Exported"
    assert CommunityService.export_count(su, {"project": str(project.id)}) == 1
