"""Correct the seeded `sustainability_areas` codes to the invariant they serve.

MOB-19's grid is a fixed ten rows keyed on `plan_schemas.SUSTAINABILITY_AREA_CODES`,
and `PlanService.save_plan` refuses a row whose area it does not recognise. The seeded
option list disagreed with that constant on five of its ten codes — an `_and_` in each
of leadership, funding, partnerships, monitoring and resource-management.

It never showed, because nothing read the list: the web grid carries its own copy of
the ten codes and it agrees with the constant. The list was a third, unused spelling.
It stops being unused the moment the grid is pointed at refdata, at which point the
picker would offer codes `save_plan` rejects, and the ten server-seeded rows would
render as a permanent "—" in a grid the user cannot repair.

A rename rather than a delete-and-recreate: `seed_option_lists` keys `get_or_create` on
(list, code), so a fixture edit alone would leave the five stale rows in place and add
five more — fifteen options behind a ten-row invariant.

Nothing references the old codes. They existed only in this fixture, so there is no
stored payload to migrate; `test_closed_vocabularies` now asserts the two sets are
equal, in both directions, so they cannot drift apart again.
"""

from django.db import migrations

RENAMES = {
    "leadership_and_governance": "leadership_governance",
    "funding_and_resource_mobilization": "funding_resource_mobilization",
    "partnerships_and_networking": "partnerships_networking",
    "monitoring_and_documentation": "monitoring_documentation",
    "resource_management_and_maintenance": "resource_management_maintenance",
}


def _rename(apps, mapping):
    OptionItem = apps.get_model("refdata", "OptionItem")
    for old, new in mapping.items():
        OptionItem.objects.filter(option_list__code="sustainability_areas", code=old).update(code=new)


def forwards(apps, schema_editor):
    _rename(apps, RENAMES)


def backwards(apps, schema_editor):
    _rename(apps, {new: old for old, new in RENAMES.items()})


class Migration(migrations.Migration):

    dependencies = [("refdata", "0004_option_list_closed")]

    operations = [migrations.RunPython(forwards, backwards)]
