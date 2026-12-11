"""Tests for package-based instruments: model rules, registration, calibration task."""

import datetime
from types import SimpleNamespace

import pytest
from django.db.models import ProtectedError
from django.utils import timezone

from experiments.cdi import calibration, cat
from experiments.cdi import package as cdi_package
from experiments.models import Instrument, InstrumentCalibration, InstrumentQuality


@pytest.mark.parametrize(
    ("status", "revision", "requested", "heartbeat_minutes_ago", "expected"),
    [
        ("ready", cat.METHOD_REVISION, None, None, False),
        ("ready", cat.METHOD_REVISION, 10, None, False),
        ("ready", cat.METHOD_REVISION - 1, None, None, True),
        ("ready", None, None, None, True),
        ("ready", cat.METHOD_REVISION, 20, None, True),
        ("failed", cat.METHOD_REVISION, None, None, True),
        ("calibrating", cat.METHOD_REVISION - 1, None, 1, False),
        ("calibrating", None, None, 10, True),
        ("calibrating", None, None, None, False),
    ],
    ids=[
        "nothing-changed",
        "same-max-length",
        "older-revision",
        "never-calibrated",
        "longer-max-length",
        "failed",
        "calibrating-now",
        "worker-stopped",
        "queued",
    ],
)
def test_needs_calibration(
    instrument_row_factory, status, revision, requested, heartbeat_minutes_ago, expected
):
    """Recalibration runs after a failure, a revision change, a longer test, or when
    a run's worker has stopped sending heartbeats. A queued run isn't restarted.
    """
    heartbeat = (
        None
        if heartbeat_minutes_ago is None
        else timezone.now() - datetime.timedelta(minutes=heartbeat_minutes_ago)
    )
    instrument = instrument_row_factory(
        status=status, method_revision=revision, calibration_heartbeat=heartbeat
    )

    assert instrument.needs_calibration(requested) is expected


def test_queue_calibration_marks_the_instrument(instrument_row_factory, monkeypatch):
    """Queueing sets the status to calibrating straight away, with the time.

    The heartbeat and progress of any earlier run are cleared.
    """
    queued = []
    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=queued.append)
    )
    instrument = instrument_row_factory(
        status=Instrument.FAILED,
        calibration_heartbeat=timezone.now(),
        calibration_done=5,
        calibration_total=10,
    )

    calibration.queue_calibration(instrument)

    instrument.refresh_from_db()
    assert queued == [instrument.pk]
    assert instrument.status == Instrument.CALIBRATING
    assert timezone.now() - instrument.calibration_queued < datetime.timedelta(
        minutes=1
    )
    assert instrument.calibration_heartbeat is None
    assert instrument.calibration_done is instrument.calibration_total is None


@pytest.mark.parametrize(
    ("heartbeat_minutes_ago", "expected"),
    [(10, "FAILED"), (0, "RUNNING")],
    ids=["worker-stopped", "worker-alive"],
)
def test_queue_calibration_fails_the_stopped_workers_run(
    instrument_row_factory, monkeypatch, heartbeat_minutes_ago, expected
):
    """Requeueing after the worker stopped closes its run; a live run is left alone.

    Another instrument's run is never touched.
    """
    from django_tasks_db.models import DBTaskResult, get_date_max

    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=lambda pk: None)
    )
    instrument = instrument_row_factory(
        status=Instrument.CALIBRATING,
        calibration_heartbeat=timezone.now()
        - datetime.timedelta(minutes=heartbeat_minutes_ago),
    )
    other = instrument_row_factory()

    def run(pk):
        return DBTaskResult.objects.create(
            task_path="experiments.cdi.calibration.calibrate_instrument",
            args_kwargs={"args": [pk], "kwargs": {}},
            backend_name="default",
            run_after=get_date_max(),
            status="RUNNING",
        )

    own, others = run(instrument.pk), run(other.pk)

    calibration.queue_calibration(instrument)

    own.refresh_from_db()
    others.refresh_from_db()
    assert own.status == expected
    assert (own.finished_at is not None) is (expected == "FAILED")
    assert others.status == "RUNNING"


def test_str_names_language_form_measure_and_wordbank_date(instrument_row_factory):
    """Instruments are named by language, form, measure and Wordbank retrieval date."""
    assert (
        str(instrument_row_factory()) == "Norwegian WS production · Wordbank 2026-11-27"
    )


def test_deleting_a_used_instrument_is_blocked(
    instrument_row_factory, experiment_factory
):
    """An instrument that an experiment uses can't be deleted."""
    instrument = instrument_row_factory()
    experiment = experiment_factory()
    experiment.instrument = instrument
    experiment.save()

    with pytest.raises(ProtectedError):
        instrument.delete()


