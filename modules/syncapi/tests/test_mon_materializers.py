"""MON-02 / MON-04 mobile path: capture → sync → review → approve materializes
typed rows (dual-path like screenings; W-MON-02/04, §7.5 review gate)."""

import uuid

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from monitoring.services import AttendanceService, SupervisionVisitService
from projects.tests.factories import make_community
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded_schemas():
    call_command("seed_form_schemas")


def _push_and_approve(user, device, tool_code, payload, community_id):
    rec = {"client_uuid": str(uuid.uuid4()), "tool_code": tool_code, "form_version": 1, "payload": payload, "community": str(community_id)}
    res = SyncapiService.push_batch(user, device, 1, [rec], token_device_id=device)
    server_id = res["data"]["results"][0]["server_id"]
    review = WorkflowService.review(user, server_id, "approve")
    assert review["success"], review
    return server_id


def test_mon02_submission_materializes_supervision_visit(seeded_schemas):
    user = user_with_permissions(Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)
    community = make_community()
    payload = {
        "community": str(community.id),
        "visit_date": "2026-07-01",
        "supervisors": "Field Supervisor",
        "focus_areas": [{"area": "community_mobilization_process", "status": "done"}],
    }
    _push_and_approve(user, "dev-mon02", "mon02_supervision", payload, community.id)

    visits = SupervisionVisitService.list_visits(user, community.id)["data"]
    assert len(visits) == 1
    assert visits[0]["compliance"]["done"] == 1


def test_mon04_submission_materializes_attendance_session(seeded_schemas):
    user = user_with_permissions(Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)
    community = make_community()
    payload = {
        "community": str(community.id),
        "activity_title": "Venue capture",
        "attendees": [{"full_name": "Zainab Ali", "sex": "female", "phone": "08031112222"}],
    }
    _push_and_approve(user, "dev-mon04", "mon04_attendance", payload, community.id)

    sessions = AttendanceService.list_sessions(user, community.id)["data"]
    assert len(sessions) == 1
    assert sessions[0]["source"] == "mobile"
    assert sessions[0]["attendee_count"] == 1
    # (materializer idempotency is unit-tested in monitoring/tests without a
    # cross-layer workflow.models import.)


def _push(user, device, tool_code, payload, community_id):
    rec = {"client_uuid": str(uuid.uuid4()), "tool_code": tool_code, "form_version": 1, "payload": payload, "community": str(community_id)}
    return SyncapiService.push_batch(user, device, 1, [rec], token_device_id=device)["data"]["results"][0]


def test_a_visit_that_assessed_nothing_is_rejected_at_ingest(seeded_schemas):
    """The rules in `visit_checks` reach the wire, not just the unit tests.

    Before this, thirteen untouched focus areas were accepted, approved, and
    materialized into a visit whose compliance strip read all zeros — a record that
    looked like a supervisor had been and found nothing in place.
    """
    user = user_with_permissions(Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)
    community = make_community()
    untouched = [{"area": "community_mobilization_process", "status": ""}]
    result = _push(user, "dev-mon02-empty", "mon02_supervision", {"community": str(community.id), "visit_date": "2026-07-01", "focus_areas": untouched}, community.id)

    assert result["status"] == "rejected"
    assert [e["code"] for e in result["errors"]] == ["NO_AREA_ASSESSED"]
    # Nothing was stored, so nothing can be approved into a misleading visit.
    assert SupervisionVisitService.list_visits(user, community.id)["data"] == []


def test_an_unnamed_attendee_or_a_bad_phone_is_rejected_at_ingest(seeded_schemas):
    user = user_with_permissions(Permission.MANAGE_MONITORING, Permission.REVIEW_SUBMISSIONS)
    community = make_community()

    nameless = _push(user, "dev-mon04-noname", "mon04_attendance", {"activity_title": "Venue", "attendees": [{"full_name": "", "phone": "08031112222"}]}, community.id)
    assert nameless["status"] == "rejected"
    assert [e["code"] for e in nameless["errors"]] == ["ATTENDEE_NAME_REQUIRED"]

    bad_phone = _push(user, "dev-mon04-phone", "mon04_attendance", {"activity_title": "Venue", "attendees": [{"full_name": "Zainab Ali", "phone": "0803111222"}]}, community.id)
    assert bad_phone["status"] == "rejected"
    assert [e["code"] for e in bad_phone["errors"]] == ["ATTENDEE_PHONE_INVALID"]

    assert AttendanceService.list_sessions(user, community.id)["data"] == []
