"""MON-01 mobile row deltas over the sync batch (W-MON-001, M-MON01-030, D1/D2):
apply + auto-approve, idempotent replay, stale-version rejection, inbox delivery."""

import uuid

import pytest
from django.core.management import call_command

from identity.enums import Permission
from identity.services import assign_geo_scope
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.services import PlanService
from monitoring.services import ImplementationTrackerService
from projects.tests.factories import make_community
from refdata.tests.factories import WardFactory
from syncapi.services import SyncapiService
from workflow.services import WorkflowService

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded_schemas():
    call_command("seed_form_schemas")  # publishes mon01_row_update (+ the MOB tools)


def _tracker_with_row(editor, community):
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Vaccinate", "status": "planned"}]}, finalize=True)
    tracker = ImplementationTrackerService.create(editor, community.id)["data"]
    return tracker, tracker["rows"][0]


def _delta_record(tracker_id, row_id, row_version, changes):
    return {
        "client_uuid": str(uuid.uuid4()),
        "tool_code": "mon01_row_update",
        "form_version": 1,
        "payload": {"tracker": tracker_id, "row_id": row_id, "row_version": row_version, "changes": changes},
    }


def test_delta_applies_and_auto_approves(seeded_schemas):
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-1"

    rec = _delta_record(tracker["id"], row["row_id"], 1, {"status": "ongoing", "comments": "started"})
    res = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)
    result = res["data"]["results"][0]
    assert result["status"] == "accepted"

    # The row is applied server-side.
    t = ImplementationTrackerService.get(editor, community.id)["data"]
    assert t["rows"][0]["row_version"] == 2
    assert t["rows"][0]["status"] == "ongoing"

    # The carrier submission auto-approved and never entered a review queue.
    reviewer = user_with_permissions(Permission.REVIEW_SUBMISSIONS)
    queue = WorkflowService.list_queue(reviewer)["data"]["items"]
    assert all(item["tool_code"] != "mon01_row_update" for item in queue)


def test_delta_replay_is_byte_identical(seeded_schemas):
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-2"
    rec = _delta_record(tracker["id"], row["row_id"], 1, {"status": "ongoing"})

    first = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)
    replay = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)
    assert replay["data"] == first["data"]  # cached response, exactly-once effect (P-QA-2)
    # And the row was applied only once (still version 2, not 3).
    assert ImplementationTrackerService.get(editor, community.id)["data"]["rows"][0]["row_version"] == 2


