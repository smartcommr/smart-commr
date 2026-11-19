"""
MON-04 v2 — an attendance session says which activity it is a sheet *for*
(W-MON-04-040).

Until v2 the only answer was `activity_title`, a free-text box, so every downstream
question about "the attendance for this activity" had to be answered by inference:
same community, overlapping dates, similar words. REP-05's GESI figures made that
inference and labelled it honestly. REP-03 cannot: a payment sheet pays named people
against a named sheet, and "probably this one" is not a control.

So the four claims here are:

  * a session anchors to a MOB-08 action-plan row, a MOB-18 roadmap row, or nothing,
    and the default is nothing — including for every session captured before v2;
  * a plan row that does not resolve, or resolves in **another community**, is
    refused, and refused at push where the worker can still fix it rather than after
    a supervisor has approved the record;
  * the anchor survives the paper path — parked with the photograph, committed with
    the session — because the person at the venue is the only one who knows it;
  * `sessions_for_activity` answers "which sessions belong to this activity" exactly,
    by row id for a planned activity and by title + window for an unplanned one.
"""

import datetime as dt
import uuid
from types import SimpleNamespace

import pytest

from common import events
from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import user_with_permissions
from media_svc.tests.factories import MediaObjectFactory
from monitoring.enums import ActivitySource, AttendanceSource, ExtractState
from monitoring.models import AttendanceSession
from monitoring.services import (
    AttendanceExtractService,
    AttendanceService,
    ImplementationTrackerService,
    MonitoringFactsService,
    TransitionTrackerService,
    ingest_attendance_anchor,
    resolve_activity_anchor,
)
from projects.tests.factories import ProjectFactory, make_community
from refdata.tests.factories import WardFactory
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db

DEVICE = "handset-attendance-anchor"


@pytest.fixture(autouse=True)
def published_schemas():
    """The push path validates against a *published* document, so the tests that
    walk it need the real seeded corpus rather than a hand-built stub — including
    MON-04 v2, whose `activity_source_kind` is required from v2 on."""
    from django.core.management import call_command

    call_command("seed_form_schemas", verbosity=0)


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def _manager(email="monitor@test.local"):
    return user_with_permissions(
        Permission.MANAGE_MONITORING,
        Permission.EDIT_COMMUNITY_MAPPING,
        Permission.MANAGE_ORGANIZATION,
        Permission.REVIEW_SUBMISSIONS,
        email=email,
    )


def _setting(*, planned=True, roadmap=False, settlement="Unguwar Rimi"):
    """A project, a community, and (optionally) one row in each tracker."""
    user = _manager()
    ward = WardFactory()
    project = ProjectFactory(name="Kano Measles Campaign")
    community = make_community(project=project, ward=ward, settlement_name=settlement)
    plan_row = roadmap_row = None
    if planned:
        ImplementationTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
        plan_row = ImplementationTrackerService.add_row(
            user, community.id, {"activity": "Household sensitisation drive", "status": "ongoing", "start_date": "2026-09-10", "end_date": "2026-09-11"}
        )["data"]["row"]
    if roadmap:
        TransitionTrackerService.create(user, community.id, {"activity_location": "Ward centre"})
        roadmap_row = TransitionTrackerService.add_row(
            user, community.id, {"activity": "Hand over the register", "status": "planned", "activity_date": "2026-09-20"}
        )["data"]["row"]
    return user, project, community, plan_row, roadmap_row


def _attendees(*names):
    return [{"full_name": name, "sex": "female", "phone": "08031234567", "signature_present": True} for name in names]


def _create(user, project, community, **overrides):
    data = {
        "community": str(community.id) if community else None,
        "project": str(project.id) if project else None,
        "activity_title": "Household sensitisation drive",
        "activity_start": "2026-09-10",
        "activity_end": "2026-09-10",
        "attendees": _attendees("Amina Yusuf", "Musa Bello"),
    }
    data.update(overrides)
    return AttendanceService.create(user, data)


def _push(user, project, community, payload, *, version=2, tool_code="mon04_attendance", **extra):
    data = {
        "device_id": DEVICE,
        "client_uuid": uuid.uuid4(),
        "tool_code": tool_code,
        "form_version": version,
        "payload": payload,
        "project": str(project.id) if project else None,
        "community": str(community.id) if community else None,
        "captured_at": dt.datetime(2026, 9, 12, 10, 0, tzinfo=dt.timezone.utc),
    }
    data.update(extra)
    return WorkflowService.create_submission(user, data)


