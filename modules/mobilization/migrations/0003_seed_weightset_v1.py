"""Seed the v1 MOB-09 scoring weight-set from the SRD defaults (W-MOB09-040). Idempotent."""

from django.db import migrations


def seed_v1(apps, schema_editor):
    from mobilization.scoring import default_weights

    ScoringWeightSet = apps.get_model("mobilization", "ScoringWeightSet")
    if not ScoringWeightSet.objects.filter(version=1).exists():
        ScoringWeightSet.objects.create(version=1, label="v1 (SRD defaults)", weights=default_weights(), notes="Seeded from SRD §Needs-Scoring.")


def unseed_v1(apps, schema_editor):
    ScoringWeightSet = apps.get_model("mobilization", "ScoringWeightSet")
    ScoringWeightSet.objects.filter(version=1).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("mobilization", "0002_needsassessment_needprioritization_scoringweightset_and_more"),
    ]

    operations = [migrations.RunPython(seed_v1, unseed_v1)]
