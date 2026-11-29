from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("experiments", "0027_instrument_created_on"),
    ]

    operations = [
        migrations.AlterField(
            model_name="subjectdata",
            name="cdi_estimate",
            field=models.FloatField(
                blank=True, default=None, null=True, verbose_name="CDI estimate"
            ),
        ),
    ]