def _mon04_payload(community, **overrides):
    payload = {
        "community": str(community.id),
        "activity_source_kind": ActivitySource.UNPLANNED.value,
        "activity_title": "Community dialogue",
        "activity_start": "2026-09-10",
        "attendees": _attendees("Amina Yusuf"),
    }
    payload.update(overrides)
    return payload


# --------------------------------------------------------------------------- #
# the default, and the backfill it also describes
# --------------------------------------------------------------------------- #
def test_a_session_created_without_an_anchor_is_unplanned():
    """The enum's default is also the honest reading of every pre-v2 session: the
    payload said nothing about a plan, so the data must not claim one."""
    user, project, community, *_ = _setting(planned=False)

    session = _create(user, project, community)["data"]

    assert session["activity_source"] == ActivitySource.UNPLANNED
    assert session["activity_row_id"] is None


def test_an_unplanned_anchor_never_stores_a_row_id():
    """Skip logic clears `activity_source_id` for `unplanned`, but a stray id must
    not be stored anyway — a record may not reference an activity it disclaims."""
    user, project, community, plan_row, _ = _setting()

    session = _create(user, project, community, activity_source=ActivitySource.UNPLANNED.value, activity_row_id=plan_row["row_id"])["data"]

    assert session["activity_source"] == ActivitySource.UNPLANNED
    assert session["activity_row_id"] is None


# --------------------------------------------------------------------------- #
# planned anchors resolve, and refuse
# --------------------------------------------------------------------------- #
def test_an_action_plan_anchor_resolves_and_is_stored():
    user, project, community, plan_row, _ = _setting()

    result = _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    assert result["success"]
    assert result["data"]["activity_source"] == ActivitySource.ACTION_PLAN
    assert result["data"]["activity_row_id"] == plan_row["row_id"]


def test_a_roadmap_anchor_resolves_through_the_transition_tracker():
    user, project, community, _, roadmap_row = _setting(planned=False, roadmap=True)

    result = _create(user, project, community, activity_source=ActivitySource.TRANSITION_ROADMAP.value, activity_row_id=roadmap_row["row_id"])

    assert result["success"]
    assert result["data"]["activity_source"] == ActivitySource.TRANSITION_ROADMAP
    assert result["data"]["activity_row_id"] == roadmap_row["row_id"]


def test_a_planned_anchor_without_a_row_id_is_refused():
    user, project, community, *_ = _setting()

    result = _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value)

    assert not result["success"]
    assert result["error_code"] == "VALIDATION_ERROR"
    assert result["data"]["path"] == "activity_source_id"


def test_an_unknown_plan_row_is_not_found():
    user, project, community, *_ = _setting()

    result = _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=str(uuid.uuid4()))

    assert not result["success"]
    assert result["error_code"] == "NOT_FOUND"
    assert result["data"]["path"] == "activity_source_id"


