"""A tracker row's coded columns are checked against their live option list (W-SYS-013).

`mon01_row_update` and `mon03_row_update` are the tool_codes that do not land in a review
queue (MON-03's arrived in phase 34): the delta
is applied and auto-approved inside the batch transaction, so it mutates a live document
with no human between the wire and the row. It was also the one write door with no
vocabulary check at all — mon01 is `mode: "system"` with `sections: []`, so
`bound_options.iter_bound` finds nothing to bind and `UNKNOWN_OPTION_CODE` could never
fire for it. Any string landed in `status`, and the roll-up counted only three codes, so
a bad one silently disappeared from the chips on the community hub.

The tests are written mechanism-first, because the interesting properties are not "a bad
code is refused" but:

* the binding table names columns the patch filter actually keeps, or the validation is
  a guard that never runs (the `update_item` failure phase 30 found);
* the roll-up understands every code its list can emit, or the door and the display
  disagree again in the other direction;
* **a value the server handed out can always be written back** — the symmetry rule the
  whole mobile leg rests on, and the one this change could most easily have broken.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from mobilization.services import PlanService
from monitoring.enums import EDITABLE_COLUMNS, TRACKER_OPTION_LISTS, TrackerKind
from monitoring.services import DisseminationChecklistService, ImplementationTrackerService, TransitionTrackerService, _status_rollup
from projects.tests.factories import make_community
from refdata.services import option_item_codes

pytestmark = pytest.mark.django_db


def _editor():
    return user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)


def _tracker_with_a_row(editor, *, status="planned"):
    community = make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Vaccinate under-5s", "status": status}]}, finalize=True)
    res = ImplementationTrackerService.create(editor, community.id)
    assert res["success"], res
    return community, res["data"]["rows"][0]


# --- the mechanism ---------------------------------------------------------- #


def test_the_binding_table_only_names_columns_the_patch_filter_keeps():
    """A binding on a column `apply_row_patch` filters out is validation that can
    never run — which is exactly what `update_item`'s reference guard turned out to be."""
    for kind, bindings in TRACKER_OPTION_LISTS.items():
        editable = set(EDITABLE_COLUMNS.get(kind, ()))
        assert set(bindings) <= editable, f"{kind}: {sorted(set(bindings) - editable)} is not editable, so its binding is dead"


def test_every_bound_list_exists_in_the_seed():
    """A typo'd list code fails **open** forever, by design — so it is a silent no-op
    rather than a red test. This is the assertion that makes it loud."""
    wanted = {code for columns in TRACKER_OPTION_LISTS.values() for code in columns.values()}
    known = option_item_codes(wanted)
    for list_code in sorted(wanted):
        assert known.get(list_code), f"'{list_code}' is bound but not seeded — nothing would ever be checked against it"


def test_the_status_rollup_counts_every_code_the_list_can_emit():
    """Phase 30's assertion direction: everything the vocabulary can produce must be
    understood by the code that reads it. The roll-up used to seed three fixed counters,
    so a fourth status was accepted by the door and then dropped here."""
    codes = option_item_codes(["plan_activity_status"])["plan_activity_status"]
    rows = [{"status": code} for code in sorted(codes)]
    counts = _status_rollup(rows)
    assert sum(counts.values()) == len(rows), f"the roll-up dropped {len(rows) - sum(counts.values())} row(s)"
    for code in codes:
        assert counts.get(code) == 1, f"'{code}' is missing from the roll-up"


def test_the_rollup_counts_a_code_that_is_no_longer_offered():
    """A retired option must still be *counted* or the totals lie — it simply does not
    earn a permanent zero chip of its own."""
    counts = _status_rollup([{"status": "planned"}, {"status": "shelved"}])
    assert counts["shelved"] == 1
    assert sum(counts.values()) == 2


# --- the write doors -------------------------------------------------------- #


