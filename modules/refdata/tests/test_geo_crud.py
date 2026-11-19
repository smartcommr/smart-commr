"""Geo list + update paths and settlement import (W-SYS-010/011)."""

import uuid

import pytest

from identity.enums import Permission
from identity.tests.factories import user_with_permissions
from refdata.models import LGA, Settlement, State, Ward
from refdata.services import LOWER_SNAKE, GeoImportService, GeoService, derive_code

from .factories import LGAFactory, SettlementFactory, WardFactory

pytestmark = pytest.mark.django_db


def _admin():
    return user_with_permissions(Permission.MANAGE_REFERENCE_DATA)


def test_list_hierarchy_endpoints():
    admin = _admin()
    ward = WardFactory()
    lga = ward.lga
    state = lga.state
    SettlementFactory(ward=ward)
    assert any(s["id"] == str(state.id) for s in GeoService.list_states(admin)["data"])
    assert any(x["id"] == str(lga.id) for x in GeoService.list_lgas(admin, state.id)["data"])
    assert any(x["id"] == str(ward.id) for x in GeoService.list_wards(admin, lga.id)["data"])
    assert len(GeoService.list_settlements(admin, ward.id)["data"]) == 1


def test_update_node_edits_labels():
    admin = _admin()
    lga = LGAFactory()
    res = GeoService.update_node(admin, LGA, lga.id, {"name_en": "Renamed LGA", "name_ha": "Sabon"})
    assert res["data"]["name_en"] == "Renamed LGA"
    assert res["data"]["name_ha"] == "Sabon"


def test_update_missing_node_is_not_found():
    admin = _admin()
    assert GeoService.update_node(admin, State, uuid.uuid4(), {"name_en": "X"})["error_code"] == "NOT_FOUND"


def test_settlement_import_commits():
    admin = _admin()
    ward = WardFactory(code="WARD1")
    rows = [{"ward_code": "WARD1", "code": "s1", "name_en": "Settlement 1"}]
    res = GeoImportService.import_rows(admin, "settlement", rows, commit=True)
    assert res["data"]["committed"] is True
    assert Settlement.objects.filter(ward=ward).count() == 1


def test_import_unknown_target_rejected():
    admin = _admin()
    assert GeoImportService.import_rows(admin, "galaxy", [], commit=False)["error_code"] == "VALIDATION_ERROR"


def test_list_states_requires_auth():
    from django.contrib.auth.models import AnonymousUser

    assert GeoService.list_states(AnonymousUser())["error_code"] == "UNAUTHORIZED"


# --------------------------------------------------------------------------- #
# Derived codes: the inline add form sends a name only, but `code` is required
# on the model — it is minted from the name rather than rejected (W-SYS-012).
# --------------------------------------------------------------------------- #
def test_create_ward_without_a_code_derives_one_from_the_name():
    admin = _admin()
    lga = LGAFactory(code="LG-AJ")
    res = GeoService.create_ward(admin, lga.id, {"name_en": "ajingi test ward"})
    assert res["success"] is True
    assert res["data"]["code"] == "LG-AJ-AJINGI-TEST-WARD"


def test_duplicate_derived_ward_code_gets_a_numeric_suffix():
    admin = _admin()
    lga = LGAFactory(code="LG-AJ")
    first = GeoService.create_ward(admin, lga.id, {"name_en": "Ajingi Test Ward"})["data"]["code"]
    second = GeoService.create_ward(admin, lga.id, {"name_en": "Ajingi Test Ward"})["data"]["code"]
    assert (first, second) == ("LG-AJ-AJINGI-TEST-WARD", "LG-AJ-AJINGI-TEST-WARD-2")


def test_explicit_code_is_used_verbatim():
    admin = _admin()
    lga = LGAFactory(code="LG-AJ")
    assert GeoService.create_ward(admin, lga.id, {"name_en": "Ajingi", "code": "MY-CODE"})["data"]["code"] == "MY-CODE"


def test_settlement_without_a_code_is_prefixed_by_its_ward():
    admin = _admin()
    ward = WardFactory(code="WD-AJ")
    res = GeoService.create_settlement(admin, ward.id, {"name_en": "Bakin Ruwa"})
    assert res["data"]["code"] == "WD-AJ-BAKIN-RUWA"


def test_same_derived_code_is_allowed_under_a_different_parent():
    """Uniqueness is per-parent, and the prefix differs, so both survive."""
    admin = _admin()
    a, b = LGAFactory(code="LG-A"), LGAFactory(code="LG-B")
    GeoService.create_ward(admin, a.id, {"name_en": "Central"})
    GeoService.create_ward(admin, b.id, {"name_en": "Central"})
    assert set(Ward.objects.values_list("code", flat=True)) == {"LG-A-CENTRAL", "LG-B-CENTRAL"}


@pytest.mark.parametrize(
    ("name", "prefix", "expected"),
    [
        ("Ajingi Test Ward", "NG001001", "NG001001-AJINGI-TEST-WARD"),
        ("Ilé Ọ̀ṣun / Ward #3", "NG025", "NG025-ILE-OSUN-WARD-3"),  # transliterated, punctuation collapsed
        ("Kofar Mata", "", "KOFAR-MATA"),
        ("!!!", "", "ITEM"),  # unsluggable name still yields something storable
    ],
)
def test_derive_code_shapes(name, prefix, expected):
    assert derive_code(name, prefix=prefix) == expected


def test_derive_code_stays_within_max_len_even_with_a_suffix():
    long = derive_code("x" * 200, prefix="NG001001", taken=lambda c: not c.endswith("-3"))
    assert len(long) <= 64 and long.endswith("-3")


def test_geo_and_registry_codes_stay_upper_hyphen_when_option_items_go_snake():
    """The default style is load-bearing, so it is asserted rather than assumed.

    Option items mint `LOWER_SNAKE` to match their own seeded vocabularies, but geo
    and the flat registries must keep extending the vendored openadmindata dataset's
    spelling: the DHIS2 middleware keys org units on these codes, and `NG020032-RURUM`
    is meant to read as one of them. The 0003 backfill migration calls `derive_code`
    with the same default, and its output is already in deployed databases.
    """
    assert derive_code("Rurum", prefix="NG020032") == "NG020032-RURUM"
    assert derive_code("Corporate Affairs Commission") == "CORPORATE-AFFAIRS-COMMISSION"
    assert derive_code("Hard to reach", style=LOWER_SNAKE) == "hard_to_reach"
    assert derive_code("!!!", style=LOWER_SNAKE) == "item"
    # Collisions follow the style's separator, not a hyphen in both.
    assert derive_code("Hard to reach", taken=lambda c: c == "hard_to_reach", style=LOWER_SNAKE) == "hard_to_reach_2"


def test_snake_codes_stay_within_max_len_even_with_a_suffix():
    long = derive_code("x " * 100, taken=lambda c: not c.endswith("_3"), style=LOWER_SNAKE)
    assert len(long) <= 64 and long.endswith("_3") and long.islower()
