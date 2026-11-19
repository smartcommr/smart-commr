"""
`Stakeholder.age_category` speaks the option list's vocabulary.

The column declared `varchar(8)` over a private scale ("18-24" … "65+") while the
form that fills it offered the seeded `age_category` list ("18_24_years" …
"65_plus_years"). A handset answering the field therefore sent 13 characters at a
column holding 8, and the reviewer's approval died mid-materialization as a
DataError — an HTTP 500 on `/review/<id>/action`, with the submission left
un-approvable rather than rejected with a reason.

Widened to `OptionItem.code`'s 64 and un-gated from `choices`, because the list is
admin-editable: a band an admin adds tomorrow is a valid answer this column must
be able to hold.

The fold rewrites rows captured under the old spelling. It is a **projection**, in
the same sense as `projects.0005`: `Submission.payload` keeps whatever the capture
said and is not touched, so a re-approval re-materializes from the source of
truth. The backwards pass restores the old spellings for the six seeded bands,
which is honest because the mapping is one-to-one — unlike the mob04 road-access
fold, nothing is lost in either direction.
"""

from django.db import migrations, models

OLD_TO_NEW = {
    "18-24": "18_24_years",
    "25-34": "25_34_years",
    "35-44": "35_44_years",
    "45-54": "45_54_years",
    "55-64": "55_64_years",
    "65+": "65_plus_years",
}
NEW_TO_OLD = {new: old for old, new in OLD_TO_NEW.items()}


def _remap(apps, mapping):
    Stakeholder = apps.get_model("mobilization", "Stakeholder")
    for old, new in mapping.items():
        Stakeholder.objects.filter(age_category=old).update(age_category=new)


def to_option_codes(apps, schema_editor):
    _remap(apps, OLD_TO_NEW)


def back_to_private_scale(apps, schema_editor):
    _remap(apps, NEW_TO_OLD)


class Migration(migrations.Migration):

    dependencies = [
        ("mobilization", "0009_relink_detached_prioritizations"),
    ]

    operations = [
        # Widen first: the fold writes values the old column could not hold.
        migrations.AlterField(
            model_name="stakeholder",
            name="age_category",
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.RunPython(to_option_codes, back_to_private_scale),
    ]
