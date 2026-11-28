"""Experiments app metadata and configuration."""

from django.apps import AppConfig
from django.db.models.signals import post_migrate


def requeue_outdated_calibrations(sender, **kwargs):
    """Queue recalibration of instruments calibrated with an older method revision.

    Runs after ``migrate``, which every deploy runs, so a scoring change reaches every
    stored instrument. Instruments already calibrating are left alone.
    """
    from .cdi import calibration, cat
    from .models import Instrument

    outdated = Instrument.objects.filter(
        method_revision__lt=cat.METHOD_REVISION
    ).exclude(status=Instrument.CALIBRATING)
    for pk in outdated.values_list("pk", flat=True):
        calibration.calibrate_instrument.enqueue(pk)


class ExperimentsConfig(AppConfig):
    """Django app config for the experiments app."""

    name = "experiments"

    def ready(self):
        """Connect the recalibration hook and patch filer's file_icon_url.

        Filer's file_icon_url gets an erroneous escapejs stripped from the icon URL.

        Django's escapejs converts '-' to r'-'; browsers then treat the backslash
        as a path separator, producing 'file/u002Dunknown.svg' (404) instead of
        'file-unknown.svg'. The URL is in a data-* HTML attribute, not inline JS,
        so no JavaScript escaping is needed.
        """
        from filer.settings import FILER_TABLE_ICON_SIZE
        from filer.templatetags import filer_admin_tags as _filer_tags

        def file_icon_url(file):
            if not hasattr(file, "_file_icon_url_safe_cache"):
                context = _filer_tags.file_icon_context(
                    file, False, 2 * FILER_TABLE_ICON_SIZE, 2 * FILER_TABLE_ICON_SIZE
                )
                file._file_icon_url_safe_cache = context.get(
                    "highres_url", context["icon_url"]
                )
            return file._file_icon_url_safe_cache

        _filer_tags.register.simple_tag(file_icon_url)
        post_migrate.connect(requeue_outdated_calibrations, sender=self)
