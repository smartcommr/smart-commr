"""Every DIP day belongs to a field user (W-MOB13-070).

Adds `assigned_to` and backfills the field-captured rows with their capturer — that
is who those days were always for. Web-authored rows stay null: their owner was
never recorded and is not ours to guess; the planner is asked for it on the next
save, and `submit` refuses a draft that still has one blank.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill_field_days(apps, schema_editor):
    DIPDayPlan = apps.get_model("mobilization", "DIPDayPlan")
    for day in DIPDayPlan.objects.filter(source_submission_id__isnull=False, assigned_to__isnull=True, created_by__isnull=False).iterator():
        day.assigned_to_id = day.created_by_id
        day.save(update_fields=["assigned_to"])


class Migration(migrations.Migration):

    dependencies = [
        ("mobilization", "0017_dipdayplan_outcome"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="dipdayplan",
            name="assigned_to",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(backfill_field_days, migrations.RunPython.noop),
    ]
