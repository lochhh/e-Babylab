"""Calibrate a CDI instrument now, in this process, instead of on the worker."""

from django.core.management.base import BaseCommand, CommandError

from experiments.cdi.calibration import calibrate_instrument
from experiments.models import Instrument


class Command(BaseCommand):
    """Run the calibration task synchronously for one instrument."""

    help = "Calibrate a CDI instrument now (the same job the background worker runs)."

    def add_arguments(self, parser):
        """Take the instrument id and an optional longer max length."""
        parser.add_argument("instrument_id", type=int)
        parser.add_argument(
            "--max-length",
            type=int,
            help="Extend calibration to this many items (it can't be lowered).",
        )

    def handle(self, *args, instrument_id, max_length=None, **options):
        """Calibrate and report the outcome."""
        try:
            instrument = Instrument.objects.get(pk=instrument_id)
        except Instrument.DoesNotExist as exc:
            raise CommandError(f"No instrument with id {instrument_id}.") from exc
        if max_length:
            instrument.max_length = max(
                instrument.max_length, min(max_length, instrument.n_words)
            )
            instrument.save(update_fields=["max_length"])
        calibrate_instrument.call(instrument_id)
        instrument.refresh_from_db()
        if instrument.status == Instrument.FAILED:
            raise CommandError(f"Calibration failed: {instrument.error}")
        self.stdout.write(
            f"{instrument}: {instrument.status}, calibrated for 5-"
            f"{instrument.max_length} items."
        )
