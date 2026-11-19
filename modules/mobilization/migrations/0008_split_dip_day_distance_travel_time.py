"""Split DIPDayPlan.distance_time_from_takeoff into two captured fields.

The source sheet asks for distance and travel time in one cell; the web form now
captures "distance from team meeting point" and "estimated travel time"
separately (the Excel export re-joins them into the single verbatim sheet row).

Existing free text is moved VERBATIM into `distance_from_meeting_point` rather
than being split on a guessed separator — "3 km, walking" would silently become
a travel time of "walking". A planner re-splits the handful of affected rows by
editing the day; nothing is lost in the meantime. The reverse re-joins the two
fields the same way the export does.
"""

from django.db import migrations, models


def move_combined_into_distance(apps, schema_editor):
    DIPDayPlan = apps.get_model("mobilization", "DIPDayPlan")
    for day in DIPDayPlan.objects.exclude(distance_time_from_takeoff="").only("id", "distance_time_from_takeoff"):
        day.distance_from_meeting_point = day.distance_time_from_takeoff
        day.save(update_fields=["distance_from_meeting_point"])


def rejoin_into_combined(apps, schema_editor):
    DIPDayPlan = apps.get_model("mobilization", "DIPDayPlan")
    for day in DIPDayPlan.objects.all().only("id", "distance_from_meeting_point", "estimated_travel_time"):
        day.distance_time_from_takeoff = " · ".join(p for p in (day.distance_from_meeting_point, day.estimated_travel_time) if p)
        day.save(update_fields=["distance_time_from_takeoff"])


class Migration(migrations.Migration):

    dependencies = [("mobilization", "0007_diplan_dipdayplan_dipplacelisting_and_more")]

    operations = [
        migrations.AddField(
            model_name="dipdayplan",
            name="distance_from_meeting_point",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="dipdayplan",
            name="estimated_travel_time",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.RunPython(move_combined_into_distance, rejoin_into_combined),
        migrations.RemoveField(model_name="dipdayplan", name="distance_time_from_takeoff"),
    ]
