"""Per-stream cursors: monotonic, resume returns only deltas, tombstones delivered,
and the shared inbox cursor never outruns a stream that filled its page."""

import pytest
from django.core.management import call_command

from common.cursors import decode_cursor
from forms_engine.tests.factories import FormSchemaFactory
from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from mobilization.services import PlanService
from monitoring.services import ImplementationTrackerService
from projects.tests.factories import make_community
from refdata.tests.factories import StateFactory
from syncapi import services as syncapi_services
from syncapi.services import SyncapiService, _merged_cursor
from workflow.enums import SubmissionState
from workflow.tests.factories import SubmissionFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded_schemas():
    call_command("seed_form_schemas")


def test_schema_cursor_monotonic_and_delta():
    user = UserFactory()
    FormSchemaFactory(code="a_tool", version=1)
    FormSchemaFactory(code="b_tool", version=1)

    first = SyncapiService.pull_schemas(user, None)
    assert {i["code"] for i in first["data"]["items"]} == {"a_tool", "b_tool"}
    cursor = first["data"]["next_cursor"]
    assert cursor

    # Resume from the cursor → no deltas.
    assert SyncapiService.pull_schemas(user, cursor)["data"]["items"] == []

    # A newly published schema is the only delta.
    FormSchemaFactory(code="c_tool", version=1)
    third = SyncapiService.pull_schemas(user, cursor)
    assert [i["code"] for i in third["data"]["items"]] == ["c_tool"]


def test_inbox_cursor_delta():
    user = UserFactory()
    dev = "dev-inbox"
    SubmissionFactory(device_id=dev, state=SubmissionState.APPROVED)

    first = SyncapiService.pull_inbox(user, token_device_id=dev, cursor=None)
    assert len(first["data"]["outcomes"]) == 1
    assert first["data"]["outcomes"][0]["state"] == "approved"
    cursor = first["data"]["next_cursor"]

    assert SyncapiService.pull_inbox(user, token_device_id=dev, cursor=cursor)["data"]["outcomes"] == []

    SubmissionFactory(device_id=dev, state=SubmissionState.REJECTED)
    delta = SyncapiService.pull_inbox(user, token_device_id=dev, cursor=cursor)["data"]["outcomes"]
    assert [o["state"] for o in delta] == ["rejected"]


def test_inbox_excludes_non_reviewed_states():
    user = UserFactory()
    dev = "dev-inbox2"
    SubmissionFactory(device_id=dev, state=SubmissionState.SYNCED)
    assert SyncapiService.pull_inbox(user, token_device_id=dev, cursor=None)["data"]["outcomes"] == []


def test_merged_cursor_is_pinned_by_a_stream_that_filled_its_page():
    """A truncated stream pins the shared cursor to its own last item.

    Unit statement of the rule; the test below proves the wiring. Taking a plain max
    across co-cursored streams is only safe while every stream is complete.
    """
    full = [{"updated_at": "2026-08-01T10:00:00", "id": "a"}, {"updated_at": "2026-08-01T11:00:00", "id": "b"}]
    later = [{"updated_at": "2026-08-01T23:00:00", "id": "z"}]

    # Both complete → the high-water mark across everything.
    both_done = _merged_cursor(None, (full, True), (later, True))
    assert decode_cursor(both_done)[1] == "z"

    # The first stream filled its page → the cursor stops at *its* last item, and the
    # later stream replays next pull rather than the first stream's tail being skipped.
    pinned = _merged_cursor(None, (full, False), (later, True))
    assert decode_cursor(pinned)[1] == "b"

    # No items at all → the caller's cursor is unchanged (never rewound to nothing).
    assert _merged_cursor("keep-me", ([], True), ([], True)) == "keep-me"


def test_a_truncated_outcome_page_cannot_be_skipped_by_a_later_tracker_row(monkeypatch, seeded_schemas):
    """The shared inbox cursor may not advance past outcomes it never delivered.

    `outcomes`, `dip_schedule` and `tracker_rows` share one cursor. Outcomes are
    paged, so a device with more pending verdicts than a page gets a truncated list —
    and if a tracker row or DIP in the same response carries a later `updated_at`, a
    plain max() cursor lands beyond the outcomes left behind. The next pull starts
    after them and they are gone for good, with nothing anywhere saying so. A review
    verdict is the one thing in this stream a device cannot re-derive.
    """
    monkeypatch.setattr(syncapi_services, "_OUTCOME_PAGE", 2)
    dev = "dev-truncated"
    for _ in range(3):
        SubmissionFactory(device_id=dev, state=SubmissionState.APPROVED)

    # A tracker row stamped *after* every outcome — the later key that used to win.
    editor = user_with_permissions(Permission.EDIT_COMMUNITY_MAPPING, Permission.MANAGE_MONITORING)
    community = make_community()
    PlanService.save_plan(editor, community.id, "action", {"rows": [{"activity": "Vaccinate", "status": "planned"}]}, finalize=True)
    ImplementationTrackerService.create(editor, community.id)

    first = SyncapiService.pull_inbox(editor, token_device_id=dev, cursor=None)["data"]
    assert len(first["outcomes"]) == 2, "page cap should have truncated the outcomes"
    assert len(first["tracker_rows"]) == 1, "the later-stamped stream is still delivered"

    # The third verdict must still be reachable — this is the whole point.
    second = SyncapiService.pull_inbox(editor, token_device_id=dev, cursor=first["next_cursor"])["data"]
    assert len(second["outcomes"]) == 1

    delivered = [o["id"] for o in first["outcomes"]] + [o["id"] for o in second["outcomes"]]
    assert len(set(delivered)) == 3, "every outcome reached the device exactly once"


def test_reference_tombstone_and_unchanged_resume():
    user = UserFactory()
    active = StateFactory(active=True)
    dead = StateFactory(active=False)

    res = SyncapiService.pull_reference(user, None)
    data = res["data"]
    assert str(active.id) in {i["id"] for i in data["items"] if i["kind"] == "state"}
    assert str(dead.id) in {t["id"] for t in data["tombstones"] if t["kind"] == "state"}

    # Resume with no changes → empty snapshot.
    second = SyncapiService.pull_reference(user, data["next_cursor"])["data"]
    assert second["items"] == [] and second["tombstones"] == []