def test_stale_delta_is_rejected_with_current_row(seeded_schemas):
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-3"

    SyncapiService.push_batch(editor, device, 1, [_delta_record(tracker["id"], row["row_id"], 1, {"status": "ongoing"})], token_device_id=device)  # → v2
    stale = SyncapiService.push_batch(editor, device, 2, [_delta_record(tracker["id"], row["row_id"], 1, {"status": "completed"})], token_device_id=device)
    result = stale["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["error_code"] == "STALE_ROW_VERSION"
    assert result["errors"][0]["current_row"]["row_version"] == 2
    # The stale change did not apply.
    assert ImplementationTrackerService.get(editor, community.id)["data"]["rows"][0]["status"] == "ongoing"


def test_delta_against_a_tracker_outside_the_devices_scope_is_refused(seeded_schemas):
    """A device may write back only rows it could have been given (W-SYS-002).

    `mon01_row_update` and `mon03_row_update` are the tool_codes that never reach a
    review queue — each
    is applied and auto-approved inside the batch transaction — so an unscoped
    handler makes a tracker uuid plus a row uuid a write capability over any
    community on the instance.

    Note what the other tests in this file cannot catch: every user in them holds *no*
    geo assignment, which `scope_queryset` deliberately treats as instance-wide, so
    they pass with or without a scope check. `mobilization/tests/test_dip.py` gets this
    right for the DIP stream (`test_inbox_scoped_to_device_user_geo`) — the pattern
    existed and the delta path had simply never been held to it.
    """
    owner = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    theirs = make_community(settlement_name="Someone else's ward")
    tracker, row = _tracker_with_row(owner, theirs)

    # An outsider scoped to a different ward entirely.
    outsider = UserFactory()
    assign_geo_scope(outsider, ward_id=WardFactory().id)
    device = "dev-delta-outsider"

    res = SyncapiService.push_batch(outsider, device, 1, [_delta_record(tracker["id"], row["row_id"], 1, {"status": "completed"})], token_device_id=device)
    result = res["data"]["results"][0]
    assert result["status"] == "rejected"
    assert result["errors"][0]["error_code"] == "FORBIDDEN"

    # And nothing moved: the row is still at v1 with its original status.
    t = ImplementationTrackerService.get(owner, theirs.id)["data"]
    assert t["rows"][0]["row_version"] == 1
    assert t["rows"][0]["status"] == "planned"

    # The same delta from a device that *is* in scope still applies, so the gate
    # refuses the outsider rather than the tool.
    insider = UserFactory()
    assign_geo_scope(insider, ward_id=theirs.ward_id)
    ok = SyncapiService.push_batch(insider, "dev-delta-insider", 1, [_delta_record(tracker["id"], row["row_id"], 1, {"status": "completed"})], token_device_id="dev-delta-insider")
    assert ok["data"]["results"][0]["status"] == "accepted"
    assert ImplementationTrackerService.get(owner, theirs.id)["data"]["rows"][0]["status"] == "completed"


def test_inbox_delivers_responsible_tracker_rows_and_advances_cursor(seeded_schemas):
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _tracker_with_row(editor, community)

    viewer = UserFactory()
    first = SyncapiService.pull_inbox(viewer, token_device_id="dev-9", cursor=None)
    rows = first["data"]["tracker_rows"]
    assert len(rows) == 1
    assert rows[0]["tool_code"] == "mon01_row_update"
    assert rows[0]["kind"] == "tracker_row"
    cursor = first["data"]["next_cursor"]
    assert cursor
    # Re-pull with the cursor: the already-delivered tracker is not replayed.
    assert SyncapiService.pull_inbox(viewer, token_device_id="dev-9", cursor=cursor)["data"]["tracker_rows"] == []


# --- unknown option codes (phase 31) --------------------------------------- #
#
# The delta is the one write door with no human between the wire and a live row, and
# until phase 31 it was the one with no vocabulary check either: mon01 is
# `mode: "system"` with no sections, so nothing bound `status` to `plan_activity_status`
# and any string landed in the row.


@pytest.fixture
def seeded_statuses():
    call_command("seed_option_lists", only=["plan_activity_status"], verbosity=0)


def test_a_delta_with_an_unknown_status_is_rejected_per_record(seeded_schemas, seeded_statuses):
    """Per-record, so the rest of the batch still commits — the batch is one
    transaction but a rejected delta rolls back only its own savepoint."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    other = make_community()
    other_tracker, other_row = _tracker_with_row(editor, other)
    device = "dev-delta-opt"

    bad = _delta_record(tracker["id"], row["row_id"], 1, {"status": "deferred"})
    good = _delta_record(other_tracker["id"], other_row["row_id"], 1, {"status": "ongoing"})
    res = SyncapiService.push_batch(editor, device, 1, [bad | {"seq": 1}, good | {"seq": 2}], token_device_id=device)

    results = {r["client_uuid"]: r for r in res["data"]["results"]}
    rejected = results[bad["client_uuid"]]
    assert rejected["status"] == "rejected"
    assert rejected["errors"][0]["code"] == "UNKNOWN_OPTION_CODE"
    assert rejected["errors"][0]["path"] == "changes/status"
    assert "deferred" in rejected["reason"]

    # The healthy record in the same batch is unaffected.
    assert results[good["client_uuid"]]["status"] == "accepted"

    # And the refused row did not move.
    assert ImplementationTrackerService.get(editor, community.id)["data"]["rows"][0]["status"] == "planned"


def test_a_rejected_delta_leaves_no_carrier_submission(seeded_schemas, seeded_statuses):
    """So the device may re-push the same client_uuid once it has pulled reference
    data — requeue rather than burn. It comes free from the existing savepoint
    rollback, which is exactly why it is worth asserting."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-opt2"

    rec = _delta_record(tracker["id"], row["row_id"], 1, {"status": "deferred"})
    res = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)

    assert res["data"]["results"][0]["server_id"] is None
    # The device's own id map is the record of what actually landed.
    assert rec["client_uuid"] not in WorkflowService.id_map_for_device(device)


