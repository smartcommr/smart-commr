"""Mint codes for reference entries saved with a blank one (W-SYS-012).

Until `refdata.services` learned to derive codes, every create path persisted
`code=""` whenever the client sent only a name — and the UI's inline add form
sends only a name. Each of these models has a unique constraint covering `code`,
so the *first* name-only entry saved fine and the second collided:

    OptionItem              uniq_option_item_code       (option_list, code)
    Ward / Settlement       uniq_*_code_per_*           (parent, code)
    Country/State/LGA/…     uniq_*_code                 (code)

For `OptionItem` that surfaced as an unhandled IntegrityError — an HTML 500 that
the web client reported as "Network error" — which is how a user testing session
could add the age band "0-5 years" and then never add another one. Ward creates
took the same collision through `full_clean` and answered a bare 400.

The rows already saved are the reason this migration exists: submissions store an
item's **code**, not its label, so a blank-coded item is unreferenceable — it can
be displayed and never recorded against. Blank codes are also invisible in the
admin UI, so nobody would find them by looking.

`derive_code` is imported from the service rather than reimplemented, so a
repaired code is spelled exactly the way a newly created one is (same slug rules,
same parent prefix for geo nodes, same -2/-3 collision suffixes). That couples
this migration to a live function, which is normally worth avoiding — but a
divergent second implementation of a *permanent identifier* is the worse trade:
the DHIS2 middleware keys org units on these codes.

Irreversible by design: the previous state is "blank", and restoring blanks would
re-break the constraint it exists to satisfy.
"""

from django.db import migrations

# model name -> field naming its parent, for the two parent-scoped constraints.
# The rest are globally unique on `code`.
PARENT_SCOPED = {"Ward": "lga", "Settlement": "ward"}

FLAT_MODELS = ["Country", "State", "LGA", "RegulatoryAuthority", "ExternalOrganization", "HealthFacility"]


def backfill(apps, schema_editor):
    from refdata.services import derive_code

    OptionItem = apps.get_model("refdata", "OptionItem")
    for item in OptionItem.objects.filter(code=""):
        siblings = OptionItem.objects.filter(option_list_id=item.option_list_id).exclude(pk=item.pk)
        item.code = derive_code(item.label_en, taken=lambda c: siblings.filter(code=c).exists())
        item.save(update_fields=["code", "updated_at"])

    for model_name, parent_field in PARENT_SCOPED.items():
        model = apps.get_model("refdata", model_name)
        for obj in model.objects.filter(code=""):
            parent = getattr(obj, parent_field)
            siblings = model.objects.filter(**{parent_field: parent}).exclude(pk=obj.pk)
            obj.code = derive_code(obj.name_en, prefix=parent.code, taken=lambda c: siblings.filter(code=c).exists())
            obj.save(update_fields=["code", "updated_at"])

    for model_name in FLAT_MODELS:
        model = apps.get_model("refdata", model_name)
        for obj in model.objects.filter(code=""):
            others = model.objects.exclude(pk=obj.pk)
            obj.code = derive_code(obj.name_en, taken=lambda c: others.filter(code=c).exists())
            obj.save(update_fields=["code", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [("refdata", "0002_retire_superseded_screening_codes")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
