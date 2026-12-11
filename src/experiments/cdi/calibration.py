"""Calibrate CDI estimates per test length, age and sex; check them on held-out data.

The calibration simulates e-Babylab's own adaptive test (``cat``) on the packaged
Wordbank children, then fits ``true total ~ alpha + beta * mode`` for every test
length, age and sex.
"""

import dataclasses
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import pandas as pd
from django.db import transaction
from django.tasks import TaskResultStatus, task
from django.utils import timezone

from . import cat
from .package import SEXES, Fit, Package, Sex

logger = logging.getLogger(__name__)

MIN_LENGTH = 5
MIN_CELL = 3  # fewer children (or no spread in the mode): borrow the nearest fitted age
SMALL_CELL = 20  # fewer children: flag the cell
R_WARN = 0.9
RMSE_WARN_RATIO = 0.8
HEARTBEAT_INTERVAL = 10  # seconds between progress writes while calibrating


@dataclass(frozen=True)
class CalibrationFit:
    """The calibration line for one test length, sex and age."""

    length: int
    sex: str
    age: int
    alpha: float
    beta: float
    n: int
    flags: tuple[str, ...]


@dataclass(frozen=True)
class QualityRow:
    """Held-out accuracy for one test length, age and sex (``None`` = pooled)."""

    length: int
    sex: str | None
    age: int | None
    n: int
    r: float | None
    rmse: float
    age_only_rmse: float
    warning: bool


def _nearest(fitted: dict[tuple[str, int], tuple[float, float]], sex: str, age: int):
    same = [key for key in fitted if key[0] == sex] or list(fitted)
    return min(same, key=lambda key: (abs(key[1] - age), key[1]))


def fit_calibration(
    modes: np.ndarray,
    totals: np.ndarray,
    ages: np.ndarray,
    sexes: np.ndarray,
    ages_range: Sequence[int],
    max_length: int,
) -> list[CalibrationFit]:
    """Fit ``total ~ alpha + beta * mode`` per test length, sex and age.

    Each cell is fitted on its own children. A cell with fewer than ``MIN_CELL``
    children, or no spread in the mode, uses the nearest fitted age of the same sex
    (the younger on a tie; the other sex if this sex has none) and is flagged
    ``fallback``. A cell with fewer than ``SMALL_CELL`` children is flagged
    ``small_cell``.

    Args:
        modes: Mode after each item, shape ``(n_children, max_length)``.
        totals: Full-CDI score of each child.
        ages: Age in months of each child.
        sexes: ``"Female"`` or ``"Male"`` for each child.
        ages_range: Every age of the instrument.
        max_length: Longest test length to fit.

    Returns:
        One fit per length ``MIN_LENGTH..max_length``, sex and age.

    Raises:
        ValueError: If no cell can be fitted at some length.

    """
    fits = []
    for length in range(MIN_LENGTH, max_length + 1):
        column = modes[:, length - 1]
        fitted: dict[tuple[str, int], tuple[float, float]] = {}
        counts = {}
        for sex in SEXES:
            for age in ages_range:
                selected = (ages == age) & (sexes == sex)
                counts[(sex, age)] = int(selected.sum())
                x, y = column[selected], totals[selected]
                if len(x) >= MIN_CELL and np.ptp(x) > 0:
                    beta, alpha = np.polyfit(x, y, 1)
                    fitted[(sex, age)] = (float(alpha), float(beta))
        if not fitted:
            raise ValueError(f"No age and sex could be fitted at test length {length}.")
        for sex in SEXES:
            for age in ages_range:
                flags = []
                if (sex, age) in fitted:
                    alpha, beta = fitted[(sex, age)]
                else:
                    flags.append("fallback")
                    alpha, beta = fitted[_nearest(fitted, sex, age)]
                if counts[(sex, age)] < SMALL_CELL:
                    flags.append("small_cell")
                fits.append(
                    CalibrationFit(
                        length, sex, age, alpha, beta, counts[(sex, age)], tuple(flags)
                    )
                )
    return fits


def quality_warning(r: float | None, rmse: float, age_only_rmse: float) -> bool:
    """Whether held-out results are poor enough to warn researchers.

    Args:
        r: Correlation of estimates with true totals, or ``None`` if not computable.
        rmse: Root-mean-square error of the estimates.
        age_only_rmse: RMSE of guessing each child's total from their age and sex.

    Returns:
        True if ``r < R_WARN`` or ``rmse >= RMSE_WARN_RATIO * age_only_rmse``.

    """
    return (r is not None and r < R_WARN) or rmse >= RMSE_WARN_RATIO * age_only_rmse


