"""
Seed the Option List registry from SRD Appendix A + the regulatory-authority
registry (W-SYS-010/013). Idempotent: re-running changes nothing (get_or_create
keyed on code, so admin edits to labels/order are never clobbered).

    make seed-options   →   python manage.py seed_option_lists
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from refdata.models import OptionItem, OptionList, RegulatoryAuthority

SEED_FILE = Path(__file__).resolve().parents[2] / "fixtures" / "commr_option_lists_seed.json"

# Appendix A: regulatory_authorities_seed (registry).
REGULATORY_AUTHORITIES = [
    ("CAC", "Corporate Affairs Commission", "CAC"),
    ("SEC", "Securities and Exchange Commission", "SEC"),
    ("FRC", "Financial Reporting Council of Nigeria", "FRC"),
    ("NRS", "Nigeria Revenue Service", "NRS"),
    ("CBN", "Central Bank of Nigeria", "CBN"),
    ("NDIC", "Nigeria Deposit Insurance Corporation", "NDIC"),
    ("PENCOM", "National Pension Commission", "PenCom"),
    ("SMOJ", "State Ministry of Justice", "SMoJ"),
]


class Command(BaseCommand):
    help = "Seed option lists (Appendix A) and the regulatory-authority registry. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument(
            "--only",
            nargs="+",
            metavar="CODE",
            help=(
                "Seed just these option lists, and skip the regulatory-authority registry. "
                "For callers that need a specific vocabulary present — a test asserting plan-grid "
                "validation needs the nine lists PLAN_OPTION_LISTS binds, not all sixty."
            ),
        )

    @transaction.atomic
    def handle(self, *args, **options):
        doc = json.loads(SEED_FILE.read_text(encoding="utf-8"))
        only = set(options.get("only") or ())

        lists_created = items_created = 0
        for spec in doc["lists"]:
            if only and spec["code"] not in only:
                continue
            option_list, created = OptionList.objects.get_or_create(
                code=spec["code"],
                defaults={
                    "name": spec["name"],
                    "allows_other_text": spec["allows_other_text"],
                    "is_system": spec["is_system"],
                    "closed": spec.get("closed", False),
                },
            )
            # `closed` is reconciled on every run, unlike the rest of `defaults`.
            # It is not admin state — it is a statement about what server code
            # compares against, so the fixture is its source of truth and an
            # existing list must pick up a newly-declared one.
            if not created and option_list.closed != spec.get("closed", False):
                option_list.closed = spec.get("closed", False)
                option_list.save(update_fields=["closed", "updated_at"])
            lists_created += int(created)
            for item in spec["items"]:
                existing, i_created = OptionItem.objects.get_or_create(
                    option_list=option_list,
                    code=item["code"],
                    # `label_ha` is read here, and until now it was not — the model
                    # has carried the column since day one and the seeder dropped it
                    # on the floor, so every option a worker taps is English on a
                    # Hausa handset. The reference stream is what the device ends up
                    # trusting, so a Hausa label the fixture has and the database
                    # lacks never reaches anybody. Optional per item: most of this
                    # file has no Hausa yet (a native review is outstanding), and a
                    # missing translation must not be seeded as the empty string
                    # over one that is already there.
                    defaults={
                        "label_en": item["label_en"],
                        "label_ha": item.get("label_ha", ""),
                        "sort_order": item["sort_order"],
                        "is_system": item.get("is_system", False),
                        # Read, so a legacy code can be seeded already retired — a
                        # spelling kept only so historical answers still resolve a
                        # label must never appear in a picker. `defaults` applies on
                        # create only, so an item an admin retired stays retired
                        # across a re-seed, which is the behaviour we want.
                        "active": item.get("active", True),
                    },
                )
                items_created += int(i_created)

                # A Hausa label the fixture gains later must reach an instance that
                # already has the item — `defaults` fires on create only, so without
                # this a translation added to the fixture never leaves the repository.
                #
                # Only when the stored one is **blank**, though. Unlike `closed`, a
                # label is admin state: `update_item` lets them edit both languages,
                # and re-asserting the fixture over that would undo their work every
                # deploy. Blank-to-filled is the one direction that cannot lose
                # anything a human wrote.
                if not i_created and item.get("label_ha") and not existing.label_ha:
                    existing.label_ha = item["label_ha"]
                    existing.save(update_fields=["label_ha", "updated_at"])

        authorities_created = 0
        for i, (code, name, acronym) in enumerate([] if only else REGULATORY_AUTHORITIES):
            _, created = RegulatoryAuthority.objects.get_or_create(
                code=code,
                defaults={"name_en": name, "acronym": acronym, "sort_order": i, "is_system": True},
            )
            authorities_created += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Option lists: {OptionList.objects.count()} total (+{lists_created} new), "
                f"items: {OptionItem.objects.count()} total (+{items_created} new), "
                f"regulatory authorities: +{authorities_created} new."
            )
        )
