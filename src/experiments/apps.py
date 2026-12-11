"""Experiments app metadata and configuration."""

from django.apps import AppConfig
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.models.signals import post_migrate


def _at_latest_migration(using, plan):
    """Whether this migrate ran forwards and left the experiments app fully migrated."""
    if any(backwards for _, backwards in plan or ()):
        return False
    executor = MigrationExecutor(connections[using])
    return not executor.migration_plan(executor.loader.graph.leaf_nodes("experiments"))


def requeue_outdated_calibrations(sender, using=DEFAULT_DB_ALIAS, plan=None, **kwargs):
    """Queue calibration of outdated instruments and of runs whose worker stopped.

    Runs after ``migrate``, which every deploy runs, so a scoring change reaches every
    stored instrument. A failed calibration is retried only if the method revision
    has changed since, so a broken package isn't recalibrated on every deploy.
    Does nothing after a rollback or a partial migrate, when the tables may not match
    the current models.
    """
    if not _at_latest_migration(using, plan):
        return
    from .cdi import calibration, cat
    from .models import Instrument

    for instrument in Instrument.objects.using(using):
        if instrument.status == Instrument.FAILED:
            retry = (
                instrument.method_revision is not None
                and instrument.method_revision < cat.METHOD_REVISION
            )
        else:
            retry = instrument.needs_calibration()
        if retry:
            calibration.queue_calibration(instrument)


class ExperimentsConfig(AppConfig):
    """Django app config for the experiments app."""

    name = "experiments"

    def ready(self):
        """Connect the recalibration hook and patch filer's admin.

        Filer's "Resize selected images" folder action is removed: it overwrites
        the originals in place, and stimuli are already scaled to the screen.

        Filer's file_icon_url gets an erroneous escapejs stripped from the icon URL.

        Django's escapejs converts '-' to r'-'; browsers then treat the backslash
        as a path separator, producing 'file/u002Dunknown.svg' (404) instead of
        'file-unknown.svg'. The URL is in a data-* HTML attribute, not inline JS,
        so no JavaScript escaping is needed.
        """
        from filer.admin.folderadmin import FolderAdmin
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
        FolderAdmin.actions = [a for a in FolderAdmin.actions if a != "resize_images"]
        post_migrate.connect(requeue_outdated_calibrations, sender=self)
