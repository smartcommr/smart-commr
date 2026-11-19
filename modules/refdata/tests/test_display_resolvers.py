"""Batch label lookups the display seam reads through (forms_engine.display)."""

import pytest

from refdata.services import lga_index, names_by_ids, option_labels, option_lists_detail

from .factories import LGAFactory, OptionItemFactory, OptionListFactory, SettlementFactory, StateFactory, WardFactory

pytestmark = pytest.mark.django_db


def test_names_by_ids_resolves_each_geo_level():
    state = StateFactory(name_en="Kano")
    lga = LGAFactory(state=state, name_en="Dawakin Tofa")
    ward = WardFactory(lga=lga, name_en="Rurum")
    settlement = SettlementFactory(ward=ward, name_en="Kwanar Dawaki")

    assert names_by_ids("state", [state.id]) == {str(state.id): "Kano"}
    assert names_by_ids("lga", [lga.id]) == {str(lga.id): "Dawakin Tofa"}
    assert names_by_ids("ward", [ward.id]) == {str(ward.id): "Rurum"}
    assert names_by_ids("settlement", [settlement.id]) == {str(settlement.id): "Kwanar Dawaki"}


def test_names_by_ids_is_batched_and_deduplicates(django_assert_num_queries):
    wards = [WardFactory(name_en=f"Ward {n}") for n in range(5)]
    ids = [w.id for w in wards] * 4  # the same ids repeated, as a repeatable group would
    with django_assert_num_queries(1):
        got = names_by_ids("ward", ids)
    assert len(got) == 5


def test_names_by_ids_tolerates_junk():
    assert names_by_ids("ward", []) == {}
    assert names_by_ids("ward", [None, ""]) == {}
    assert names_by_ids("not_an_entity", ["anything"]) == {}
    assert names_by_ids("ward", ["0190f3a1-77c4-7a3d-9f10-b2e5cc001111"]) == {}


def test_option_labels_maps_codes_to_labels_in_one_query(django_assert_num_queries):
    first = OptionListFactory(code="accessibility_status")
    OptionItemFactory(option_list=first, code="seasonal", label_en="Seasonal access")
    second = OptionListFactory(code="security_situation")
    OptionItemFactory(option_list=second, code="calm", label_en="Calm")

    with django_assert_num_queries(1):
        got = option_labels(["accessibility_status", "security_situation"])

    assert got == {"accessibility_status": {"seasonal": "Seasonal access"}, "security_situation": {"calm": "Calm"}}


def test_option_labels_includes_deactivated_items():
    """An answer captured against a since-retired option must still read as the
    label the capturer saw."""
    option_list = OptionListFactory(code="retired")
    OptionItemFactory(option_list=option_list, code="old", label_en="Old choice", active=False)
    assert option_labels(["retired"])["retired"] == {"old": "Old choice"}


def test_option_labels_returns_an_empty_map_for_an_unknown_list():
    assert option_labels([]) == {}
    assert option_labels(["no_such_list"]) == {"no_such_list": {}}


def test_option_lists_detail_keeps_order_and_flags_retired_items(django_assert_num_queries):
    option_list = OptionListFactory(code="water_points", name="Water points")
    OptionItemFactory(option_list=option_list, code="well", label_en="Well", sort_order=2)
    OptionItemFactory(option_list=option_list, code="borehole", label_en="Borehole", sort_order=1)
    OptionItemFactory(option_list=option_list, code="stream", label_en="Stream", sort_order=3, active=False)

    with django_assert_num_queries(2):  # the lists, then their items
        got = option_lists_detail(["water_points", "absent_list"])

    assert list(got) == ["water_points"]
    assert got["water_points"]["name"] == "Water points"
    assert [(i["code"], i["active"]) for i in got["water_points"]["items"]] == [("borehole", True), ("well", True), ("stream", False)]
    assert option_lists_detail([]) == {}


def test_lga_index_lists_active_states_and_lgas_by_code():
    state = StateFactory(code="NG020", name_en="Kano")
    LGAFactory(state=state, code="NG020032", name_en="Gwarzo")
    LGAFactory(state=state, code="NG020099", name_en="Retired", active=False)
    StateFactory(code="NG099", name_en="Inactive", active=False)

    got = lga_index()
    assert {"code": "NG020", "name": "Kano"} in got["states"]
    assert "NG099" not in {s["code"] for s in got["states"]}
    assert {"code": "NG020032", "name": "Gwarzo", "state_code": "NG020"} in got["lgas"]
    assert "NG020099" not in {lga["code"] for lga in got["lgas"]}


def test_settlement_names_resolve_to_registry_codes_by_the_community_rule():
    from refdata.services import normalized_settlement_name, settlement_codes_by_name, ward_index_codes

    ward = WardFactory(code="KNSRAN05")
    SettlementFactory(ward=ward, code="MLOS-102", name_en="Gidan  Dutse ")
    SettlementFactory(ward=ward, code="MLOS-103", name_en="Retired", active=False)
    assert normalized_settlement_name("  Gidan\tDUTSE ") == "gidan dutse"
    assert settlement_codes_by_name(["KNSRAN05"]) == {("KNSRAN05", "gidan dutse"): "MLOS-102"}
    assert settlement_codes_by_name([]) == {}
    assert {"code": "KNSRAN05", "name": ward.name_en, "lga_code": ward.lga.code} in ward_index_codes()
