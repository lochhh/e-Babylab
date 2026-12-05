"""Admin-facing views of background task results."""

from django_tasks_db.models import DBTaskResult


class CalibrationRun(DBTaskResult):
    """A queued or finished calibration of a CDI instrument."""

    TASK_PATH = "experiments.cdi.calibration.calibrate_instrument"

    class Meta:
        """Shown in the admin as calibration runs, not generic task results."""

        proxy = True
        verbose_name = "Instrument calibration run"
        verbose_name_plural = "Instrument calibration runs"
