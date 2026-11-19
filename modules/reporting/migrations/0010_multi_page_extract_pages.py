"""Phase 41 — a photographed payment sheet becomes a bundle of pages, and a payee
keeps the gender the form printed.

Hand-ordered for the same reason as `monitoring.0008`: `makemigrations` wanted to drop
`source_image_id` before the page table existed, which would have discarded every
photograph parked before this phase. Create, lift, then drop.
"""

import common.mixins
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def lift_images_into_pages(apps, schema_editor):
    """Every pre-41 extract's single photograph becomes its page 1."""
    PaymentExtract = apps.get_model("reporting", "PaymentExtract")
    PaymentExtractPage = apps.get_model("reporting", "PaymentExtractPage")
    PaymentExtractPage.objects.bulk_create(
        [
            PaymentExtractPage(
                extract_id=extract.id,
                page_number=1,
                source_image_id=extract.source_image_id,
                state={"extracting": "extracting", "failed": "failed"}.get(extract.state, "extracted" if extract.cells else "uploaded"),
                job_id=extract.job_id,
                model_tag=extract.model_tag,
                prompt_version=extract.prompt_version,
                preprocessing=extract.preprocessing or {},
                error=extract.error or "",
            )
            for extract in PaymentExtract.objects.all().iterator()
        ],
        batch_size=500,
    )


def drop_pages_back_onto_extracts(apps, schema_editor):
    """Reverse: page 1's image returns to the column; later pages are lost."""
    PaymentExtract = apps.get_model("reporting", "PaymentExtract")
    PaymentExtractPage = apps.get_model("reporting", "PaymentExtractPage")
    for extract in PaymentExtract.objects.all().iterator():
        first = PaymentExtractPage.objects.filter(extract_id=extract.id).order_by("page_number").first()
        if first:
            extract.source_image_id = first.source_image_id
            extract.save(update_fields=["source_image_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("reporting", "0009_alter_paymentextract_activity_source_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentrow",
            name="sex",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.CreateModel(
            name="PaymentExtractPage",
            fields=[
                ("id", models.UUIDField(default=common.mixins.uuid7, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(auto_now=True, null=True)),
                ("page_number", models.PositiveIntegerField(default=1)),
                ("source_image_id", models.UUIDField()),
                (
                    "state",
                    models.CharField(
                        choices=[("uploaded", "Uploaded"), ("extracting", "Extracting"), ("extracted", "Read"), ("failed", "Extraction failed")], db_index=True, default="uploaded", max_length=20
                    ),
                ),
                ("job_id", models.UUIDField(blank=True, null=True)),
                ("model_tag", models.CharField(blank=True, max_length=128)),
                ("prompt_version", models.CharField(blank=True, max_length=128)),
                ("preprocessing", models.JSONField(blank=True, default=dict)),
                ("error", models.CharField(blank=True, max_length=500)),
                ("created_by", models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("extract", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="pages", to="reporting.paymentextract")),
            ],
            options={
                "ordering": ["page_number", "created_at"],
                "constraints": [models.UniqueConstraint(fields=("extract", "page_number"), name="uniq_payment_extract_page_number")],
            },
        ),
        migrations.RunPython(lift_images_into_pages, drop_pages_back_onto_extracts),
        migrations.RemoveField(
            model_name="paymentextract",
            name="source_image_id",
        ),
    ]
