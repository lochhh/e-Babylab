from django.db import migrations


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("django_tasks_database", "0021_conditional_partial_index_ordering"),
    ]

    operations = [
        migrations.CreateModel(
            name="CalibrationRun",
            fields=[],
            options={
                "verbose_name": "Instrument calibration run",
                "verbose_name_plural": "Instrument calibration runs",
                "proxy": True,
                "indexes": [],
                "constraints": [],
            },
            bases=("django_tasks_database.dbtaskresult",),
        ),
    ]
