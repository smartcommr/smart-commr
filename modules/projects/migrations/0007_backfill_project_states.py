"""
Give every pre-existing project the states it covers (W-SYS-023).

Projects predate their geography, so on the day this ships every one of them
covers nowhere — and a project covering nowhere accepts no communities at all.
Two rules, in order:

  1. The distinct states of the communities already mapped into it. This is the
     project's real footprint, recovered from the only place it was ever
     recorded.
  2. If it has no communities yet, **every active state**. An administrator
     narrows it; the alternative was leaving the set empty and teaching every
     later check that empty means "unrestricted", which would have made the one
     value that should fail closed the one value that fails open.

Both rules write rows, so after this migration "no states" is a state the data
cannot be in, and `state_out_of_scope` needs no special case.
"""

from django.db import migrations

from common.mixins import uuid7


def backfill(apps, schema_editor):
    Project = apps.get_model("projects", "Project")
    ProjectState = apps.get_model("projects", "ProjectState")
    Community = apps.get_model("projects", "Community")
    State = apps.get_model("refdata", "State")

    all_active = list(State.objects.filter(active=True).values_list("id", flat=True))

    rows = []
    for project in Project.objects.all().iterator():
        state_ids = list(Community.objects.filter(project_id=project.id).values_list("state_id", flat=True).distinct())
        for state_id in state_ids or all_active:
            if state_id:
                rows.append(ProjectState(id=uuid7(), project_id=project.id, state_id=state_id))
    ProjectState.objects.bulk_create(rows, batch_size=500, ignore_conflicts=True)


def unbackfill(apps, schema_editor):
    apps.get_model("projects", "ProjectState").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("projects", "0006_projectstate_project_states_and_more"),
        ("refdata", "0003_backfill_blank_reference_codes"),
    ]

    operations = [migrations.RunPython(backfill, unbackfill)]