def assess_quality(
    calibration: Sequence[CalibrationFit],
    modes: np.ndarray,
    totals: np.ndarray,
    ages: np.ndarray,
    sexes: np.ndarray,
    train_means: dict[tuple[int, str], float],
    max_total: int,
) -> list[QualityRow]:
    """Score held-out children with a calibration and summarise the accuracy.

    Args:
        calibration: Fits from the training children.
        modes: Held-out children's mode after each item,
            shape ``(n_children, max_length)``.
        totals: Their full-CDI scores.
        ages: Their ages in months.
        sexes: Their sexes.
        train_means: Mean training total per (age, sex), the age-only guess.
        max_total: Highest possible full-CDI score, the upper clamp.

    Returns:
        Rows per (length, age, sex), (length, age, pooled sexes) and
        (length, all children).
        Only the per-age rows with pooled sexes carry warnings.

    """
    lines = {(f.length, f.sex, f.age): f for f in calibration}
    lengths = sorted({f.length for f in calibration})
    cells = sorted({(f.age, f.sex) for f in calibration})
    baseline = np.array(
        [train_means[(int(a), str(s))] for a, s in zip(ages, sexes, strict=True)]
    )
    rows = []
    for length in lengths:
        estimates = np.array(
            [
                cat.calibrated_estimate(
                    int(m),
                    lines[(length, str(s), int(a))].alpha,
                    lines[(length, str(s), int(a))].beta,
                    max_total,
                )
                for m, a, s in zip(modes[:, length - 1], ages, sexes, strict=True)
            ]
        )

        def summarise(selected, age, sex, warn, length=length, estimates=estimates):
            n = int(selected.sum())
            if n == 0:
                return
            e, t, b = estimates[selected], totals[selected], baseline[selected]
            rmse = float(np.sqrt(np.mean((e - t) ** 2)))
            age_only = float(np.sqrt(np.mean((b - t) ** 2)))
            r = (
                float(np.corrcoef(e, t)[0, 1])
                if n >= MIN_CELL and np.std(e) > 0 and np.std(t) > 0
                else None
            )
            warning = warn and quality_warning(r, rmse, age_only)
            rows.append(QualityRow(length, sex, age, n, r, rmse, age_only, warning))

        for age, sex in cells:
            summarise((ages == age) & (sexes == sex), age, sex, warn=False)
        for age in sorted({age for age, _ in cells}):
            summarise(ages == age, age, None, warn=True)
        summarise(np.ones(len(totals), dtype=bool), None, None, warn=False)
    return rows


def simulate_modes(
    package: Package,
    fit: Fit,
    rows: np.ndarray,
    max_length: int,
    on_child: Callable[[], None] | None = None,
) -> np.ndarray:
    """Run the adaptive test on packaged children and record the mode after each item.

    Args:
        package: The instrument package.
        fit: ``"all"`` or ``"train"``: which IRT parameters and norms to use.
        rows: Indices of the children to simulate.
        max_length: Number of items to administer.
        on_child: Called after each child is simulated.

    Returns:
        Modes, shape ``(len(rows), max_length)``.

    """
    bank = cat.make_item_bank(*package.irt(fit))
    cohort = package.cohort
    norms = {
        (sex, age): package.norms(fit, sex, age)
        for sex in SEXES
        for age in package.ages
    }
    modes = np.zeros((len(rows), max_length), dtype=int)
    for k, i in enumerate(rows):
        items, responses = cat.simulate_test(bank, cohort.answers[i], max_length)
        # validation guarantees Female/Male
        cell = (cast(Sex, str(cohort.sex[i])), int(cohort.age[i]))
        modes[k] = cat.modes_after_each_item(
            norms[cell], items, responses, package.max_total
        )
        if on_child:
            on_child()
    return modes


def run_calibration(
    package: Package,
    max_length: int,
    progress: Callable[[int, int], None] | None = None,
) -> tuple[list[CalibrationFit], list[QualityRow]]:
    """Calibrate an instrument and check the calibration on held-out children.

    Fits on the training children with the ``train`` norms and IRT, scores the test
    children with that fit to measure quality, then refits on all children with the
    ``all`` norms and IRT for scoring.

    Args:
        package: The instrument package.
        max_length: Longest test length to calibrate.
        progress: Called with (children simulated, children to simulate) after each
            child. Every child is simulated twice: in the training fit or the
            held-out check, then in the final fit.

    Returns:
        The final calibration (all children) and the quality rows (held-out children).

    """
    cohort = package.cohort
    train = np.flatnonzero(cohort.split == "train")
    test = np.flatnonzero(cohort.split == "test")
    total = 2 * len(cohort.total)
    done = 0

    def on_child():
        nonlocal done
        done += 1
        if progress:
            progress(done, total)

    def fit(rows, which):
        modes = simulate_modes(package, which, rows, max_length, on_child)
        return modes, fit_calibration(
            modes,
            cohort.total[rows],
            cohort.age[rows],
            cohort.sex[rows],
            package.ages,
            max_length,
        )

    _, train_fit = fit(train, "train")
    train_totals = pd.DataFrame(
        {
            "age": cohort.age[train],
            "sex": cohort.sex[train],
            "total": cohort.total[train],
        }
    )
    cell_index = pd.MultiIndex.from_product([package.ages, SEXES])
    means = (
        train_totals.groupby(["age", "sex"])["total"]
        .mean()
        .reindex(cell_index)
        .fillna(train_totals["total"].mean())
    )
    train_means = {
        (int(age), str(sex)): float(means.loc[(age, sex)])
        for age in package.ages
        for sex in SEXES
    }
    test_modes = simulate_modes(package, "train", test, max_length, on_child)
    quality = assess_quality(
        train_fit,
        test_modes,
        cohort.total[test],
        cohort.age[test],
        cohort.sex[test],
        train_means,
        package.max_total,
    )
    _, final = fit(np.arange(len(cohort.total)), "all")
    return final, quality


