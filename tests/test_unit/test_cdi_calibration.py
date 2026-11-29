"""Unit tests for CDI calibration and quality fitting."""

import numpy as np
import pytest

from experiments.cdi import calibration
from experiments.cdi.package import read_package

AGES = (22, 23, 24)
SEXES = ("Female", "Male")


def _cells(n_per_cell, max_length=6, alpha_by_age=None, constant=()):
    """Synthetic children whose totals lie exactly on total = alpha(age) + 2 * mode.

    ``n_per_cell`` maps (age, sex) to a child count (default 25); cells in
    ``constant`` all get the same mode.
    """
    rng = np.random.default_rng(0)
    alpha_by_age = alpha_by_age or dict.fromkeys(AGES, 3.0)
    ages, sexes, modes, totals = [], [], [], []
    for age in AGES:
        for sex in SEXES:
            n = n_per_cell.get((age, sex), 25)
            m = np.full(n, 120) if (age, sex) in constant else rng.integers(50, 300, n)
            ages += [age] * n
            sexes += [sex] * n
            modes.append(np.repeat(m[:, None], max_length, axis=1))
            totals.append(alpha_by_age[age] + 2.0 * m)
    return (
        np.vstack(modes),
        np.concatenate(totals),
        np.array(ages),
        np.array(sexes),
    )


def _cell(fits, length, sex, age):
    return next(f for f in fits if (f.length, f.sex, f.age) == (length, sex, age))


def test_fit_recovers_the_line():
    """Fitting exact data recovers its intercept and slope, unflagged."""
    modes, totals, ages, sexes = _cells({})

    fits = calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)

    assert len(fits) == 2 * len(SEXES) * len(AGES)
    for fit in fits:
        assert fit.alpha == pytest.approx(3.0)
        assert fit.beta == pytest.approx(2.0)
        assert fit.n == 25
        assert fit.flags == ()


@pytest.mark.parametrize(
    ("n", "constant", "flags", "alpha"),
    [
        (25, False, (), 30.0),
        (10, False, ("small_cell",), 30.0),
        (2, False, ("fallback", "small_cell"), 3.0),
        (0, False, ("fallback", "small_cell"), 3.0),
        (25, True, ("fallback",), 3.0),
    ],
    ids=["normal", "small", "too-few", "empty", "constant-mode"],
)
def test_cell_flags_and_fallback(n, constant, flags, alpha):
    """Small cells are flagged; unfittable ones borrow the nearest fitted age."""
    # Age 23 girls get their own line (alpha 30); a fallback borrows the nearest fitted
    # age of the same sex, the younger one on a tie (22, alpha 3).
    modes, totals, ages, sexes = _cells(
        {(23, "Female"): n},
        alpha_by_age={22: 3.0, 23: 30.0, 24: 50.0},
        constant={(23, "Female")} if constant else (),
    )

    fits = calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)

    cell = _cell(fits, 5, "Female", 23)
    assert cell.flags == flags
    assert cell.alpha == pytest.approx(alpha)
    assert cell.beta == pytest.approx(2.0)
    assert cell.n == n


def test_fallback_uses_the_other_sex_when_one_sex_has_no_fitted_age():
    """With no fitted age for a sex, the other sex's nearest age is used."""
    modes, totals, ages, sexes = _cells({(age, "Male"): 0 for age in AGES})

    fits = calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)

    cell = _cell(fits, 6, "Male", 24)
    assert cell.flags == ("fallback", "small_cell")
    assert cell.alpha == pytest.approx(3.0)


def test_fit_fails_when_no_cell_can_be_fitted():
    """Calibration fails clearly when no cell has enough children."""
    modes, totals, ages, sexes = _cells({(a, s): 1 for a in AGES for s in SEXES})

    with pytest.raises(ValueError, match="No age"):
        calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)


