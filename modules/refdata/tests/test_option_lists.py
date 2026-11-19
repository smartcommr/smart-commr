"""Option-list rules: immutability, is_system relabel-only, deactivate-not-delete (W-SYS-013)."""

import pytest

from identity.enums import Permission
from identity.tests.factories import UserFactory, user_with_permissions
from refdata.services import OptionListService, _EXTERNAL_CHECKERS, register_reference_checker

from .factories import OptionItemFactory, OptionListFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_create_list_requires_permission():
    res = OptionListService.create_list(UserFactory(), {"code": "x", "name": "X"})
    assert res["error_code"] == "FORBIDDEN"


def test_add_and_relabel_item():
    admin = _admin()
    ol = OptionListFactory()
    added = OptionListService.add_item(admin, ol.id, {"code": "aa", "label_en": "AA"})
    assert added["success"] is True
    updated = OptionListService.update_item(admin, added["data"]["id"], {"label_en": "AA renamed"})
    assert updated["data"]["label_en"] == "AA renamed"


def test_an_item_code_is_immutable_whether_or_not_anything_references_it():
    """Codes used to be mutable while `reference_count(item) == 0`.

    It always was 0: no reference checker is registered for `OptionItem` in
    production, so the guard was dead code and *every* code was renameable — including
    ones stored in submissions, plan rows and every handset's option catalogue, all of
    which a rename silently orphans. Building a real checker would mean a JSONB scan
    per item, and the list serializer asks for the count once per row. So the rule is
    structural now: retire and re-add, which costs a click and loses nothing.

    The registered-checker case is kept below to show the guard is no longer what
    decides the answer.
    """
    admin = _admin()
    item = OptionItemFactory(code="orig")

    assert OptionListService.update_item(admin, item.id, {"code": "changed"})["error_code"] == "VALIDATION_ERROR"

    register_reference_checker("OptionItem", lambda obj: 1)
    try:
        assert OptionListService.update_item(admin, item.id, {"code": "changed"})["error_code"] == "VALIDATION_ERROR"
    finally:
        _EXTERNAL_CHECKERS["OptionItem"].clear()

    item.refresh_from_db()
    assert item.code == "orig"


def test_a_label_stays_editable_because_relabelling_is_the_point():
    admin = _admin()
    item = OptionItemFactory(code="orig", label_en="Old")
    assert OptionListService.update_item(admin, item.id, {"label_en": "New"})["data"]["label_en"] == "New"
    item.refresh_from_db()
    assert item.code == "orig"


def test_system_item_is_relabel_only_and_cannot_be_retired():
    admin = _admin()
    item = OptionItemFactory(is_system=True, code="sys", label_en="Old")
    # Relabel allowed.
    assert OptionListService.update_item(admin, item.id, {"label_en": "New"})["data"]["label_en"] == "New"
    # Code change refused — for everyone now, so VALIDATION_ERROR rather than the
    # is_system FORBIDDEN it used to be.
    assert OptionListService.update_item(admin, item.id, {"code": "new_code"})["error_code"] == "VALIDATION_ERROR"
    # Retirement refused: these items are scoring- and quadrant-critical.
    assert OptionListService.set_item_active(admin, item.id, False)["error_code"] == "FORBIDDEN"
    assert OptionListService.delete_item(admin, item.id)["error_code"] == "FORBIDDEN"


def test_deleting_an_item_retires_it_and_never_removes_the_row():
    """There is no hard delete for an option item any more.

    A removed row is invisible to `/sync/reference` — the stream's high-water mark is
    `MAX(updated_at)` over surviving rows, so deleting the newest one makes the server
    report every device current. `syncapi/tests/test_reference_propagation.py` pins the
    mechanism; this pins the service's half of it.

    The old "referenced items cannot be hard-deleted" guard is moot: retiring is
    always safe, so nothing needs to be counted first.
    """
    admin = _admin()
    item = OptionItemFactory()

    result = OptionListService.delete_item(admin, item.id)

    assert result["success"] is True
    assert result["data"]["active"] is False
    item.refresh_from_db()
    assert item.active is False

    # Idempotent: retiring twice is not an error, it is a no-op.
    assert OptionListService.delete_item(admin, item.id)["success"] is True


def test_system_list_cannot_be_deleted():
    admin = _admin()
    ol = OptionListFactory(is_system=True)
    assert OptionListService.delete_list(admin, ol.id)["error_code"] == "FORBIDDEN"


def test_reorder_items_sets_sort_order():
    admin = _admin()
    ol = OptionListFactory()
    first = OptionItemFactory(option_list=ol, sort_order=0)
    second = OptionItemFactory(option_list=ol, sort_order=1)
    res = OptionListService.reorder_items(admin, ol.id, [str(second.id), str(first.id)])
    assert res["success"] is True
    first.refresh_from_db()
    second.refresh_from_db()
    assert (second.sort_order, first.sort_order) == (0, 1)
