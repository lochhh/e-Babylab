"""Tests for package-based instruments: model rules, registration, calibration task."""

import datetime
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from django.db.models import ProtectedError

from experiments.cdi import calibration, cat
from experiments.cdi import package as cdi_package
from experiments.models import Instrument, InstrumentCalibration, InstrumentQuality


def _instrument(**fields):
    values = {
        "instr_name": "Norwegian WS production",
        "language": "Norwegian",
        "form": "WS",
        "measure": "production",
        "data_hash": "a" * 64,
        "script_version": "1",
        "n_words": 731,
        "age_min": 22,
        "age_max": 24,
        "wordbank_retrieved": datetime.date(2026, 11, 27),
        "max_length": 10,
        "status": Instrument.READY,
        "method_revision": cat.METHOD_REVISION,
    }
    values.update(fields)
    return Instrument.objects.create(**values)


@pytest.mark.parametrize(
    ("status", "revision", "requested", "expected"),
    [
        ("ready", cat.METHOD_REVISION, None, False),
        ("ready", cat.METHOD_REVISION, 10, False),
        ("ready", cat.METHOD_REVISION - 1, None, True),
        ("ready", None, None, True),
        ("ready", cat.METHOD_REVISION, 20, True),
        ("failed", cat.METHOD_REVISION, None, True),
        ("calibrating", cat.METHOD_REVISION - 1, None, False),
    ],
    ids=[
        "nothing-changed",
        "same-max-length",
        "older-revision",
        "never-calibrated",
        "longer-max-length",
        "failed",
        "already-calibrating",
    ],
)
def test_needs_calibration(db, status, revision, requested, expected):
    """Recalibration runs only after a failure, a revision change or a longer test."""
    instrument = _instrument(status=status, method_revision=revision)

    assert instrument.needs_calibration(requested) is expected


def test_str_names_language_form_measure_and_wordbank_month(db):
    """Instruments are named by language, form, measure and Wordbank month."""
    assert str(_instrument()) == "Norwegian WS production · Wordbank 2026-11"


def test_deleting_a_used_instrument_is_blocked(db, experiment_factory):
    """An instrument that an experiment uses can't be deleted."""
    instrument = _instrument()
    experiment = experiment_factory()
    experiment.instrument = instrument
    experiment.save()

    with pytest.raises(ProtectedError):
        instrument.delete()


def test_warned_lengths(db):
    """Lengths with a quality warning or a flagged cell are warned lengths."""
    instrument = _instrument()
    for length, flags in ((5, ""), (7, "small_cell")):
        InstrumentCalibration.objects.create(
            instrument=instrument,
            length=length,
            sex="Female",
            age=22,
            alpha=0,
            beta=1,
            n=25,
            flags=flags,
        )
    for length, warning in ((8, False), (9, True)):
        InstrumentQuality.objects.create(
            instrument=instrument,
            length=length,
            age=22,
            n=10,
            r=0.95,
            rmse=10,
            age_only_rmse=50,
            warning=warning,
        )

    assert instrument.warned_lengths() == {7, 9}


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
    db, monkeypatch, fixture_package_bytes, requested, expected
):
    """max_length defaults to 50 and is capped at the number of words."""
    monkeypatch.setattr(
        calibration, "calibrate_instrument", SimpleNamespace(enqueue=lambda pk: None)
    )
    data = _as_new_build(fixture_package_bytes)

    instrument = cdi_package.register(data, "copy.cdi.zip", requested)

    assert instrument.max_length == (expected or instrument.n_words)
    assert instrument.status == Instrument.CALIBRATING


def test_calibration_failure_is_recorded(db, monkeypatch, fixture_package_bytes):
    """A failed calibration leaves the instrument failed, with the error."""

    def boom(package, max_length):
        raise RuntimeError("simulation exploded")

    monkeypatch.setattr(calibration, "run_calibration", boom)

    instrument = cdi_package.register(
        _as_new_build(fixture_package_bytes), "copy.cdi.zip", 6
    )

    instrument.refresh_from_db()
    assert instrument.status == Instrument.FAILED
    assert "simulation exploded" in instrument.error


def test_load_parses_each_instrument_once(db, cdi_instrument):
    """Loading an instrument's package is cached per process."""
    assert cdi_package.load(cdi_instrument) is cdi_package.load(cdi_instrument)
    assert cdi_package.load(cdi_instrument).n_words == cdi_instrument.n_words


def _as_new_build(data):
    """The fixture with another script version, so it registers as a new build."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as dst:
        for name in src.namelist():
            content = src.read(name)
            if name == "instrument.json":
                meta = json.loads(content)
                meta["script_version"] = "test"
                content = json.dumps(meta).encode()
            dst.writestr(name, content)
    return buf.getvalue()