def test_the_same_delta_is_accepted_once_the_option_exists(seeded_schemas, seeded_statuses):
    """The whole point of `UNKNOWN_OPTION_CODE`, end to end: the code was not wrong,
    the device was behind."""
    from refdata.services import OptionListService

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING, Permission.MANAGE_REFERENCE_DATA)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-opt3"

    rec = _delta_record(tracker["id"], row["row_id"], 1, {"status": "blocked"})
    assert SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)["data"]["results"][0]["status"] == "rejected"

    listed = next(r for r in OptionListService.list_lists(editor)["data"] if r["code"] == "plan_activity_status")
    assert OptionListService.add_item(editor, listed["id"], {"code": "blocked", "label_en": "Blocked"})["success"] is True

    # A new batch_no, because batch 1's response is cached and replayed verbatim.
    again = SyncapiService.push_batch(editor, device, 2, [rec], token_device_id=device)
    assert again["data"]["results"][0]["status"] == "accepted"
    assert ImplementationTrackerService.get(editor, community.id)["data"]["rows"][0]["status"] == "blocked"


def test_the_device_branches_on_two_different_keys_and_both_survive(seeded_schemas, seeded_statuses):
    """`push_service.dart` reads `errors[].code` for a vocabulary miss (fixable by
    pulling reference data) and `errors[].error_code` for a stale row version (fixable
    by showing the refreshed row). Two spellings in one array, and the workflow layer
    reshapes that array — so this pins them apart."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _tracker_with_row(editor, community)
    device = "dev-delta-keys"

    stale = _delta_record(tracker["id"], row["row_id"], 99, {"status": "ongoing"})
    coded = _delta_record(tracker["id"], row["row_id"], 1, {"status": "deferred"})
    res = SyncapiService.push_batch(editor, device, 1, [stale | {"seq": 1}, coded | {"seq": 2}], token_device_id=device)
    results = {r["client_uuid"]: r for r in res["data"]["results"]}

    stale_error = results[stale["client_uuid"]]["errors"][0]
    assert stale_error["error_code"] == "STALE_ROW_VERSION"
    assert stale_error["current_row"]["row_id"] == row["row_id"]
    assert "code" not in stale_error

    coded_error = results[coded["client_uuid"]]["errors"][0]
    assert coded_error["code"] == "UNKNOWN_OPTION_CODE"
    assert "error_code" not in coded_error


# --- MON-03's row delta, and the two kinds not bleeding into each other ------ #
#
# Added with phase 34. Kept in this file rather than a new one because the property
# worth asserting is *relational*: two delta tool codes now exist, and the thing that
# could break is one accepting the other's ids or one slot carrying the other's rows.


def _transition_tracker(editor, community):
    from mobilization.services import PlanService
    from monitoring.services import TransitionTrackerService

    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Hand over registers"}]}, finalize=True)
    tracker = TransitionTrackerService.create(editor, community.id)["data"]
    return tracker, tracker["rows"][0]


def _mon03_record(tracker_id, row_id, row_version, changes):
    return {
        "client_uuid": str(uuid.uuid4()),
        "tool_code": "mon03_row_update",
        "form_version": 1,
        "payload": {"tracker": tracker_id, "row_id": row_id, "row_version": row_version, "changes": changes},
    }


def test_a_mon03_delta_applies_and_auto_approves(seeded_schemas):
    from monitoring.services import TransitionTrackerService

    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _transition_tracker(editor, community)
    device = "dev-mon03-1"

    rec = _mon03_record(tracker["id"], row["row_id"], 1, {"status": "ongoing", "follow_up_action": "Chased the store keeper"})
    res = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)

    assert res["data"]["results"][0]["status"] == "accepted"
    fresh = TransitionTrackerService.get(editor, community.id)["data"]["rows"][0]
    assert fresh["status"] == "ongoing"
    assert fresh["follow_up_action"] == "Chased the store keeper"
    assert fresh["row_version"] == 2


def test_a_stale_mon03_delta_is_refused_with_the_current_row(seeded_schemas):
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _transition_tracker(editor, community)
    device = "dev-mon03-2"

    rec = _mon03_record(tracker["id"], row["row_id"], 99, {"status": "ongoing"})
    result = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)["data"]["results"][0]

    assert result["status"] == "rejected"
    assert result["errors"][0]["error_code"] == "STALE_ROW_VERSION"
    assert result["errors"][0]["current_row"]["row_id"] == row["row_id"]


def test_the_two_delta_tools_do_not_accept_each_others_trackers(seeded_schemas):
    """The reason there are two tool codes rather than a `kind` inside one payload.

    A `TransitionTracker` uuid is not an `ImplementationTracker` uuid, so a delta sent
    under the wrong code is refused rather than applied to whatever happens to match.
    """
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    transition, transition_row = _transition_tracker(editor, community)
    other = make_community()
    implementation, implementation_row = _tracker_with_row(editor, other)
    device = "dev-mon03-3"

    crossed = [
        # MON-01's code against a transition tracker…
        _delta_record(transition["id"], transition_row["row_id"], 1, {"status": "ongoing"}) | {"seq": 1},
        # …and MON-03's against an implementation one.
        _mon03_record(implementation["id"], implementation_row["row_id"], 1, {"status": "ongoing"}) | {"seq": 2},
    ]
    results = SyncapiService.push_batch(editor, device, 1, crossed, token_device_id=device)["data"]["results"]

    assert [r["status"] for r in results] == ["rejected", "rejected"]
    assert {r["errors"][0]["error_code"] for r in results} == {"NOT_FOUND"}


def test_a_mon03_delta_with_an_unknown_status_is_refused(seeded_schemas):
    """`TRACKER_OPTION_LISTS[TRANSITION]` binds `status` too, so the vocabulary check
    reaches this door without anything being added for it (phase 31)."""
    call_command("seed_option_lists", only=["plan_activity_status"], verbosity=0)
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    tracker, row = _transition_tracker(editor, community)
    device = "dev-mon03-4"

    rec = _mon03_record(tracker["id"], row["row_id"], 1, {"status": "deferred"})
    result = SyncapiService.push_batch(editor, device, 1, [rec], token_device_id=device)["data"]["results"][0]

    assert result["status"] == "rejected"
    assert result["errors"][0]["code"] == "UNKNOWN_OPTION_CODE"


# --- the inbox keeps the two kinds in separate slots ------------------------- #


def test_transition_rows_ride_their_own_slot_and_never_tracker_rows(seeded_schemas):
    """The compatibility property this whole phase rests on.

    A shipped handset reads `tracker_rows` with no kind discriminator, so a transition
    row appearing there would surface inside its Implementation Plan looking entirely
    normal — `activity` and `status` exist on both kinds — and its edit would be pushed
    back under MON-01's tool_code and refused. A new top-level key is ignored by a
    client that does not know it; a widened array is not (contract §7.8).
    """
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _tracker_with_row(editor, community)
    other = make_community()
    _transition_tracker(editor, other)

    payload = SyncapiService.pull_inbox(editor, token_device_id="dev-slots")["data"]

    assert {i["tracker_kind"] for i in payload["tracker_rows"]} == {"implementation"}
    assert {i["tracker_kind"] for i in payload["transition_rows"]} == {"transition"}
    assert {i["tool_code"] for i in payload["tracker_rows"]} == {"mon01_row_update"}
    assert {i["tool_code"] for i in payload["transition_rows"]} == {"mon03_row_update"}
    assert "Hand over registers" in [i["row"].get("activity") for i in payload["transition_rows"]]
    assert "Hand over registers" not in [i["row"].get("activity") for i in payload["tracker_rows"]]


def test_the_shared_cursor_still_quiesces_with_four_streams():
    """A fourth co-cursored stream must not stop the cursor settling — a stream that
    never goes quiet makes every pull re-deliver the other three."""
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    _tracker_with_row(editor, community)
    _transition_tracker(editor, community)

    first = SyncapiService.pull_inbox(editor, token_device_id="dev-quiesce")["data"]
    assert first["tracker_rows"] and first["transition_rows"]

    second = SyncapiService.pull_inbox(editor, token_device_id="dev-quiesce", cursor=first["next_cursor"])["data"]
    assert second["tracker_rows"] == []
    assert second["transition_rows"] == []
