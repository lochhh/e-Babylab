# Squashed from the CDI instrument package migrations before merging.

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('experiments', '0020_trialitem_attention_getter_dwell'),
        ('filer', '0018_alter_file_options'),
    ]

    operations = [
        migrations.CreateModel(
            name='InstrumentCalibration',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('length', models.PositiveSmallIntegerField()),
                ('sex', models.CharField(max_length=6)),
                ('age', models.PositiveSmallIntegerField()),
                ('alpha', models.FloatField()),
                ('beta', models.FloatField()),
                ('n', models.PositiveIntegerField()),
                ('flags', models.CharField(blank=True, max_length=50)),
            ],
        ),
        migrations.CreateModel(
            name='InstrumentQuality',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('length', models.PositiveSmallIntegerField()),
                ('sex', models.CharField(blank=True, max_length=6, null=True)),
                ('age', models.PositiveSmallIntegerField(blank=True, null=True)),
                ('n', models.PositiveIntegerField()),
                ('r', models.FloatField(blank=True, null=True)),
                ('rmse', models.FloatField()),
                ('age_only_rmse', models.FloatField()),
                ('warning', models.BooleanField(default=False)),
            ],
        ),
        migrations.AddField(
            model_name='cdiresult',
            name='word_id',
            field=models.IntegerField(blank=True, null=True, verbose_name='Wordbank item id'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='age_max',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='oldest age'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='age_min',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='youngest age'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='data_hash',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='instrument',
            name='error',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='form',
            field=models.CharField(blank=True, max_length=2),
        ),
        migrations.AddField(
            model_name='instrument',
            name='language',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='instrument',
            name='max_length',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='longest calibrated test'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='measure',
            field=models.CharField(blank=True, choices=[('production', 'production'), ('comprehension', 'comprehension')], max_length=13),
        ),
        migrations.AddField(
            model_name='instrument',
            name='method_revision',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='calibrated with method revision'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='n_children',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='Wordbank children'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='n_words',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='words'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='package',
            field=models.FileField(blank=True, upload_to='instruments/'),
        ),
        migrations.AddField(
            model_name='instrument',
            name='script_version',
            field=models.CharField(blank=True, max_length=20),
        ),
        migrations.AddField(
            model_name='instrument',
            name='split_seed',
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='status',
            field=models.CharField(choices=[('calibrating', 'calibrating'), ('ready', 'ready'), ('failed', 'failed')], default='calibrating', max_length=11),
        ),
        migrations.AddField(
            model_name='instrument',
            name='wordbank_retrieved',
            field=models.DateField(blank=True, null=True, verbose_name='Wordbank data retrieved'),
        ),
        migrations.AddField(
            model_name='subjectdata',
            name='cdi_flags',
            field=models.CharField(blank=True, max_length=200, verbose_name='CDI flags'),
        ),
        migrations.AlterField(
            model_name='experiment',
            name='instrument',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to='experiments.instrument'),
        ),
        migrations.AddConstraint(
            model_name='instrument',
            constraint=models.UniqueConstraint(condition=models.Q(('data_hash', ''), _negated=True), fields=('language', 'form', 'measure', 'data_hash', 'script_version'), name='unique_instrument_build'),
        ),
        migrations.AddField(
            model_name='instrumentcalibration',
            name='instrument',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='experiments.instrument'),
        ),
        migrations.AddField(
            model_name='instrumentquality',
            name='instrument',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='experiments.instrument'),
        ),
        migrations.AddConstraint(
            model_name='instrumentcalibration',
            constraint=models.UniqueConstraint(fields=('instrument', 'length', 'sex', 'age'), name='unique_calibration_cell'),
        ),
        migrations.RemoveField(
            model_name='experiment',
            name='assess_type',
        ),
        migrations.AddField(
            model_name='instrument',
            name='calibration_queued',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='calibration_heartbeat',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='calibration_done',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='calibration_total',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='instrument',
            name='created_on',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now, verbose_name='date created'),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name='subjectdata',
            name='cdi_estimate',
            field=models.FloatField(blank=True, default=None, null=True, verbose_name='Babylex CDI estimate'),
        ),
        migrations.AddField(
            model_name='subjectdata',
            name='cdi_irt_theta',
            field=models.FloatField(blank=True, default=None, null=True, verbose_name='CDI IRT theta'),
        ),
        migrations.AddField(
            model_name='subjectdata',
            name='cdi_theta_estimate',
            field=models.FloatField(blank=True, default=None, null=True, verbose_name='Theta-based CDI estimate'),
        ),
    ]
