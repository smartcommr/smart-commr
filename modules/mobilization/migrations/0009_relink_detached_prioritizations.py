"""Re-link MOB-10 prioritizations that were stored detached from their assessment.

`materialize_prioritization` used to resolve the link by matching
`NeedsAssessment.id` — a value no device can know, because that row is created by
the materializer itself and no pull stream carries it. A handset can only send its
MOB-09 submission's `client_uuid`, so **every mobile-captured prioritization was
stored with `assessment = NULL`**: no sector scores for the tie-break in `rank()`,
and no join for the web. It failed silently, since the reference in the payload was
present and truthy (mobile `docs/BACKEND_SCORING_FIXES.md`, D4).

The service accepts all three spellings now. This repairs the rows already stored,
which the fix alone cannot reach.

Two deliberate choices:

* **The ranking is left alone.** Re-linking restores the join and the sector scores
  for everything computed from here on, but silently rewriting a stored ranking
  would change what a reviewer already saw and possibly acted on. Re-approval
  recomputes it; that is a person's call, not a migration's.
* **Only NULL links are touched**, and only where the payload's reference resolves.
  A row that already has an assessment is correct by construction.

Reverse is a no-op: un-linking correct rows would restore a bug.
"""

from django.core.exceptions import ValidationError
from django.db import migrations


def relink(apps, schema_editor):
    NeedPrioritization = apps.get_model("mobilization", "NeedPrioritization")
    NeedsAssessment = apps.get_model("mobilization", "NeedsAssessment")

    detached = NeedPrioritization.objects.filter(
        assessment__isnull=True, source_submission__isnull=False
    ).select_related("source_submission")

    relinked = 0
    for row in detached:
        ref = (row.source_submission.payload or {}).get("assessment")
        if not ref:
            continue
        try:
            found = (
                NeedsAssessment.objects.filter(id=ref).first()
                or NeedsAssessment.objects.filter(source_submission__client_uuid=ref).first()
                or NeedsAssessment.objects.filter(source_submission_id=ref).first()
            )
        except (ValidationError, ValueError, TypeError):
            continue
        if found is None:
            continue
        row.assessment = found
        row.save(update_fields=["assessment"])
        relinked += 1

    if relinked:
        print(f"  re-linked {relinked} prioritization(s) to their assessment")


class Migration(migrations.Migration):

    dependencies = [
        ("mobilization", "0008_split_dip_day_distance_travel_time"),
    ]

    operations = [
        migrations.RunPython(relink, migrations.RunPython.noop),
    ]