def test_an_unknown_status_is_refused_and_the_row_is_untouched():
    from audit.services import AuditService
    from monitoring.rows import row_history

    editor = _editor()
    community, row = _tracker_with_a_row(editor)
    before = AuditService.search(filters={"entity_type": "monitoring.ImplementationTracker"})["data"]["count"]

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"status": "deferred"})

    assert res["success"] is False
    assert res["error_code"] == "VALIDATION_ERROR"
    error = res["data"]["errors"][0]
    assert error["code"] == "UNKNOWN_OPTION_CODE"
    assert error["path"] == "changes/status"
    assert "deferred" in error["message"]

    # Nothing partial: not the row, not its version, not the history, not the audit log.
    fresh = ImplementationTrackerService.get(editor, community.id)["data"]["rows"][0]
    assert fresh["status"] == "planned"
    assert fresh["row_version"] == row["row_version"]
    tracker_id = ImplementationTrackerService.get(editor, community.id)["data"]["id"]
    assert [h for h in row_history(TrackerKind.IMPLEMENTATION, tracker_id, row["row_id"]) if h["row_version"] > row["row_version"]] == []
    after = AuditService.search(filters={"entity_type": "monitoring.ImplementationTracker"})["data"]["count"]
    assert after == before, "a refused patch still wrote an audit event"


def test_writing_back_the_code_you_were_handed_is_not_a_refusal():
    """The symmetry rule: *what a device can be handed is what it can write back.*

    A row seeded before the vocabulary settled, or written by an older client, holds a
    code the list may not have. Validating the submitted payload rather than the diff
    would make that row uneditable from the very handset the server handed it to — and
    it would fail on `status`, the field the device most wants to change.

    Named after the rule so that nobody "simplifies" the diff check back into a payload
    check without this going red.
    """
    editor = _editor()
    community, row = _tracker_with_a_row(editor)

    # Plant a legacy code the way history did: straight into the stored row.
    from monitoring.models import ImplementationTracker

    tracker = ImplementationTracker.objects.get(community_id=community.id)
    tracker.rows[0]["status"] = "on_hold"
    tracker.save(update_fields=["rows"])

    res = ImplementationTrackerService.patch_row(
        editor, community.id, row["row_id"], row["row_version"], {"status": "on_hold", "comments": "still blocked on vials"}
    )

    assert res["success"] is True, res
    assert res["data"]["row"]["status"] == "on_hold"
    assert res["data"]["diff"] == {"comments": {"from": "", "to": "still blocked on vials"}}


def test_a_patch_that_leaves_a_legacy_code_untouched_still_saves():
    editor = _editor()
    community, row = _tracker_with_a_row(editor)
    from monitoring.models import ImplementationTracker

    tracker = ImplementationTracker.objects.get(community_id=community.id)
    tracker.rows[0]["status"] = "on_hold"
    tracker.save(update_fields=["rows"])

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"comments": "visited"})

    assert res["success"] is True
    assert res["data"]["row"]["status"] == "on_hold"


def test_a_good_status_still_applies():
    editor = _editor()
    community, row = _tracker_with_a_row(editor)

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"status": "ongoing"})

    assert res["success"] is True
    assert res["data"]["row"]["status"] == "ongoing"


def test_a_blank_status_is_unanswered_not_invalid():
    """The grids write `""` for a cleared select; requiredness is the schema's business."""
    editor = _editor()
    community, row = _tracker_with_a_row(editor)

    assert ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"status": ""})["success"] is True


def test_add_row_refuses_an_unknown_status_and_addresses_it_to_values():
    editor = _editor()
    community, _row = _tracker_with_a_row(editor)

    res = ImplementationTrackerService.add_row(editor, community.id, {"activity": "Mop-up", "status": "deferred"})

    assert res["success"] is False
    assert res["data"]["errors"][0]["path"] == "values/status"


def test_the_transition_tracker_status_is_bound_too():
    editor = _editor()
    community = make_community()
    PlanService.save_plan(editor, community.id, "transition", {"rows": [{"activity": "Hand over registers", "status": "planned"}]}, finalize=True)
    created = TransitionTrackerService.create(editor, community.id)
    assert created["success"], created
    row = created["data"]["rows"][0]

    res = TransitionTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"status": "deferred"})

    assert res["success"] is False
    assert res["data"]["errors"][0]["code"] == "UNKNOWN_OPTION_CODE"


