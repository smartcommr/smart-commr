"""Seeds are idempotent and complete (W-SYS-011, Appendix A)."""

import csv
import gzip
import io

import pytest
from django.core.management import call_command

from refdata.models import LGA, OptionItem, OptionList, RegulatoryAuthority, Settlement, State, Ward

from .factories import SettlementFactory, WardFactory

pytestmark = pytest.mark.django_db


def test_seed_geo_is_complete_and_idempotent():
    call_command("seed_geo", "--skip-settlements")
    assert State.objects.count() == 37  # 36 states + FCT
    assert LGA.objects.count() == 774
    call_command("seed_geo", "--skip-settlements")  # re-run changes nothing
    assert State.objects.count() == 37
    assert LGA.objects.count() == 774
    assert not Ward.objects.exists()


def _mlos(tmp_path, rows):
    path = tmp_path / "mlos.csv.gz"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["mlos_id", "state_name", "lga_name", "ward_name", "ward_code", "settlement_name"])
    writer.writerows(rows)
    path.write_bytes(gzip.compress(buffer.getvalue().encode()))
    return str(path)


def test_the_mlos_seeds_wards_and_settlements_and_keeps_what_is_there(tmp_path):
    call_command("seed_geo", "--skip-settlements")
    rano = LGA.objects.get(state__name_en="Kano", name_en="Rano")
    nasarawa = LGA.objects.get(state__name_en="Kano", name_en="Nasarawa")
    existing = WardFactory(lga=rano, code="NG020032-RURUM", name_en="Rurum Sabon Gari")  # typed in before the MLoS
    SettlementFactory(ward=existing, code="NG020032-RURUM-FADISONKA", name_en="Fadisonka")
    path = _mlos(
        tmp_path,
        [
            ["101", "Kano", "Rano", "Rurum Sabon Gari", "KNSRAN05", "Fadisonka"],  # both already there
            ["102", "Kano", "Rano", "Rurum Sabon Gari", "KNSRAN05", "Gidan Dutse"],
            ["103", "Kano", "Rano", "Rurum Tsohon Gari", "KNSRAN06", "Tsohon Gari"],
            ["104", "Kano", "Nassarawa", "Gama", "KNSNAS01", "Gama A"],  # MLoS spelling of an LGA
            ["105", "Atlantis", "Nowhere", "W", "XXX01", "S"],  # unplaceable — skipped, reported
        ],
    )

    call_command("seed_geo", "--mlos-file", path)

    existing.refresh_from_db()
    assert existing.code == "NG020032-RURUM"  # matched by name and kept — communities point at it
    assert set(existing.settlements.values_list("code", flat=True)) == {"NG020032-RURUM-FADISONKA", "MLOS-102"}
    assert Ward.objects.get(code="KNSRAN06").lga == rano
    assert Ward.objects.get(code="KNSNAS01").lga == nasarawa
    assert Settlement.objects.get(code="MLOS-104").name_en == "Gama A"
    assert not Ward.objects.filter(code="XXX01").exists()

    wards, settlements = Ward.objects.count(), Settlement.objects.count()
    call_command("seed_geo", "--mlos-file", path)  # re-run changes nothing
    assert (Ward.objects.count(), Settlement.objects.count()) == (wards, settlements)


def test_every_lga_in_the_vendored_mlos_resolves(capsys):
    """The real fixture: all 20 states' LGAs place (the alias table covers MLoS spellings)."""
    call_command("seed_geo")
    out = capsys.readouterr().out
    assert "did not match the seed" not in out
    assert Ward.objects.count() == 4825
    assert Settlement.objects.count() == 296905


def test_seed_option_lists_is_complete_and_idempotent():
    call_command("seed_option_lists")
    lists, items = OptionList.objects.count(), OptionItem.objects.count()
    # 54 Mobilization (Appendix A) + 4 Monitoring/Reporting delta (ADD-REP v1.2 §5) + security_situation
    # + road_accessibility + report_activity_source (v1.3) + day_outcome_reasons (phase 45)
    # + child_absent_reason_codes, revisit_intervener_codes, out_of_house_site_types (phase 47)
    # + disciplines (MOB-02 v3)
    assert lists == 66
    # 267 + 19 (supervision_status 3, supervision_focus_areas 13, vaccine_types 2,
    # noncompliance_reason_codes 1) + security_situation 4 + road_accessibility 5
    # + 9 retired legacy code spellings (migration 0006): the frontend, `enums.py`
    # and `plan_schemas.py` each spelled three shared vocabularies differently, and
    # the old spellings have to keep validating and keep resolving a label for the
    # rows that store them — while never appearing in a picker.
    # + the three report_activity_source items (v1.3) + seven day_outcome_reasons (phase 45)
    # + phase 47: 9 NC-1 non-compliance codes, 6 child-absent codes, 4 interveners, 7 site types
    # + 30 disciplines
    assert items == 370
    assert RegulatoryAuthority.objects.count() == 8
    # Hausa now survives the seed. The fixture has carried `label_ha` nowhere and
    # the command read it nowhere, so every option a worker taps was English on a
    # Hausa handset; security_situation is the first list seeded with both.
    assert OptionItem.objects.get(option_list__code="security_situation", code="stable").label_ha == "Kwanciyar hankali"
    call_command("seed_option_lists")
    assert OptionList.objects.count() == lists
    assert OptionItem.objects.count() == items


def test_system_lists_flagged():
    call_command("seed_option_lists")
    assert OptionList.objects.get(code="sanitation_status").is_system is True
    assert OptionList.objects.get(code="school_status").is_system is True
    assert OptionList.objects.get(code="yes_no").is_system is False
