"""
Seed Nigeria's geo hierarchy from the vendored fixtures (W-SYS-011). Idempotent:
re-running changes nothing.

    make seed-geo   →   python manage.py seed_geo [--skip-settlements]

  * Country → State → LGA: `nigeria_geo_seed.json`.
    Data © Open Admin Data (openadmindata.org), CC-BY-4.0 — see the fixture header.
  * Ward → Settlement (phase 61): eHA's Master List of Settlements,
    `nigeria_mlos_settlements.csv.gz` (20 northern states; regenerate with
    `scripts/vendor_mlos.py`). Wards take eHA's ward code (`KNSDTF05`); settlements
    take `MLOS-<mlos id>`, permanent across MLoS versions, which is what lets the
    CoMM-R indicator push key a value on a settlement the middleware can map once.

A ward or settlement already on the instance — created by hand or by the CSV import
before the MLoS arrived — is **matched by name and kept as it is**, code included:
communities and DIPs already point at it, and a code is a mapping key somebody may
already hold. The command reports how many it matched so an operator can see them.
"""

import csv
import gzip
import io
import json
import re
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from refdata.models import LGA, Country, Settlement, State, Ward
from refdata.services import normalized_settlement_name

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SEED_FILE = FIXTURES / "nigeria_geo_seed.json"
MLOS_FILE = FIXTURES / "nigeria_mlos_settlements.csv.gz"
BATCH = 5000

#: MLoS spellings of LGAs whose Open Admin Data name differs — (state, MLoS name) → seed name.
LGA_ALIASES = {
    ("fct", "municipalareacouncil"): "Abuja Municipal",
    ("jigawa", "birninkudu"): "Birni Kudu",
    ("jigawa", "birniwa"): "Biriniwa",
    ("kaduna", "makarfi"): "Markafi",
    ("kaduna", "zangonkataf"): "Zango-Kataf",
    ("kano", "nassarawa"): "Nasarawa",
    ("kogi", "olamaboro"): "Olamabolo",
    ("nasarawa", "nasarawaegon"): "Nasarawa-Eggon",
    ("niger", "munya"): "Muya",
    ("plateau", "barkinladi"): "Barikin Ladi",
    ("sokoto", "wamakko"): "Wamako",
    ("yobe", "tarmuwa"): "Tarmua",
    ("zamfara", "birninmagajikiyaw"): "Birnin Magaji",
}
STATE_ALIASES = {"fct": "federalcapitalterritory"}


def _key(name) -> str:
    """Letters and digits only — how two spellings of one place name are compared."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


class Command(BaseCommand):
    help = "Seed Nigeria states, LGAs, and (from eHA's MLoS) wards and settlements. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--skip-settlements", action="store_true", help="Only states and LGAs; leave wards and settlements alone.")
        parser.add_argument("--mlos-file", default=str(MLOS_FILE), help="A vendored MLoS .csv.gz (default: the fixture).")

    @transaction.atomic
    def handle(self, *args, **options):
        doc = json.loads(SEED_FILE.read_text(encoding="utf-8"))

        c = doc["country"]
        country, _ = Country.objects.get_or_create(
            code=c["code"],
            defaults={"name_en": c["name_en"], "name_ha": c.get("name_ha", "")},
        )

        states_created = 0
        state_by_code: dict[str, State] = {}
        for s in doc["states"]:
            state, created = State.objects.get_or_create(
                code=s["code"],
                defaults={"country": country, "name_en": s["name_en"], "sort_order": s["sort_order"]},
            )
            state_by_code[s["code"]] = state
            states_created += int(created)

        lgas_created = 0
        for lga in doc["lgas"]:
            state = state_by_code.get(lga["state_code"])
            if state is None:
                continue
            _, created = LGA.objects.get_or_create(
                code=lga["code"],
                defaults={"state": state, "name_en": lga["name_en"], "sort_order": lga["sort_order"]},
            )
            lgas_created += int(created)

        self.stdout.write(self.style.SUCCESS(f"Geo seeded — states: {State.objects.count()} total (+{states_created} new), " f"LGAs: {LGA.objects.count()} total (+{lgas_created} new)."))
        if not options["skip_settlements"]:
            self._seed_settlements(Path(options["mlos_file"]))

    def _seed_settlements(self, path: Path) -> None:
        if not path.exists():
            self.stdout.write(self.style.WARNING(f"No MLoS fixture at {path} — wards and settlements skipped."))
            return
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows = list(csv.DictReader(io.StringIO(handle.read())))

        states = {_key(s.name_en): s for s in State.objects.all()}
        lgas = {(lga.state_id, _key(lga.name_en)): lga for lga in LGA.objects.all()}
        unplaced: set = set()

        def lga_of(row):
            state_key = _key(row["state_name"])
            state = states.get(STATE_ALIASES.get(state_key, state_key))
            if state is None:
                return None
            lga_key = _key(LGA_ALIASES.get((state_key, _key(row["lga_name"])), row["lga_name"]))
            return lgas.get((state.id, lga_key))

        # Wards — by eHA code, else an existing ward of the same name in that LGA.
        by_code = {(w.lga_id, w.code): w for w in Ward.objects.all()}
        by_name = {(w.lga_id, _key(w.name_en)): w for w in by_code.values()}
        ward_of: dict[str, Ward] = {}
        new_wards, matched_wards = [], 0
        for row in rows:
            code = row["ward_code"]
            if code in ward_of:
                continue
            lga = lga_of(row)
            if lga is None:
                unplaced.add((row["state_name"], row["lga_name"]))
                ward_of[code] = None
                continue
            ward = by_code.get((lga.id, code)) or by_name.get((lga.id, _key(row["ward_name"])))
            if ward is not None:
                matched_wards += int(ward.code != code)
            else:
                ward = Ward(lga=lga, code=code, name_en=row["ward_name"])
                new_wards.append(ward)
            ward_of[code] = ward
        Ward.objects.bulk_create(new_wards, batch_size=BATCH)

        # Settlements — by MLoS code, else an existing settlement of the same name in that ward.
        ward_ids = {w.id for w in ward_of.values() if w is not None}
        existing = list(Settlement.objects.filter(ward_id__in=ward_ids).only("id", "ward_id", "code", "name_en"))
        codes = {(s.ward_id, s.code) for s in existing}
        names = {(s.ward_id, normalized_settlement_name(s.name_en)) for s in existing}
        new_settlements, matched_settlements = [], 0
        for row in rows:
            ward = ward_of.get(row["ward_code"])
            if ward is None:
                continue
            code, name = f"MLOS-{row['mlos_id']}", normalized_settlement_name(row["settlement_name"])
            if (ward.id, code) in codes:
                continue
            if (ward.id, name) in names:
                matched_settlements += 1
                continue
            codes.add((ward.id, code))
            names.add((ward.id, name))
            new_settlements.append(Settlement(ward=ward, code=code, name_en=row["settlement_name"]))
        Settlement.objects.bulk_create(new_settlements, batch_size=BATCH)

        self.stdout.write(
            self.style.SUCCESS(
                f"MLoS seeded — wards: +{len(new_wards)} new ({matched_wards} matched an existing ward by name and kept its code), "
                f"settlements: +{len(new_settlements)} new ({matched_settlements} matched an existing settlement or a same-named one by name)."
            )
        )
        if unplaced:
            self.stdout.write(self.style.WARNING(f"{len(unplaced)} MLoS LGA(s) did not match the seed and were skipped: {sorted(unplaced)[:10]}"))
