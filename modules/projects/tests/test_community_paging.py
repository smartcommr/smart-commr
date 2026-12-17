"""Keyset paging on a project's community list (contract §7.19).

A handset re-reads every community of every assigned project on each sync, and
phase 52's Excel import can put thousands in one project — one unbounded response
each time is the shape that broke the settlement list. Paging is opt-in: without
`limit` the list is exactly what the web has always read.
"""

import pytest

from identity.tests.factories import UserFactory, assign_to_project
from projects.services import COMMUNITY_PAGE_MAX, CommunityService
from refdata.tests.factories import WardFactory

from .factories import ProjectFactory, make_community

pytestmark = pytest.mark.django_db


def _project_with(n):
    project = ProjectFactory()
    ward = WardFactory()
    for i in range(n):
        make_community(project=project, ward=ward, settlement_name=f"Village {i}")
    user = UserFactory()
    assign_to_project(user, project.id)
    return user, project


def _list(user, project, **filters):
    return CommunityService.list_communities(user, project_id=project.id, filters=filters)


def test_without_limit_the_list_is_whole():
    user, project = _project_with(5)
    assert len(_list(user, project)["data"]) == 5


def test_pages_cover_every_community_exactly_once():
    user, project = _project_with(5)

    seen, after = [], None
    for _ in range(10):
        page = _list(user, project, limit="2", **({"after": after} if after else {}))["data"]
        seen += [c["id"] for c in page]
        if len(page) < 2:
            break
        after = page[-1]["id"]

    whole = {c["id"] for c in _list(user, project)["data"]}
    assert len(seen) == 5 and set(seen) == whole


def test_the_page_size_is_capped():
    user, project = _project_with(1)
    # Clamped, not refused: the response is still a list.
    assert isinstance(_list(user, project, limit=str(COMMUNITY_PAGE_MAX * 10))["data"], list)


def test_a_junk_limit_means_unpaged():
    user, project = _project_with(3)
    assert len(_list(user, project, limit="lots")["data"]) == 3


def test_a_malformed_after_is_a_validation_error():
    user, project = _project_with(1)
    assert _list(user, project, limit="2", after="not-an-id")["error_code"] == "VALIDATION_ERROR"