# --- Background task (Django) ---------------------------------------------------------


def queue_calibration(instrument) -> None:
    """Mark an instrument as calibrating and queue its calibration task.

    Marking it first keeps a second request (e.g. another deploy's migrate) from
    queueing the same work again. If the previous run's worker stopped, that run's
    task result is marked failed, since no worker will ever finish it.

    Args:
        instrument: The :class:`~experiments.models.Instrument` to calibrate.

    """
    if instrument.worker_stopped():
        from background_tasks.models import CalibrationRun

        CalibrationRun.objects.filter(
            task_path=CalibrationRun.TASK_PATH,
            args_kwargs__args__0=instrument.pk,
            status=TaskResultStatus.RUNNING,
        ).update(
            status=TaskResultStatus.FAILED,
            finished_at=timezone.now(),
            traceback="The worker stopped responding; the calibration was requeued.",
        )
    instrument.status = instrument.CALIBRATING
    instrument.calibration_queued = timezone.now()
    instrument.calibration_heartbeat = None
    instrument.calibration_done = instrument.calibration_total = None
    type(instrument).objects.filter(pk=instrument.pk).update(
        status=instrument.status,
        calibration_queued=instrument.calibration_queued,
        calibration_heartbeat=None,
        calibration_done=None,
        calibration_total=None,
    )
    calibrate_instrument.enqueue(instrument.pk)


@task
def calibrate_instrument(instrument_id: int) -> None:
    """Calibrate an instrument up to its max_length and store calibration and quality.

    Sets the status to ``ready`` (tagged with ``cat.METHOD_REVISION``) or ``failed``
    with the error, then re-scores participants left with ``pending_calibration``.
    While it runs, it records a heartbeat and how many children it has simulated,
    so a stopped worker can be told apart from a slow one.

    Args:
        instrument_id: Primary key of the instrument.

    """
    from ..models import (
        Instrument,
        InstrumentCalibration,
        InstrumentQuality,
        SubjectData,
    )
    from . import package as cdi_package
    from . import run

    rows = Instrument.objects.filter(pk=instrument_id)
    rows.update(
        status=Instrument.CALIBRATING,
        error="",
        calibration_heartbeat=timezone.now(),
        calibration_done=0,
        calibration_total=None,
    )
    last_beat = time.monotonic()

    def heartbeat(done, total):
        """Record progress, at most every HEARTBEAT_INTERVAL seconds and at the end."""
        nonlocal last_beat
        if done < total and time.monotonic() - last_beat < HEARTBEAT_INTERVAL:
            return
        last_beat = time.monotonic()
        rows.update(
            calibration_heartbeat=timezone.now(),
            calibration_done=done,
            calibration_total=total,
        )

    instrument = rows.get()
    # A current calibration still serves the lengths it covers if extending fails.
    calibrated_length = (
        max(instrument.instrumentcalibration_set.values_list("length", flat=True))
        if instrument.method_revision == cat.METHOD_REVISION
        and instrument.instrumentcalibration_set.exists()
        else None
    )
    try:
        fits, quality = run_calibration(
            cdi_package.load(instrument), instrument.max_length, heartbeat
        )
    except Exception as exc:
        logger.exception("Calibrating instrument %s failed", instrument_id)
        reason = str(exc) or type(exc).__name__
        if calibrated_length:
            rows.update(
                status=Instrument.READY,
                max_length=calibrated_length,
                error=f"Extending the calibration to {instrument.max_length} items"
                f" failed: {reason}",
            )
        else:
            rows.update(status=Instrument.FAILED, error=reason)
        return
    with transaction.atomic():
        instrument.instrumentcalibration_set.all().delete()
        instrument.instrumentquality_set.all().delete()
        InstrumentCalibration.objects.bulk_create(
            InstrumentCalibration(
                instrument=instrument,
                length=f.length,
                sex=f.sex,
                age=f.age,
                alpha=f.alpha,
                beta=f.beta,
                n=f.n,
                flags=",".join(f.flags),
            )
            for f in fits
        )
        InstrumentQuality.objects.bulk_create(
            InstrumentQuality(instrument=instrument, **dataclasses.asdict(q))
            for q in quality
        )
        rows.update(
            status=Instrument.READY, method_revision=cat.METHOD_REVISION, error=""
        )
    pending = SubjectData.objects.filter(
        experiment__instrument=instrument, cdi_flags__contains="pending_calibration"
    )
    for subject_id in pending.values_list("pk", flat=True):
        try:
            run.estimate_cdi(subject_id)
        except run.MissingDemographicsError as exc:
            logger.error("Can't re-score: %s", exc)
        except Exception:
            logger.exception("Re-scoring participant %s failed", subject_id)