def test_a_plan_row_from_another_community_is_refused():
    """The failure this exists to stop: real attendees — and later real money —
    filed against an activity that happened somewhere else."""
    user, project, community, plan_row, _ = _setting()
    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Gwarzo")

    result = _create(user, project, elsewhere, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    assert not result["success"]
    assert result["error_code"] == "NOT_FOUND"
    assert "another community" in result["message"]


def test_an_unknown_source_code_names_the_field_that_is_wrong():
    user, project, community, *_ = _setting(planned=False)

    result = _create(user, project, community, activity_source="workplan")

    assert not result["success"]
    assert result["data"]["path"] == "activity_source_kind"


def test_resolve_activity_anchor_returns_one_of_anchor_or_error():
    user, project, community, plan_row, _ = _setting()

    anchor, error = resolve_activity_anchor(user, str(project.id), str(community.id), ActivitySource.ACTION_PLAN, plan_row["row_id"])
    assert error is None and anchor == {"activity_source": "action_plan", "activity_row_id": plan_row["row_id"]}

    anchor, error = resolve_activity_anchor(user, str(project.id), str(community.id), ActivitySource.ACTION_PLAN, "")
    assert anchor is None and error["error_code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# the anchor is checked at PUSH, not at materialization
# --------------------------------------------------------------------------- #
def test_the_ingest_handler_refuses_an_unknown_plan_row_as_one_record():
    """A materializer runs after approval and cannot reject anything, so a session
    naming a row this server does not hold would be filed against nothing. The
    refusal belongs at push: one rejected record, the batch still commits, and the
    worker is told which field is wrong."""
    user, project, community, *_ = _setting()
    payload = _mon04_payload(community, activity_source_kind="action_plan", activity_source_id=str(uuid.uuid4()))

    result = _push(user, project, community, payload)

    assert not result["success"]
    assert result["error_code"] == "NOT_FOUND"
    assert result["data"]["errors"][0]["path"] == "activity_source_id"
    # The savepoint rolled back: nothing was left behind for a reviewer to find.
    queued = WorkflowService.list_queue(user, {"tool_code": "mon04_attendance"})
    assert queued["data"]["items"] == []


def test_a_good_anchor_pushes_and_stays_synced():
    user, project, community, plan_row, _ = _setting()
    payload = _mon04_payload(community, activity_source_kind="action_plan", activity_source_id=plan_row["row_id"])

    result = _push(user, project, community, payload)

    assert result["success"], result
    assert result["data"]["state"] == "synced"


def test_a_v1_payload_still_lands_and_reads_as_unplanned():
    """A handset that has not pulled v2 keeps working. Its payload carries neither
    key, and `unplanned` is what its records always meant (P-QA-5)."""
    user, project, community, *_ = _setting(planned=False)
    payload = {"community": str(community.id), "activity_title": "Community dialogue", "attendees": _attendees("Amina Yusuf")}

    result = _push(user, project, community, payload, version=1)

    assert result["success"], result
    # And the handler itself is content with a v1 payload — the enum's default is the
    # honest reading of a record that never mentioned a plan.
    stub = SimpleNamespace(payload=payload, created_by=user, project_id=project.id, community_id=community.id)
    assert ingest_attendance_anchor(stub)["success"]


def test_ingest_reads_the_community_from_the_payload_when_the_envelope_is_blank():
    """§7.9 lets a device name its community in the payload only. The anchor check
    must use the same community the session will be filed against, or a foreign plan
    row slips through whenever the envelope is empty."""
    user, project, community, plan_row, _ = _setting()
    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Gwarzo")
    payload = _mon04_payload(elsewhere, activity_source_kind="action_plan", activity_source_id=plan_row["row_id"])

    result = _push(user, project, None, payload)

    assert not result["success"]
    assert result["data"]["errors"][0]["path"] == "activity_source_id"


def test_the_materializer_copies_the_anchor_onto_the_session():
    user, project, community, plan_row, _ = _setting()
    payload = _mon04_payload(community, activity_source_kind="action_plan", activity_source_id=plan_row["row_id"])
    pushed = _push(user, project, community, payload)

    approved = WorkflowService.review(user, pushed["data"]["id"], "approve")
    assert approved["success"], approved

    session = AttendanceSession.objects.get(source_submission_id=pushed["data"]["id"])
    assert session.activity_source == ActivitySource.ACTION_PLAN
    assert str(session.activity_row_id) == plan_row["row_id"]
    assert session.source == AttendanceSource.MOBILE


# --------------------------------------------------------------------------- #
# the paper path carries it
# --------------------------------------------------------------------------- #
def _park(user, project, community, **overrides):
    data = {
        "source_image": str(MediaObjectFactory(created_by=user).id),
        "community": str(community.id),
        "project": str(project.id),
        "activity_title": "Household sensitisation drive",
        "activity_start": "2026-09-10",
    }
    data.update(overrides)
    return AttendanceExtractService.park(user, data)


def test_a_parked_sheet_carries_the_anchor_from_the_venue():
    user, project, community, plan_row, _ = _setting()

    parked = _park(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    assert parked["success"], parked
    assert parked["data"]["activity_source"] == ActivitySource.ACTION_PLAN
    assert parked["data"]["activity_row_id"] == plan_row["row_id"]
    assert parked["data"]["state"] == ExtractState.UPLOADED


def test_parking_refuses_a_plan_row_from_another_community():
    user, project, community, plan_row, _ = _setting()
    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Gwarzo")

    parked = _park(user, project, elsewhere, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    assert not parked["success"]
    assert parked["error_code"] == "NOT_FOUND"


def test_committing_a_typed_sheet_hands_the_anchor_to_the_session():
    """The reviewer types the rows off the photograph (Tier B off) and the anchor
    rides through untouched — which activity a page was signed for is a fact about
    the venue, not a judgement the reviewer revises."""
    user, project, community, plan_row, _ = _setting()
    parked = _park(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])["data"]

    typed = AttendanceExtractService.save_review(
        user,
        parked["id"],
        {"rows": [{"values": {"full_name": "Amina Yusuf", "phone": "08031234567", "sex": "F"}}], "stated_total": 1},
    )
    assert typed["success"], typed
    # A second save records the visits: the commit lock wants every row and flag
    # looked at, and the row ids only exist once the first save has created them.
    reviewed = AttendanceExtractService.save_review(
        user,
        parked["id"],
        {
            "rows": [{"row_id": r["row_id"], "values": {k: c["value"] for k, c in r["cells"].items()}} for r in typed["data"]["rows"]],
            "visited_rows": [r["row_id"] for r in typed["data"]["rows"]],
            "visited_flags": [f["id"] for f in typed["data"]["flags"]],
            "stated_total": 1,
        },
    )["data"]
    committed = AttendanceExtractService.commit(user, reviewed["id"])

    assert committed["success"], committed
    session = AttendanceSession.objects.get(id=committed["data"]["session"]["id"])
    assert session.activity_source == ActivitySource.ACTION_PLAN
    assert str(session.activity_row_id) == plan_row["row_id"]
    assert session.source == AttendanceSource.PAPER_EXTRACTION


# --------------------------------------------------------------------------- #
# sessions_for_activity — the seam reporting reads
# --------------------------------------------------------------------------- #
def test_a_planned_activity_matches_by_row_id_whatever_the_dates_say():
    """An activity that ran a fortnight late is still that activity: the row id is
    exact, so no window is applied to a planned match."""
    user, project, community, plan_row, _ = _setting()
    _create(
        user,
        project,
        community,
        activity_source=ActivitySource.ACTION_PLAN.value,
        activity_row_id=plan_row["row_id"],
        activity_start="2026-10-30",
        activity_end="2026-10-30",
    )
    _create(user, project, community, activity_title="Household sensitisation drive", activity_start="2026-09-10")

    found = AttendanceService.sessions_for_activity(user, community.id, ActivitySource.ACTION_PLAN, activity_row_id=plan_row["row_id"])

    assert [s["activity_start"] for s in found["data"]] == ["2026-10-30"]


def test_an_unplanned_activity_matches_on_a_normalized_title_and_the_window():
    user, project, community, *_ = _setting(planned=False)
    _create(user, project, community, activity_title="  Community   DIALOGUE ", activity_start="2026-09-10", activity_end="2026-09-10")
    _create(user, project, community, activity_title="Community dialogue", activity_start="2026-11-01", activity_end="2026-11-01")
    _create(user, project, community, activity_title="Market outreach", activity_start="2026-09-10")

    found = AttendanceService.sessions_for_activity(
        user, community.id, ActivitySource.UNPLANNED, activity_title="community dialogue", start=dt.date(2026, 9, 1), end=dt.date(2026, 9, 30)
    )

    assert [s["activity_start"] for s in found["data"]] == ["2026-09-10"]


def test_an_unplanned_match_without_a_window_takes_every_date():
    user, project, community, *_ = _setting(planned=False)
    _create(user, project, community, activity_title="Community dialogue", activity_start="2026-09-10")
    _create(user, project, community, activity_title="Community dialogue", activity_start="2026-11-01")

    found = AttendanceService.sessions_for_activity(user, community.id, ActivitySource.UNPLANNED, activity_title="Community dialogue")

    assert len(found["data"]) == 2


def test_a_session_with_no_attendees_is_not_a_session_for_anything():
    user, project, community, plan_row, _ = _setting()
    _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"], attendees=[])

    found = AttendanceService.sessions_for_activity(user, community.id, ActivitySource.ACTION_PLAN, activity_row_id=plan_row["row_id"])

    assert found["data"] == []


def test_an_out_of_scope_community_reads_as_no_sessions_never_as_an_error():
    user, project, community, plan_row, _ = _setting()
    _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])
    outsider = user_with_permissions(Permission.MANAGE_MONITORING, email="outsider@test.local")
    assign_geo_scope(outsider, ward_id=WardFactory().id)

    found = AttendanceService.sessions_for_activity(outsider, community.id, ActivitySource.ACTION_PLAN, activity_row_id=plan_row["row_id"])

    assert found["success"] and found["data"] == []


def test_a_planned_query_without_a_row_id_matches_nothing():
    user, project, community, plan_row, _ = _setting()
    _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    found = AttendanceService.sessions_for_activity(user, community.id, ActivitySource.ACTION_PLAN)

    assert found["data"] == []


# --------------------------------------------------------------------------- #
# the picker's options
# --------------------------------------------------------------------------- #
def test_activity_row_options_offers_both_vocabularies_keyed_by_source_code():
    user, project, community, plan_row, roadmap_row = _setting(roadmap=True)

    options = MonitoringFactsService.activity_row_options(user, str(project.id))

    assert [r["row_id"] for r in options["action_plan"]] == [plan_row["row_id"]]
    assert [r["row_id"] for r in options["transition_roadmap"]] == [roadmap_row["row_id"]]
    # A roadmap row's single date fills both ends, so the picker has no blank column.
    assert options["transition_roadmap"][0]["start_date"] == options["transition_roadmap"][0]["end_date"] == "2026-09-20"


def test_activity_rows_narrows_to_one_community_and_needs_the_monitoring_permission():
    user, project, community, plan_row, _ = _setting()
    elsewhere = make_community(project=project, ward=WardFactory(), settlement_name="Gwarzo")

    mine = AttendanceService.activity_rows(user, str(project.id), str(community.id))
    theirs = AttendanceService.activity_rows(user, str(project.id), str(elsewhere.id))
    assert [r["row_id"] for r in mine["data"]["action_plan"]] == [plan_row["row_id"]]
    assert theirs["data"]["action_plan"] == []

    outsider = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, email="nope@test.local")
    assert AttendanceService.activity_rows(outsider, str(project.id))["error_code"] == "FORBIDDEN"


