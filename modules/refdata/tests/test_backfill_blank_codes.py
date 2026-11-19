"""The blank-code repair in migration 0003 (W-SYS-012).

Blank codes cannot be produced through the service any more, so the rows this
migration fixes have to be written straight to the model — which is also what
makes the repair worth a test: nothing else in the suite can reach that state, and
a data migration that silently no-ops is indistinguishable from one that worked.

`backfill` is called against the live app registry rather than through a
migration executor. The migration adds no schema, so the historical models are the
current ones, and this keeps the assertion on the repair itself.
"""

import importlib

import pytest
from django.apps import apps as django_apps

from refdata.models import OptionItem

from .factories import LGAFactory, OptionListFactory, SettlementFactory, StateFactory, WardFactory

pytestmark = pytest.mark.django_db

backfill = importlib.import_module("refdata.migrations.0003_backfill_blank_reference_codes").backfill


def test_blank_option_item_codes_are_minted_from_their_labels():
    ol = OptionListFactory()
    OptionItem.objects.create(option_list=ol, code="", label_en="0-5 years")

    backfill(django_apps, None)

    assert OptionItem.objects.get(label_en="0-5 years").code == "0-5-YEARS"


def test_a_repaired_code_steps_around_an_existing_sibling():
    """Note there can only ever be *one* blank row per list — `uniq_option_item_code`
    is what rejected the second, which is the whole bug. So the collision to worry
    about is with a sibling that already has a code."""
    ol = OptionListFactory()
    OptionItem.objects.create(option_list=ol, code="OTHER", label_en="Other (specify)")
    blank = OptionItem.objects.create(option_list=ol, code="", label_en="Other")

    backfill(django_apps, None)

    blank.refresh_from_db()
    assert blank.code == "OTHER-2"
    assert "" not in set(ol.items.values_list("code", flat=True))


def test_a_blank_ward_code_is_prefixed_with_its_lga():
    lga = LGAFactory(code="NG-KN-DALA")
    ward = WardFactory(lga=lga, code="", name_en="Gwammaja")

    backfill(django_apps, None)

    ward.refresh_from_db()
    # The parent prefix is what makes a locally-minted geo code globally unique and
    # visibly not from the vendored dataset.
    assert ward.code == "NG-KN-DALA-GWAMMAJA"


def test_blank_codes_elsewhere_in_the_hierarchy_are_repaired_too():
    state = StateFactory(code="", name_en="Borno")
    ward = WardFactory(code="NG-BO-MAI-BOLORI")
    settlement = SettlementFactory(ward=ward, code="", name_en="Kasuwa")

    backfill(django_apps, None)

    state.refresh_from_db()
    settlement.refresh_from_db()
    assert state.code == "BORNO"
    assert settlement.code == "NG-BO-MAI-BOLORI-KASUWA"


def test_the_repair_leaves_existing_codes_alone():
    ol = OptionListFactory()
    item = OptionItem.objects.create(option_list=ol, code="KEEP-ME", label_en="Something else")

    backfill(django_apps, None)

    item.refresh_from_db()
    assert item.code == "KEEP-ME"
