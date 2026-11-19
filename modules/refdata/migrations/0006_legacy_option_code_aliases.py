"""Seed the legacy spellings of nine option codes as **retired** items.

The codes below are what the frontend, `mobilization/enums.py` and
`plan_schemas.py` each spelled a shared vocabulary as, before refdata became the
validation truth for bound fields (W-SYS-013). One vocabulary, transcribed three
times, never compared:

    refdata                     legacy
    sms_text_messages           sms
    phone_calls                 phone_call
    community_meetings          community_meeting
    religious_leaders           religious_leader
    traditional_leaders         traditional_leader
    door_to_door_mobilization   door_to_door
    awareness_sensitization     awareness
    media_engagement            media
    donor_organisation          donor

Two reasons they have to exist as rows:

* **Stored data uses them.** Submissions, plan rows and materialized columns hold
  the legacy spelling, and every screen that shows a captured answer resolves its
  label through `option_labels` — which deliberately includes retired items so a
  historical answer still reads correctly rather than as a raw slug.
* **The frontend still offers them.** Its option arrays are hardcoded copies (the
  conversion to refdata is the next step), so until that lands a user picking
  "SMS" in a deployment plan sends `sms`. Without these rows the grid would reject
  its own dropdown.

**Retired, not active**, which is the whole point: they resolve a label and they
validate, but no picker offers them. `seed_option_lists` now reads `active`, so a
re-seed does not resurrect them, and `get_or_create`'s `defaults` apply on create
only, so it does not reactivate them either.

This is a data migration rather than an admin task because `add_item` derives a code
from the label — `slugify("Awareness/Sensitization")` folds the slash away and yields
`awarenesssensitization`, a *fourth* spelling.
"""

from django.db import migrations

#: list code -> {legacy code: label of the current code it stands in for}
ALIASES = {
    "communication_channels": {
        "sms": "SMS (legacy code)",
        "phone_call": "Phone calls (legacy code)",
        "community_meeting": "Community meetings (legacy code)",
        "religious_leader": "Religious leaders (legacy code)",
        "traditional_leader": "Traditional leaders (legacy code)",
        "door_to_door": "Door-to-Door Mobilization (legacy code)",
    },
    "engagement_strategy": {
        "awareness": "Awareness / sensitization (legacy code)",
        "media": "Media engagement (legacy code)",
    },
    "advocacy_stakeholder_type": {
        "donor": "Donor organisation (legacy code)",
    },
}


def forwards(apps, schema_editor):
    OptionList = apps.get_model("refdata", "OptionList")
    OptionItem = apps.get_model("refdata", "OptionItem")

    for list_code, aliases in ALIASES.items():
        option_list = OptionList.objects.filter(code=list_code).first()
        if option_list is None:
            # A fresh database migrates before it seeds; `seed_option_lists` carries
            # the same rows, so there is nothing to back-fill here.
            continue
        for order, (code, label) in enumerate(aliases.items()):
            OptionItem.objects.get_or_create(
                option_list=option_list,
                code=code,
                defaults={"label_en": label, "sort_order": 900 + order, "active": False},
            )


def backwards(apps, schema_editor):
    OptionItem = apps.get_model("refdata", "OptionItem")
    for list_code, aliases in ALIASES.items():
        OptionItem.objects.filter(option_list__code=list_code, code__in=list(aliases)).delete()


class Migration(migrations.Migration):

    dependencies = [("refdata", "0005_align_sustainability_area_codes")]

    operations = [migrations.RunPython(forwards, backwards)]
