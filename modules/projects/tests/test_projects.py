"""Project CRUD + permission gate + geographic scope (W-SYS-020, W-SYS-023)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from projects.services import ProjectService
from refdata.tests.factories import StateFactory, WardFactory

from .factories import ProjectFactory, cover_states, make_community

pytestmark = pytest.mark.django_db


def _pm():
    return user_with_permissions(Permission.MANAGE_PROJECTS)


def test_create_project_requires_permission():
    assert ProjectService.create_project(UserFactory(), {"name": "X"})["error_code"] == "FORBIDDEN"


def test_project_crud_cycle():
    pm = _pm()
    state = StateFactory()
    created = ProjectService.create_project(pm, {"name": "Polio Round 1", "programme_type": "Immunization", "status": "active", "state_ids": [state.id]})
    assert created["success"] and created["http_status"] == 201
    assert created["data"]["programme_type"] == "Immunization"
    pid = created["data"]["id"]

    updated = ProjectService.update_project(pm, pid, {"status": "paused", "programme_type": "Routine immunization"})
    assert updated["data"]["status"] == "paused"
    assert updated["data"]["programme_type"] == "Routine immunization"

    listing = ProjectService.list_projects(pm)
    assert any(p["id"] == pid for p in listing["data"])

    assert ProjectService.delete_project(pm, pid)["success"] is True


def test_create_project_requires_at_least_one_state():
    """A programme covering nowhere can have nothing mapped into it (W-SYS-023)."""
    pm = _pm()
    assert ProjectService.create_project(pm, {"name": "Nowhere"})["error_code"] == "VALIDATION_ERROR"
    assert ProjectService.create_project(pm, {"name": "Nowhere", "state_ids": []})["error_code"] == "VALIDATION_ERROR"


def test_create_project_refuses_a_state_that_does_not_exist():
    import uuid

    pm = _pm()
    res = ProjectService.create_project(pm, {"name": "Ghost", "state_ids": [uuid.uuid4()]})
    assert res["error_code"] == "VALIDATION_ERROR"


def test_narrowing_states_is_allowed_and_reports_stranded_communities():
    """Decision of 2026-08-17: narrowing never blocks; it reports (W-SYS-023).

    Existing communities are approved work. Refusing the edit would leave an
    administrator unable to correct a project's footprint without first
    unpicking its data, so the count comes back instead.
    """
    pm = _pm()
    ward_a, ward_b = WardFactory(), WardFactory()
    project = ProjectFactory()
    cover_states(project, ward_a.lga.state, ward_b.lga.state)
    make_community(project=project, ward=ward_a)
    make_community(project=project, ward=ward_b)

    res = ProjectService.update_project(pm, project.id, {"state_ids": [ward_a.lga.state_id]})
    assert res["success"] is True
    assert res["data"]["communities_outside_scope"] == 1
    assert ProjectService.state_ids(project.id) == {ward_a.lga.state_id}


def test_serialized_project_carries_exactly_the_documented_fields():
    """Pin the payload's key set (W-SYS-020).

    `_serialize`'s output is not private: `reporting.services` embeds the whole dict
    as the `project` object of the mobilization dashboard, and the SPA declares a
    matching TypeScript interface. So a field removed here changes another module's
    API response, and until this test existed the only thing that noticed was the
    frontend compiler — after the fact. `stage`/`dacr_phase` were dropped on
    2026-08-08; `state_count`/`states` were added on 2026-08-17 with W-SYS-023.

    The two shapes are pinned separately on purpose: `states` is a detail-only key
    because the list shape is what reporting embeds per project, and a full state
    list on every row is weight nothing there reads.
    """
    pm = _pm()
    state = StateFactory()
    created = ProjectService.create_project(pm, {"name": "Key set", "state_ids": [state.id]})
    listed = ProjectService.list_projects(pm)["data"][0]

    common = {"id", "name", "programme_type", "start_date", "end_date", "status", "community_count", "state_count"}
    assert set(listed) == common
    assert set(created["data"]) == common | {"states"}


def test_delete_project_with_communities_blocked():
    pm = _pm()
    project = ProjectFactory()
    make_community(project=project)
    assert ProjectService.delete_project(pm, project.id)["error_code"] == "VALIDATION_ERROR"
