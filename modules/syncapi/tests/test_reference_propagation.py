"""Reference-data edits reach a device that is already current (W-SYS-013).

These are the two tests that would have caught the reported bug, written as the bug.

The reference stream decides whether anything changed by comparing the device's
cursor against `MAX(updated_at)` over the rows that still exist. That is sound only
while rows do not vanish — and option items used to be hard-deletable. Deleting the
row an admin had just been editing, which is the likeliest row to hold the newest
timestamp, moved the high-water mark *backwards*: the server answered "Reference data
unchanged" on the very pull where it wasn't, and took every other pending reference
change on the same shared cursor down with it.
"""

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from refdata.services import OptionListService
from refdata.tests.factories import OptionItemFactory, OptionListFactory, StateFactory
from syncapi.services import SyncapiService

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def _list_with_items(*codes):
    """A list built through the factories — `syncapi` may not import refdata's models."""
    listed = OptionListFactory(code="test_vocabulary", name="Test vocabulary")
    items = {code: OptionItemFactory(option_list=listed, code=code, label_en=code.title(), sort_order=order) for order, code in enumerate(codes)}
    return listed, items


def _pull(user, cursor=None):
    return SyncapiService.pull_reference(user, cursor)["data"]


def _items_of(payload, list_code="test_vocabulary"):
    listed = next((i for i in payload["items"] if i.get("kind") == "option_list" and i["code"] == list_code), None)
    return {item["code"]: item for item in (listed or {}).get("items", [])}


def _current_device(user):
    """A device that has synced everything — the state the bug needed to show up."""
    return _pull(user)["next_cursor"]


# --- addition --------------------------------------------------------------- #


def test_an_added_option_reaches_a_device_that_was_already_current():
    admin = _admin()
    listed, _items = _list_with_items("alpha", "beta")
    cursor = _current_device(admin)

    OptionListService.add_item(admin, listed.id, {"label_en": "Gamma", "code": "gamma"})

    payload = _pull(admin, cursor)
    assert "gamma" in _items_of(payload), "an addition never reached the device"


# --- retirement, which is what "delete" now means --------------------------- #


def test_a_retired_option_reaches_the_device_marked_inactive():
    admin = _admin()
    listed, items = _list_with_items("alpha", "beta")
    item = items["beta"]
    cursor = _current_device(admin)

    OptionListService.set_item_active(admin, item.id, False)

    delivered = _items_of(_pull(admin, cursor))
    assert delivered["beta"]["active"] is False, "the device was never told the option was retired"


def test_deleting_an_option_retires_it_rather_than_removing_the_row():
    admin = _admin()
    listed, items = _list_with_items("alpha", "beta")
    item = items["beta"]

    result = OptionListService.delete_item(admin, item.id)

    assert result["success"] is True
    item.refresh_from_db()
    assert item.active is False, "a hard delete is invisible to every handset — see the module docstring"


def test_retiring_the_newest_row_does_not_stall_the_stream():
    """The compound failure, and the reason this is not merely a lost update.

    A hard delete of the most-recently-touched row lowered `MAX(updated_at)` below the
    device's own cursor, so `changed` went False and the server reported everything
    current — suppressing an *unrelated* reference edit that was waiting on the same
    shared cursor.
    """
    admin = _admin()
    listed, items = _list_with_items("alpha", "beta")
    newest = items["beta"]
    cursor = _current_device(admin)

    OptionListService.delete_item(admin, newest.id)
    # …and something else changes too, riding the same cursor.
    OptionListService.add_item(admin, listed.id, {"label_en": "Delta", "code": "delta"})

    payload = _pull(admin, cursor)
    delivered = _items_of(payload)
    assert delivered, "the stream reported 'unchanged' and delivered nothing"
    assert delivered["beta"]["active"] is False
    assert "delta" in delivered, "an unrelated edit was suppressed alongside the retirement"


def test_a_geo_deactivation_still_arrives_as_a_tombstone():
    """Retirement is the option-item mechanism; geo keeps the one it already had."""
    admin = _admin()
    live, dead = StateFactory(active=True), StateFactory(active=False)

    payload = _pull(admin)
    assert str(live.id) in {i["id"] for i in payload["items"] if i["kind"] == "state"}
    assert str(dead.id) in {t["id"] for t in payload["tombstones"] if t["kind"] == "state"}


def test_a_hard_delete_would_stall_the_stream_which_is_why_we_retire():
    """The mechanism, pinned — not the fix, the *reason* for it.

    Bypasses the service to do what the service used to do. If someone reintroduces a
    hard-delete path for reference data, this is the test that explains what breaks:
    the high-water mark is computed over surviving rows, so removing the newest one
    makes the server believe the device is ahead of it.
    """
    admin = _admin()
    listed, items = _list_with_items("alpha", "beta")
    newest = items["beta"]
    cursor = _current_device(admin)

    newest.delete()  # the raw removal `delete_item` used to perform

    payload = _pull(admin, cursor)
    assert payload["items"] == [], "if this now delivers something, the high-water mark no longer regresses and `delete_item` could hard-delete again"
    assert payload["tombstones"] == [], "there is no tombstone for an option item at either end"


# --- the cursor still quiesces --------------------------------------------- #


def test_a_device_with_nothing_to_learn_is_told_so():
    admin = _admin()
    _list_with_items("alpha")
    cursor = _current_device(admin)

    payload = _pull(admin, cursor)
    assert payload["items"] == [] and payload["tombstones"] == []


# --- immutable codes ------------------------------------------------------- #


def test_an_option_code_cannot_be_renamed():
    admin = _admin()
    listed, items = _list_with_items("alpha")
    item = items["alpha"]

    result = OptionListService.update_item(admin, item.id, {"code": "renamed"})

    assert result["success"] is False
    assert result["error_code"] == "VALIDATION_ERROR"
    item.refresh_from_db()
    assert item.code == "alpha"


def test_a_label_is_still_editable():
    admin = _admin()
    listed, items = _list_with_items("alpha")
    item = items["alpha"]

    assert OptionListService.update_item(admin, item.id, {"label_en": "Alpha renamed"})["success"] is True
    item.refresh_from_db()
    assert item.label_en == "Alpha renamed" and item.code == "alpha"
