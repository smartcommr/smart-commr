"""
Fold `Community.profile` onto MOB-04 v2's vocabulary.

v2 narrows `road_accessibility` from five codes describing *how* a community is
reached to a yes/no answer about *whether* it is reachable by road, and makes
`transport_means` a list. Both live in the `profile` JSON blob.

`profile` is a **projection** of an approved submission, not the capture itself.
The authoritative answer stays in `Submission.payload`, bound to the document
version it validated against (P-QA-5), and this migration does not touch it —
same judgement as `mobilization/0009_relink_detached_prioritizations`, which
repaired links without rewriting the rankings a reviewer may have acted on. What
makes rewriting the projection the opposite call is that nobody approves a
projection: it exists to be filtered, counted and exported, and a column holding
`waterway` next to `no` cannot be. So the capture keeps its own words and the
column speaks one vocabulary.

Deliberately NOT reversible in the strict sense: the fold is lossy (four of the
five codes survive only as yes/no), so the backwards pass is a no-op rather than
a lie. Reverting the code without reverting the data leaves v1 rows reading
yes/no, which the v1 option list cannot label — re-approving the submission
re-materializes the original code.
"""

from django.db import migrations

ROAD_ACCESS_V1_TO_V2 = {
    "all_season": "yes",
    "dry_season_only": "yes",
    "footpath_only": "no",
    "waterway": "no",
    "no_access": "no",
}


def fold_to_yes_no(apps, schema_editor):
    Community = apps.get_model("projects", "Community")
    changed = []
    # Only rows whose profile actually holds one of the two keys; iterator() so a
    # large project does not load every blob at once.
    for community in Community.objects.exclude(profile={}).iterator():
        profile = community.profile
        if not isinstance(profile, dict):
            continue
        updated = dict(profile)

        if "road_accessibility" in updated:
            value = updated["road_accessibility"]
            if value not in ("yes", "no"):
                # Unrecognised (free text from before the codes landed) becomes
                # blank: "" reads as "not known", where "no" would be a claim the
                # data does not support.
                updated["road_accessibility"] = ROAD_ACCESS_V1_TO_V2.get(value, "")

        if "transport_means" in updated:
            value = updated["transport_means"]
            if not isinstance(value, list):
                updated["transport_means"] = [value] if value else []

        if updated != profile:
            community.profile = updated
            changed.append(community)

    if changed:
        Community.objects.bulk_update(changed, ["profile"], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [("projects", "0004_remove_project_stage_and_dacr_phase")]

    operations = [migrations.RunPython(fold_to_yes_no, migrations.RunPython.noop)]