def test_activity_rows_needs_a_project():
    user, project, community, *_ = _setting(planned=False)

    assert AttendanceService.activity_rows(user, None)["error_code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# the event both commit paths publish
# --------------------------------------------------------------------------- #
def test_committing_a_session_announces_it_from_the_web_path():
    """`monitoring` may not import `reporting`, so a committed session is published
    and whoever cares subscribes — the route a held payment sheet is validated by."""
    user, project, community, plan_row, _ = _setting()
    seen = []
    events.subscribe("attendance.session_committed", seen.append)

    _create(user, project, community, activity_source=ActivitySource.ACTION_PLAN.value, activity_row_id=plan_row["row_id"])

    assert len(seen) == 1
    assert seen[0]["activity_source"] == "action_plan"
    assert seen[0]["activity_row_id"] == plan_row["row_id"]
    assert seen[0]["attendee_count"] == 2
    assert seen[0]["community"] == str(community.id)
    assert seen[0]["committed_by"] == str(user.pk)


def test_the_mobile_materializer_announces_the_same_event():
    user, project, community, plan_row, _ = _setting()
    seen = []
    events.subscribe("attendance.session_committed", seen.append)
    pushed = _push(user, project, community, _mon04_payload(community, activity_source_kind="action_plan", activity_source_id=plan_row["row_id"]))

    approved = WorkflowService.review(user, pushed["data"]["id"], "approve")
    assert approved["success"], approved

    assert [e["source"] for e in seen] == ["mobile"]
    assert seen[0]["activity_row_id"] == plan_row["row_id"]


def test_a_broken_subscriber_never_takes_the_session_down_with_it():
    user, project, community, *_ = _setting(planned=False)

    def explode(_payload):
        raise RuntimeError("subscriber is down")

    events.subscribe("attendance.session_committed", explode)

    result = _create(user, project, community)

    assert result["success"]
    assert AttendanceSession.objects.filter(id=result["data"]["id"]).exists()
