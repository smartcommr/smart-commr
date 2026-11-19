"""Option-list + item CRUD happy/edge paths (W-SYS-013)."""

import re
import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from refdata.services import OptionListService

from .factories import OptionItemFactory, OptionListFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_list_and_get_list():
    admin = _admin()
    ol = OptionListFactory()
    assert OptionListService.list_lists(admin)["success"] is True
    got = OptionListService.get_list(admin, ol.id)
    assert got["data"]["code"] == ol.code


def test_get_missing_list_is_not_found():
    assert OptionListService.get_list(_admin(), uuid.uuid4())["error_code"] == "NOT_FOUND"


def test_create_list_rejects_duplicate_code():
    admin = _admin()
    OptionListService.create_list(admin, {"code": "dup", "name": "Dup"})
    assert OptionListService.create_list(admin, {"code": "dup", "name": "Dup2"})["error_code"] == "VALIDATION_ERROR"


def test_update_list_edits_name_and_other_flag():
    admin = _admin()
    ol = OptionListFactory()
    res = OptionListService.update_list(admin, ol.id, {"name": "Renamed", "allows_other_text": True})
    assert res["data"]["name"] == "Renamed"
    assert res["data"]["allows_other_text"] is True


def test_delete_unreferenced_list():
    admin = _admin()
    ol = OptionListFactory()
    OptionItemFactory(option_list=ol)
    assert OptionListService.delete_list(admin, ol.id)["success"] is True


def test_add_item_rejects_duplicate_code():
    admin = _admin()
    ol = OptionListFactory()
    OptionListService.add_item(admin, ol.id, {"code": "dup", "label_en": "A"})
    assert OptionListService.add_item(admin, ol.id, {"code": "dup", "label_en": "B"})["error_code"] == "VALIDATION_ERROR"


def test_update_item_rejects_code_clash_with_sibling():
    admin = _admin()
    ol = OptionListFactory()
    OptionItemFactory(option_list=ol, code="a")
    other = OptionItemFactory(option_list=ol, code="b")
    assert OptionListService.update_item(admin, other.id, {"code": "a"})["error_code"] == "VALIDATION_ERROR"


def test_activate_reactivates_item():
    admin = _admin()
    item = OptionItemFactory(active=False)
    res = OptionListService.set_item_active(admin, item.id, True)
    assert res["data"]["active"] is True


def test_item_added_without_a_code_gets_one_derived_from_its_label():
    """Submissions store item codes, not labels — a blank code is unreferenceable (W-SYS-013)."""
    admin = _admin()
    ol = OptionListFactory()
    res = OptionListService.add_item(admin, ol.id, {"label_en": "Open Defecation"})
    assert res["data"]["code"] == "open_defecation"


def test_derived_item_code_matches_the_convention_every_seeded_item_uses():
    """The Code column has to read as one vocabulary, not two.

    Item codes were minted in geography's UPPER-HYPHEN style, so an admin extending
    `sanitation_facility` got `OPEN-DEFECATION` sitting under seeded siblings spelled
    `open_defecation`. Codes are permanent and travel further than the admin screen —
    the reference stream, submission payloads, JSON-Schema `enum`s, every export — so
    the whole way down, one addition looked like it came from somewhere else.
    """
    admin = _admin()
    ol = OptionListFactory()
    labels = ["Open Defecation", "Ilé Ọ̀ṣun / Pit #3", "0–5 years"]

    codes = [OptionListService.add_item(admin, ol.id, {"label_en": label})["data"]["code"] for label in labels]

    assert codes == ["open_defecation", "ile_osun_pit_3", "0_5_years"]
    assert all(re.fullmatch(r"[a-z0-9_]+", code) for code in codes)


def test_derived_item_code_avoids_a_sibling():
    admin = _admin()
    ol = OptionListFactory()
    OptionItemFactory(option_list=ol, code="open_defecation")
    res = OptionListService.add_item(admin, ol.id, {"label_en": "Open Defecation"})
    assert res["data"]["code"] == "open_defecation_2"


def test_a_run_of_label_only_items_all_save_and_append_in_order():
    """The regression this file was missing.

    Adding age bands one after another is the ordinary way an admin extends a
    vocabulary (W-SYS-012), and it used to fail on the *second* one: a blank code
    was persisted, `uniq_option_item_code` rejected the next, and the resulting
    IntegrityError reached the user as an HTML 500 the web client called a
    "Network error". Every earlier test added at most one label-only item, so
    nothing caught it.
    """
    admin = _admin()
    ol = OptionListFactory()
    bands = ["0-5 years", "6-10 years", "11-17 years"]

    added = [OptionListService.add_item(admin, ol.id, {"label_en": band}) for band in bands]

    assert [r["success"] for r in added] == [True, True, True]
    # Distinct, non-blank codes — a blank one could never be recorded on a submission.
    codes = [r["data"]["code"] for r in added]
    assert codes == ["0_5_years", "6_10_years", "11_17_years"]
    # …and each lands after the last, rather than all piling up on 0 and re-sorting
    # alphabetically ("0-5" then "11-17" then "6-10").
    assert [r["data"]["sort_order"] for r in added] == [0, 1, 2]
    assert [i.label_en for i in ol.items.all()] == bands


def test_an_en_dash_derives_the_same_code_as_a_hyphen():
    """`slugify` drops an en dash instead of folding it, so "0–5" and "0-5" used to
    mint different permanent codes depending on which key the admin hit."""
    admin = _admin()
    hyphen = OptionListService.add_item(admin, OptionListFactory().id, {"label_en": "0-5 years"})
    en_dash = OptionListService.add_item(admin, OptionListFactory().id, {"label_en": "0–5 years"})
    assert en_dash["data"]["code"] == hyphen["data"]["code"] == "0_5_years"