def test_an_unknown_priority_is_refused_on_the_dissemination_checklist():
    """The second bound list, on the third kind — `priority` binds `priority_level`."""
    admin = user_with_permissions(Permission.MANAGE_MONITORING)
    checklist = DisseminationChecklistService.create(admin, {})["data"]

    res = DisseminationChecklistService.add_row(admin, checklist["id"], {"dissemination_activity": "Radio jingle", "priority": "someday"})

    assert res["success"] is False
    assert res["data"]["errors"][0]["path"] == "values/priority"


def test_a_free_text_channel_column_is_not_bound():
    """`communication_method` and `target_audience` take prose on the web, and rows
    already store it. Binding them to `communication_channels` would refuse the next
    edit of every row typed before the binding existed."""
    admin = user_with_permissions(Permission.MANAGE_MONITORING)
    checklist = DisseminationChecklistService.create(admin, {})["data"]

    res = DisseminationChecklistService.add_row(
        admin, checklist["id"], {"dissemination_activity": "Town hall", "communication_method": "Town crier", "target_audience": "Ward heads"}
    )

    assert res["success"] is True, res


def test_a_non_empty_rows_payload_on_create_cannot_smuggle_a_bad_code():
    """`create` wrote `data["rows"]` straight to the model: no editable-column filter,
    no `new_row`, no validation. So a client could seed rows with no `row_id` — which
    `find_row` can never match, making them unpatchable and unhistoried — carrying any
    code at all. The web only ever posts `rows: []`, which is why nothing noticed."""
    admin = user_with_permissions(Permission.MANAGE_MONITORING)

    refused = DisseminationChecklistService.create(admin, {"rows": [{"dissemination_activity": "Flyer", "priority": "someday"}]})
    assert refused["success"] is False
    assert refused["data"]["errors"][0]["code"] == "UNKNOWN_OPTION_CODE"

    ok = DisseminationChecklistService.create(admin, {"rows": [{"dissemination_activity": "Flyer", "priority": "high"}]})
    assert ok["success"] is True
    row = ok["data"]["rows"][0]
    assert row["row_id"] and row["row_version"] == 1


def test_a_retired_code_is_still_accepted():
    """`option_item_codes` includes inactive items on purpose: a value captured before
    an option was retired must stay valid, or an admin tidying a vocabulary flips every
    queued draft to needs-attention."""
    admin = user_with_permissions(Permission.MANAGE_MONITORING, Permission.MANAGE_REFERENCE_DATA)
    from refdata.services import OptionListService

    listed = next(row for row in OptionListService.list_lists(admin)["data"] if row["code"] == "priority_level")
    item = next(i for i in listed["items"] if i["active"])
    assert OptionListService.set_item_active(admin, item["id"], False)["success"] is True

    checklist = DisseminationChecklistService.create(admin, {})["data"]
    res = DisseminationChecklistService.add_row(admin, checklist["id"], {"dissemination_activity": "Radio", "priority": item["code"]})

    assert res["success"] is True, res


def test_a_list_this_instance_does_not_have_accepts_anything(monkeypatch):
    """Fail-open on an absent list, as a recorded decision rather than an accident.

    A list holding codes and not this one is a genuine refusal. A list absent from the
    database means the vocabulary was never seeded here — a state no deployment is in,
    and plenty of tests are in legitimately while asserting something else. What makes
    it safe is the other end: `validate_render` will not publish a document naming an
    unknown list, and `delete_list` will not remove one a published document binds, so
    "absent" can only mean "never seeded" and never "deleted under a live form".
    """
    editor = _editor()
    community, row = _tracker_with_a_row(editor)
    monkeypatch.setitem(TRACKER_OPTION_LISTS, TrackerKind.IMPLEMENTATION, {"status": "a_list_nobody_seeded"})

    res = ImplementationTrackerService.patch_row(editor, community.id, row["row_id"], row["row_version"], {"status": "whatever"})

    assert res["success"] is True
