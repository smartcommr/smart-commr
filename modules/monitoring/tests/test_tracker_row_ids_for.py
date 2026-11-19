"""Either row id an activity is known by resolves to its tracker row (phase 50)."""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.enums import ActivitySource
from monitoring.models import ImplementationTracker
from monitoring.services import ImplementationTrackerService, MonitoringFactsService
from projects.tests.factories import make_community

pytestmark = pytest.mark.django_db


def _setting():
    user = user_with_permissions(Permission.MANAGE_MONITORING, Permission.EDIT_COMMUNITY_MAPPING)
    community = make_community()
    ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
    row = ImplementationTrackerService.add_row(user, community.id, {"activity": "Dialogue", "status": "ongoing"})["data"]["row"]
    return user, community, row


def test_the_tracker_row_id_resolves_to_itself():
    user, community, row = _setting()
    assert MonitoringFactsService.tracker_row_ids_for(user, community.id, ActivitySource.ACTION_PLAN, row["row_id"]) == [row["row_id"]]


def test_a_plan_row_id_resolves_through_source_link():
    user, community, row = _setting()
    plan_row_id = str(uuid.uuid4())
    tracker = ImplementationTracker.objects.get(community=community)
    tracker.rows = [{**r, "source_link": {"tool": "mob08_action", "plan_row_id": plan_row_id}} for r in tracker.rows]
    tracker.save()
    assert MonitoringFactsService.tracker_row_ids_for(user, community.id, ActivitySource.ACTION_PLAN, plan_row_id) == [row["row_id"]]


def test_unknown_rows_unplanned_sources_and_other_communities_resolve_to_nothing():
    user, community, row = _setting()
    assert MonitoringFactsService.tracker_row_ids_for(user, community.id, ActivitySource.ACTION_PLAN, uuid.uuid4()) == []
    assert MonitoringFactsService.tracker_row_ids_for(user, community.id, ActivitySource.UNPLANNED, row["row_id"]) == []
    assert MonitoringFactsService.tracker_row_ids_for(user, make_community().id, ActivitySource.ACTION_PLAN, row["row_id"]) == []
