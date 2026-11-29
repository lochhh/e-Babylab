"""Admin for instrument calibration runs, in place of the raw task results."""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from django_tasks_db.admin import DBTaskResultAdmin
from django_tasks_db.models import DBTaskResult

from experiments.models import Instrument

from .models import CalibrationRun


@admin.register(CalibrationRun)
class CalibrationRunAdmin(DBTaskResultAdmin):
    """Calibration runs of CDI instruments, with their status and any traceback."""

    list_display = ("instrument", "status", "enqueued_at", "started_at", "finished_at")
    list_filter = ("status",)

    def get_queryset(self, request):
        """Only calibration tasks."""
        return super().get_queryset(request).filter(task_path=CalibrationRun.TASK_PATH)

    @admin.display(description="Instrument")
    def instrument(self, obj):
        """Link to the calibrated instrument."""
        pk = obj.args_kwargs["args"][0]
        instrument = Instrument.objects.filter(pk=pk).first()
        if instrument is None:
            return f"Deleted instrument {pk}"
        return format_html(
            '<a href="{}">{}</a>',
            reverse("admin:experiments_instrument_change", args=(pk,)),
            instrument,
        )


admin.site.unregister(DBTaskResult)
