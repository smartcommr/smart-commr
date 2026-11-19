"""
A screening records which project screened the person (W-MOB02-040).

Until now MOB-02 was the one mobilization record with no project anchor, which is
why the pool could only ever be browsed organization-wide. The column is filled
from the *submission's* anchor rather than from a captured field, so mob02's schema
and the sync contract are untouched and a handset keeps sending what it sends now.

The backfill derives, and only derives. A screening that materialized from a
submission has a knowable project — the submission carries one — so that value is
copied. A screening captured on the web before this field existed has no such
record, and is left null rather than attributed to whichever project looks likely:
a person was screened once, and inventing programme history to tidy a column is a
worse outcome than a row reading "Unassigned" until someone who knows says
otherwise.

Reversing drops the column, which loses only what this migration derived.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def anchor_to_submission_project(apps, schema_editor):
    MobilizerScreening = apps.get_model("mobilization", "MobilizerScreening")
    changed = []
    for screening in MobilizerScreening.objects.filter(source_submission__isnull=False).select_related("source_submission").iterator():
        project_id = screening.source_submission.project_id
        if project_id and screening.project_id != project_id:
            screening.project_id = project_id
            changed.append(screening)
    if changed:
        MobilizerScreening.objects.bulk_update(changed, ["project"], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ("mobilization", "0011_alter_mobilizerscreening_experience_band"),
        ("projects", "0005_normalize_community_road_accessibility"),
        ("refdata", "0003_backfill_blank_reference_codes"),
        ("workflow", "0002_alter_submission_state"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="mobilizerscreening",
            name="project",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="screenings", to="projects.project"),
        ),
        migrations.AddIndex(
            model_name="mobilizerscreening",
            index=models.Index(fields=["project"], name="mobilizatio_project_357fb0_idx"),
        ),
        migrations.RunPython(anchor_to_submission_project, migrations.RunPython.noop),
    ]