@pytest.mark.parametrize(
    ("length", "ages", "expected"),
    [
        (10, None, [23, 24]),
        (10, range(22, 24), [23]),
        (7, None, [22]),
        (8, None, []),
    ],
    ids=["all-ages", "within-age-range", "other-length", "no-warnings"],
)
def test_warned_ages(instrument_row_factory, length, ages, expected):
    """Ages with a quality warning or a flagged cell at the test length are warned."""
    instrument = instrument_row_factory()
    for cell_length, age, flags in (
        (10, 22, ""),
        (10, 23, "small_cell"),
        (7, 22, "fallback"),
    ):
        InstrumentCalibration.objects.create(
            instrument=instrument,
            length=cell_length,
            sex="Female",
            age=age,
            alpha=0,
            beta=1,
            n=25,
            flags=flags,
        )
    # the all-ages row (age None) summarises the others, so it adds no age
    for age, warning in ((22, False), (24, True), (None, True)):
        InstrumentQuality.objects.create(
            instrument=instrument,
            length=10,
            age=age,
            n=10,
            r=0.5 if warning else 0.95,
            rmse=10,
            age_only_rmse=50,
            warning=warning,
        )

    assert instrument.warned_ages(length, ages) == expected


def test_register_creates_a_ready_instrument(db, cdi_instrument):
    """Registering the fixture stores its metadata and calibrates it."""
    instrument = cdi_instrument

    assert instrument.status == Instrument.READY
    assert instrument.method_revision == cat.METHOD_REVISION
    assert (instrument.language, instrument.form, instrument.measure) == (
        "Norwegian",
        "WS",
        "production",
    )
    assert (instrument.age_min, instrument.age_max) == (22, 24)
    assert instrument.n_children == 240
    assert instrument.max_length == 10
    assert instrument.package.name.endswith(".cdi.zip")
    assert instrument.instrumentcalibration_set.count() == 6 * 2 * 3
    assert instrument.instrumentquality_set.filter(age=None, sex=None).count() == 6
    # every child is simulated twice: train fit plus held-out check, then final fit
    assert instrument.calibration_done == instrument.calibration_total == 2 * 240
    assert instrument.calibration_heartbeat is not None


def test_register_rejects_a_duplicate(db, cdi_instrument, fixture_package_bytes):
    """Registering the same build again points to the existing instrument."""
    before = Instrument.objects.count()

    with pytest.raises(cdi_package.DuplicatePackageError) as excinfo:
        cdi_package.register(fixture_package_bytes, "again.cdi.zip")

    assert excinfo.value.existing == cdi_instrument
    assert Instrument.objects.count() == before


@pytest.mark.parametrize(
    ("requested", "expected"), [(None, 50), (12, 12), (5000, None)]
)
def test_register_caps_max_length(
    db, monkeypatch, package_variant, requested, expected
):
    """max_length defaults to 50 and is capped at the number of words."""
    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=lambda pk: None)
    )
    data = package_variant()

    instrument = cdi_package.register(data, "copy.cdi.zip", requested)

    assert instrument.max_length == (expected or instrument.n_words)
    assert instrument.status == Instrument.CALIBRATING


def test_calibration_failure_is_recorded(db, monkeypatch, package_variant):
    """A failed calibration leaves the instrument failed, with the error."""

    def boom(package, max_length, progress):
        raise RuntimeError("simulation exploded")

    monkeypatch.setattr(calibration, "run_calibration", boom)

    instrument = cdi_package.register(package_variant(), "copy.cdi.zip", 6)

    instrument.refresh_from_db()
    assert instrument.status == Instrument.FAILED
    assert "simulation exploded" in instrument.error


def test_load_parses_each_instrument_once(db, cdi_instrument):
    """Loading an instrument's package is cached per process."""
    assert cdi_package.load(cdi_instrument) is cdi_package.load(cdi_instrument)
    assert cdi_package.load(cdi_instrument).n_words == cdi_instrument.n_words


def test_failed_extension_keeps_the_working_calibration(
    db, monkeypatch, package_variant
):
    """If extending fails, the instrument stays usable at its old length."""
    instrument = cdi_package.register(package_variant(), "copy.cdi.zip", 5)
    instrument.refresh_from_db()
    assert instrument.status == Instrument.READY

    def boom(package, max_length, progress):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(calibration, "run_calibration", boom)
    instrument.max_length = 6
    instrument.save()

    calibration.calibrate_instrument.call(instrument.pk)

    instrument.refresh_from_db()
    assert instrument.status == Instrument.READY
    assert instrument.max_length == 5
    assert "Extending the calibration to 6 items failed: out of memory" in (
        instrument.error
    )
    assert set(
        instrument.instrumentcalibration_set.values_list("length", flat=True)
    ) == {5}


def test_instruments_record_when_they_were_created(instrument_row_factory):
    """Like experiments, an instrument stores the date it was created."""
    before = timezone.now()

    instrument = instrument_row_factory()

    assert before <= instrument.created_on <= timezone.now()


@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("cdi_estimate", "Babylex CDI estimate"),
        ("cdi_theta_estimate", "Theta-based CDI estimate"),
        ("cdi_irt_theta", "CDI IRT theta"),
        ("cdi_flags", "CDI flags"),
    ],
)
def test_participant_cdi_fields_are_labelled_cdi(field, label):
    """The results admin shows CDI in capitals, not "Cdi"."""
    from experiments.models import SubjectData

    assert SubjectData._meta.get_field(field).verbose_name == label
