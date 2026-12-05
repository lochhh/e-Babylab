from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("experiments", "0025_instrument_calibration_started"),
    ]

    operations = [
        migrations.RenameField(
            model_name="instrument",
            old_name="calibration_started",
            new_name="calibration_queued",
        ),
        migrations.AddField(
            model_name="instrument",
            name="calibration_heartbeat",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="instrument",
            name="calibration_done",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="instrument",
            name="calibration_total",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