@pytest.mark.parametrize(
    ("r", "rmse", "age_only_rmse", "warning"),
    [
        (0.95, 10.0, 20.0, False),
        (0.85, 10.0, 20.0, True),
        (0.95, 16.0, 20.0, True),
        (None, 10.0, 20.0, False),
        (None, 18.0, 20.0, True),
    ],
    ids=["good", "low-r", "rmse-ratio-0.8", "no-r", "no-r-high-rmse"],
)
def test_quality_warning(r, rmse, age_only_rmse, warning):
    """Warnings start at r < .9 or RMSE >= 0.8 x the age-only RMSE."""
    assert calibration.quality_warning(r, rmse, age_only_rmse) is warning


def test_assess_quality_rows():
    """Quality rows cover each cell, each age and all children, skipping empty cells."""
    modes, totals, ages, sexes = _cells({(24, "Male"): 2, (22, "Male"): 0})
    fits = calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)
    train_means = {(a, s): 500.0 for a in AGES for s in SEXES}

    rows = calibration.assess_quality(
        fits, modes, totals, ages, sexes, train_means, max_total=731
    )

    # No row for the cell without children (22, Male).
    assert len(rows) == 2 * (len(AGES) * len(SEXES) - 1 + len(AGES) + 1)
    pooled = next(r for r in rows if (r.length, r.age, r.sex) == (5, None, None))
    assert pooled.n == len(totals)
    assert pooled.r == pytest.approx(1.0)
    assert pooled.rmse == pytest.approx(0.0, abs=1e-6)
    assert pooled.age_only_rmse > 0
    small = next(r for r in rows if (r.length, r.age, r.sex) == (5, 24, "Male"))
    assert small.n == 2
    assert small.r is None
    assert all(not r.warning for r in rows)
    assert {r.sex for r in rows if r.warning} <= {None}


def test_assess_quality_flags_a_poor_age():
    """Only the per-age rows of a poorly estimated age carry a warning."""
    modes, totals, ages, sexes = _cells({})
    fits = calibration.fit_calibration(modes, totals, ages, sexes, AGES, 6)
    noisy = totals + np.where(
        ages == 23, np.random.default_rng(1).normal(0, 400, len(totals)), 0
    )
    train_means = {
        (a, s): float(np.mean(totals[ages == a])) for a in AGES for s in SEXES
    }

    rows = calibration.assess_quality(
        fits, modes, noisy, ages, sexes, train_means, max_total=731
    )

    warned = {(r.length, r.age) for r in rows if r.warning}
    assert warned == {(5, 23), (6, 23)}
    assert all(r.sex is None and r.age is not None for r in rows if r.warning)


@pytest.fixture(scope="module")
def package(fixture_package_bytes):
    """The parsed fixture package."""
    return read_package(fixture_package_bytes)


def test_simulate_modes_shape_and_prefix(package):
    """Simulated modes have one column per item and shorter runs are prefixes."""
    rows = np.arange(4)

    modes = calibration.simulate_modes(package, "train", rows, 6)
    shorter = calibration.simulate_modes(package, "train", rows, 5)

    assert modes.shape == (4, 6)
    np.testing.assert_array_equal(modes[:, :5], shorter)


def test_run_calibration_on_the_fixture(package):
    """The fixture calibrates on all children and checks on the 48 held-out ones."""
    fits, quality = calibration.run_calibration(package, max_length=6)

    assert len(fits) == 2 * len(SEXES) * len(AGES)
    assert {f.length for f in fits} == {5, 6}
    assert all(np.isfinite([f.alpha, f.beta]).all() for f in fits)
    assert all(f.n == 40 for f in fits)  # the final fit uses all children
    assert {q.length for q in quality} == {5, 6}
    assert sum(q.n for q in quality if q.age is None) == 2 * 48  # held-out children


def test_run_calibration_reports_progress(package):
    """Progress counts simulated children up to train + test + all of them."""
    calls = []

    calibration.run_calibration(
        package, max_length=5, progress=lambda done, total: calls.append((done, total))
    )

    total = 2 * len(package.cohort.total)
    assert [done for done, _ in calls] == list(range(1, total + 1))
    assert {t for _, t in calls} == {total}
