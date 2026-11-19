"""
Project scoping across the sync seam (W-SYS-023, W-SYS-024, contract §7.8).

Two things are checked here that nothing else can check: that a handset only
learns about the projects it is assigned to, and that a record filed against
some *other* project is refused at push — while the rest of its batch commits.

Push time is the deliberate enforcement point. It is the last moment the person
who captured the record still has the handset in their hand; the same refusal at
review reaches somebody who cannot act on it, and at materialization it is
approved work that has to be unpicked.
"""

import uuid

import pytest

from identity.tests.factories import UserFactory, assign_to_project
from projects.tests.factories import ProjectFactory, cover_states
from refdata.tests.factories import WardFactory
from syncapi.services import SyncapiService

from .helpers import publish_tool, record

pytestmark = pytest.mark.django_db


def test_reference_stream_carries_only_the_assigned_projects():
    user = UserFactory()
    mine = ProjectFactory(name="Mine")
    ProjectFactory(name="Somebody else's")
    assign_to_project(user, mine.id)

    data = SyncapiService.pull_reference(user, None)["data"]
    assert [p["name"] for p in data["projects"]] == ["Mine"]


def test_the_reference_stream_names_each_projects_states():
    """FR-M-003 scopes pickers by project, which needs the states, not just the name."""
    user = UserFactory()
    ward = WardFactory()
    project = ProjectFactory()
    cover_states(project, ward.lga.state)
    assign_to_project(user, project.id)

    data = SyncapiService.pull_reference(user, None)["data"]
    assert [s["name"] for s in data["projects"][0]["states"]] == [ward.lga.state.name_en]


def test_an_unassigned_user_gets_no_projects():
    ProjectFactory()
    data = SyncapiService.pull_reference(UserFactory(), None)["data"]
    assert data["projects"] == []


def test_a_record_for_an_unassigned_project_is_rejected_and_its_siblings_are_not():
    publish_tool()
    user = UserFactory()
    mine, theirs = ProjectFactory(), ProjectFactory()
    assign_to_project(user, mine.id)
    dev = "dev-scope"

    res = SyncapiService.push_batch(
        user,
        dev,
        1,
        [record(seq=1, project=mine.id), record(seq=2, project=theirs.id)],
        token_device_id=dev,
    )
    statuses = [r["status"] for r in res["data"]["results"]]
    assert statuses == ["accepted", "rejected"]
    # One bad record costs one record — the savepoint is what makes a whole
    # batch survive a single scoping mistake.
    assert "not assigned" in res["data"]["results"][1]["reason"]


def test_a_capturer_with_no_assignments_is_unaffected():
    """Web callers hold no assignments; project scoping is a mobile concern."""
    publish_tool()
    user = UserFactory()
    dev = "dev-web"
    res = SyncapiService.push_batch(user, dev, 1, [record(seq=1, project=ProjectFactory().id)], token_device_id=dev)
    assert res["data"]["results"][0]["status"] == "accepted"


def test_a_mob04_capture_outside_the_projects_states_is_rejected_at_push():
    publish_tool("mob04_community", 1)
    user = UserFactory()
    ward, elsewhere = WardFactory(), WardFactory()
    project = ProjectFactory()
    cover_states(project, ward.lga.state)
    assign_to_project(user, project.id)
    dev = "dev-mob04"

    res = SyncapiService.push_batch(
        user,
        dev,
        1,
        [
            record(seq=1, tool_code="mob04_community", project=project.id, payload={"state": str(ward.lga.state_id)}),
            record(seq=2, tool_code="mob04_community", project=project.id, payload={"state": str(elsewhere.lga.state_id)}),
        ],
        token_device_id=dev,
    )
    statuses = [r["status"] for r in res["data"]["results"]]
    assert statuses == ["accepted", "rejected"]
    assert ward.lga.state.name_en in res["data"]["results"][1]["reason"]


def test_a_record_with_no_project_still_pushes():
    """Not every tool anchors to a project; absence is not a scoping violation."""
    publish_tool()
    user = UserFactory()
    assign_to_project(user, uuid.uuid4())
    dev = "dev-noproj"
    res = SyncapiService.push_batch(user, dev, 1, [record(seq=1)], token_device_id=dev)
    assert res["data"]["results"][0]["status"] == "accepted"
