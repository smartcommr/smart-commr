"""Retire the ten MOB-02 option codes the schema enums never accepted.

Five of MOB-02's choice fields bound lists whose item codes differed from the
`enum` beside them (`comm_care` vs `commcare`, `1_5_years` vs `1-5`, …). The
fixture now names the enum's spelling, but `seed_option_lists` upserts by code
and has no way to know a code was *renamed* rather than added — so seeding a live
instance leaves both spellings in the list, and the web's screening form offers
"1-5 Years" twice, one of which `ScreeningInputSerializer` then rejects.

Deactivated rather than deleted, which is the sanctioned soft-delete here: an
option item is immutable once a submission references one (API-enforced), and
`active=False` is already what the reference stream and the mobile catalogue
filter on. Nothing can have referenced these ten anyway — ingest has always
validated against the enum that rejects them — but a migration that deletes
refdata to prove a point is a migration nobody trusts.

Scoped to exactly the ten codes, and only inside their own list. The obvious
alternative — teaching `seed_option_lists` to deactivate anything absent from the
fixture — would also switch off items an administrator legitimately added through
the API, which the fixture has never known about.

Reverse re-activates them, so the migration is not a one-way door.
"""

from django.db import migrations

# list code -> codes superseded by the enum's spelling
SUPERSEDED = {
    "trainings": [
        "monitoring_and_evaluation",
        "stakeholder_engagement_and_management",
        "report_writing_and_documentation",
    ],
    "languages_spoken": ["pidgin_english"],
    "core_skills": ["problem_solving_skills"],
    "data_applications": ["comm_care"],
    "experience_band": ["1_5_years", "5_10_years", "10_15_years", "15_20_years"],
}


def _set_active(apps, active: bool):
    OptionItem = apps.get_model("refdata", "OptionItem")
    for list_code, codes in SUPERSEDED.items():
        OptionItem.objects.filter(
            option_list__code=list_code, code__in=codes
        ).update(active=active)


def retire(apps, schema_editor):
    _set_active(apps, False)


def restore(apps, schema_editor):
    _set_active(apps, True)


class Migration(migrations.Migration):
    dependencies = [("refdata", "0001_initial")]

    operations = [migrations.RunPython(retire, restore)]
