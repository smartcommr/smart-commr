"""Back-fill a stable `row_id` on every plan row, across all seven plan tools.

Plan rows were positional until now: identity was "the third row". A tracker
seeded from a plan could therefore only record which *activity text* it came from
(`source_link = {"tool": "mob08_action", "activity": "..."}`), so renaming an
activity orphaned its tracker row, and any sync that matched on that text was a
guess. `plan_schemas.ensure_row_ids` mints the identity going forward; this gives
it to the rows already stored (W-MOB08-050).

Three deliberate choices:

* **The seven models are looped from a tuple, not hand-written.** An eighth plan
  tool gets added in one place and inherits the back-fill.
* **Written with `.update()`, not `save()`.** `updated_at` is `auto_now`, which
  fires even under `save(update_fields=["rows"])` — so a plain save would re-stamp
  every plan in the instance and make them all look edited today. The mobilization
  dashboard buckets plans by `created_at`/`updated_at` and the community-profile
  document prints it; a migration must not move those.
* **The reverse is a no-op, not a strip.** Removing row ids would orphan every
  tracker `source_link` written after this ran — strictly destructive.

`rows` is already a JSONField, so there is no schema change here at all.
"""

from django.db import migrations

_PLAN_MODELS = (
    "ActionPlan",
    "ResourceMobilizationPlan",
    "AdvocacyPlan",
    "DeploymentPlan",
    "CommsPlan",
    "TransitionRoadmap",
    "SustainabilityPlan",
)


def mint_row_ids(apps, schema_editor):
    from mobilization.plan_schemas import ensure_row_ids

    for name in _PLAN_MODELS:
        model = apps.get_model("mobilization", name)
        # `exclude(rows=[])` skips the empties, which on a young instance is most of
        # them; `iterator` keeps a large instance's memory flat.
        for plan in model.objects.exclude(rows=[]).iterator(chunk_size=200):
            rows, minted = ensure_row_ids(plan.rows or [])
            if minted:
                model.objects.filter(pk=plan.pk).update(rows=rows)


class Migration(migrations.Migration):

    dependencies = [("mobilization", "0012_mobilizerscreening_project_and_more")]

    operations = [migrations.RunPython(mint_row_ids, migrations.RunPython.noop)]
