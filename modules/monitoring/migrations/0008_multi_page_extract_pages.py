"""Phase 41 — a photographed attendance sheet becomes a bundle of pages.

The order of operations is the point of writing this by hand. `makemigrations`
offered to drop `source_image_id` first and create the pages afterwards, which would
have thrown away every photograph parked before this phase. So: create the table,
lift each extract's one image into its page 1, and only then drop the column.

The reverse does the same in reverse and is lossy by nature — a bundle cannot fit in a
single UUID column, so page 1 wins and the rest are dropped. That is correct for a
rollback: the pre-41 code can only render one image, and a stranded page-2 photograph
would be invisible either way.
"""

import common.mixins
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def lift_images_into_pages(apps, schema_editor):
    """Every pre-41 extract's single photograph becomes its page 1."""
    AttendanceExtract = apps.get_model("monitoring", "AttendanceExtract")
    AttendanceExtractPage = apps.get_model("monitoring", "AttendanceExtractPage")
    AttendanceExtractPage.objects.bulk_create(
        [
            AttendanceExtractPage(
                extract_id=extract.id,
                page_number=1,
                source_image_id=extract.source_image_id,
                # The page inherits the extract's state as best it maps: a bundle that
                # has been read has a page that has been read, and one that failed has a
                # page that failed. Anything else is a page still waiting.
                state={"extracting": "extracting", "failed": "failed"}.get(extract.state, "extracted" if extract.cells else "uploaded"),
                job_id=extract.job_id,
                model_tag=extract.model_tag,
                prompt_version=extract.prompt_version,
                preprocessing=extract.preprocessing or {},
                error=extract.error or "",
            )
            for extract in AttendanceExtract.objects.all().iterator()
        ],
        batch_size=500,
    )


def drop_pages_back_onto_extracts(apps, schema_editor):
    """Reverse: page 1's image returns to the column; later pages are lost."""
    AttendanceExtract = apps.get_model("monitoring", "AttendanceExtract")
    AttendanceExtractPage = apps.get_model("monitoring", "AttendanceExtractPage")
    for extract in AttendanceExtract.objects.all().iterator():
        first = AttendanceExtractPage.objects.filter(extract_id=extract.id).order_by("page_number").first()
        if first:
            extract.source_image_id = first.source_image_id
            extract.save(update_fields=["source_image_id"])


class Migration(migrations.Migration):

    dependencies = [
        ("monitoring", "0007_alter_attendanceextract_activity_source_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AttendanceExtractPage",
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
                ("extract", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="pages", to="monitoring.attendanceextract")),
            ],
            options={
                "ordering": ["page_number", "created_at"],
                "constraints": [models.UniqueConstraint(fields=("extract", "page_number"), name="uniq_attendance_extract_page_number")],
            },
        ),
        migrations.RunPython(lift_images_into_pages, drop_pages_back_onto_extracts),
        migrations.RemoveField(
            model_name="attendanceextract",
            name="source_image_id",
        ),
    ]
