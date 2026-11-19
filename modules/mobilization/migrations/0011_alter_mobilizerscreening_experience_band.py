"""
`MobilizerScreening.experience_band` is sized to hold an option-list code.

Widening only — no values move, because this field's three spellings already
agree: MOB-02 pins `["1-5", "5-10", "10-15", "15-20"]` as a schema `enum`, the
seeded `experience_band` list uses the same four codes, and `ExperienceBand`
names them again. That agreement is what kept this column out of the failure
`Stakeholder.age_category` hit in 0010, where the schema pinned nothing and an
unvalidated 13-character code met an 8-character column as a 500 on approval.

The old `max_length=16` was the enum's own length restated in a second place, so
a later revision to the enum would have had to remember this column or turn a
validation concern into a DataError. 64 is `refdata.OptionItem.code`'s width: the
column now only has to store what validation already admitted.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("mobilization", "0010_alter_stakeholder_age_category"),
    ]

    operations = [
        migrations.AlterField(
            model_name="mobilizerscreening",
            name="experience_band",
            field=models.CharField(blank=True, choices=[("1-5", "1–5 years"), ("5-10", "5–10 years"), ("10-15", "10–15 years"), ("15-20", "15–20 years")], max_length=64),
        ),
    ]
