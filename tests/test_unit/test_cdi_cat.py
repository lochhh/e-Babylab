"""Unit tests for the pure CDI adaptive test and scoring module."""

import json
import pathlib

import numpy as np
import pytest
from catsim.irt import inf_hpc, max_info_hpc
from scipy.stats import norm

from experiments.cdi import cat
from experiments.cdi.package import read_package

_GOLDEN = json.loads(
    (
        pathlib.Path(__file__).parents[1]
        / "data"
        / "norwegian-ws-production-package"
        / "golden_cases.json"
    ).read_text()
)


@pytest.fixture(scope="module")
def package(fixture_package_bytes):
    """The parsed fixture package."""
    return read_package(fixture_package_bytes)


@pytest.fixture(scope="module")
def bank(package):
    """Item bank from the fixture's 'all' IRT fit."""
    return cat.make_item_bank(*package.irt("all"))


def _peak_information_order(bank):
    items = bank.items
    return list((-inf_hpc(max_info_hpc(items), items)).argsort())


def test_make_item_bank_holds_2pl_parameters(package):
    """The item bank holds a and b, with no guessing and an upper asymptote of 1."""
    a, b = package.irt("all")

    items = cat.make_item_bank(a, b).items

    np.testing.assert_array_equal(items[:, 0], a)
    np.testing.assert_array_equal(items[:, 1], b)
    np.testing.assert_array_equal(items[:, 2], 0)
    np.testing.assert_array_equal(items[:, 3], 1)


def test_first_item_is_max_peak_information(bank):
    """The first item is the one with the highest peak information."""
    assert cat.first_item(bank) == _peak_information_order(bank)[0]


def test_next_item_picks_a_new_item_and_updates_theta(bank):
    """Each answer moves the ability estimate and picks an unasked item."""
    first = cat.first_item(bank)

    item, theta = cat.next_item(bank, [first], [1], cat.START_THETA)

    assert item != first
    assert np.isfinite(theta)
    assert theta != cat.START_THETA


def test_next_item_falls_back_to_peak_information_when_theta_is_infinite(
    bank, monkeypatch
):
    """An infinite estimate falls back to the most informative unasked item."""
    monkeypatch.setattr(
        cat.NumericalSearchEstimator, "estimate", lambda self, **kwargs: -np.inf
    )
    order = _peak_information_order(bank)

    item, theta = cat.next_item(bank, [order[0]], [0], cat.START_THETA)

    assert item == order[1]
    assert np.isinf(theta)


def test_simulate_test_answers_from_the_child(package, bank):
    """A simulated test asks distinct items and answers them from the child."""
    answers = package.cohort.answers[0]

    items, responses = cat.simulate_test(bank, answers, 10)

    assert len(items) == len(set(items)) == 10
    assert responses == [int(answers[i]) for i in items]


@pytest.mark.parametrize("asked", [1, 2, 6])
def test_reselect_picks_what_the_test_would_have(package, bank, asked):
    """Re-choosing after the answers so far matches a test given those answers."""
    answers = package.cohort.answers[5]
    items, responses = cat.simulate_test(bank, answers, asked + 1)

    item, _ = cat.reselect(bank, items[:asked], responses[:asked])

    assert item == items[asked]


@pytest.mark.parametrize("k", [5, 7])
def test_shorter_test_is_a_prefix_of_a_longer_one(package, bank, k):
    """A k-item test asks the first k items of a longer test."""
    answers = package.cohort.answers[3]

    long_items, long_responses = cat.simulate_test(bank, answers, 10)
    items, responses = cat.simulate_test(bank, answers, k)

    assert items == long_items[:k]
    assert responses == long_responses[:k]


def test_modes_match_a_direct_logpdf_sum(package):
    """Modes equal the argmax of a running sum of norm log densities."""
    norms = package.norms("all", "Female", 23)
    rng = np.random.default_rng(1)
    items = rng.choice(package.n_words, 10, replace=False)
    responses = rng.integers(0, 2, 10)
    x = np.arange(package.max_total + 1)
    running = np.zeros(package.max_total + 1)
    expected = []
    for i, r in zip(items, responses, strict=True):
        mean, sd = (norms.yes_mean, norms.yes_sd) if r else (norms.no_mean, norms.no_sd)
        running += norm.logpdf(x, mean[i], sd[i])
        expected.append(int(np.argmax(running)))

    modes = cat.modes_after_each_item(norms, items, responses, package.max_total)

    np.testing.assert_array_equal(modes, expected)
    assert cat.mode(norms, items, responses, package.max_total) == expected[-1]


def test_mode_without_items_is_zero(package):
    """With no answers the mode is 0."""
    assert cat.mode(package.norms("all", "Male", 22), [], [], package.max_total) == 0


@pytest.mark.parametrize(
    ("mode", "alpha", "beta", "n_words", "expected"),
    [
        (100, 10.0, 1.5, 731, 160.0),
        (5, -50.0, 1.0, 731, 0.0),
        (700, 100.0, 1.2, 731, 731.0),
        (0, 0.0, 1.0, 731, 0.0),
    ],
    ids=["inside", "below-zero", "above-n", "zero"],
)
def test_calibrated_estimate_clamps(mode, alpha, beta, n_words, expected):
    """Calibrated estimates are clamped to 0..max_total."""
    assert cat.calibrated_estimate(mode, alpha, beta, n_words) == pytest.approx(
        expected
    )


def test_golden_cases_match_the_method_revision():
    """Golden cases were baselined with the current method revision."""
    assert _GOLDEN["method_revision"] == cat.METHOD_REVISION


@pytest.mark.parametrize(
    "case", _GOLDEN["cases"], ids=lambda case: str(case["data_id"])
)
def test_golden_cases(package, bank, case):
    """Golden children get the recorded items and modes."""
    i = list(package.cohort.data_id).index(case["data_id"])
    age, sex = int(package.cohort.age[i]), str(package.cohort.sex[i])

    items, responses = cat.simulate_test(bank, package.cohort.answers[i], 50)
    modes = cat.modes_after_each_item(
        package.norms("all", sex, age), items, responses, package.max_total
    )

    assert items == case["items"]
    assert {length: int(modes[int(length) - 1]) for length in case["modes"]} == case[
        "modes"
    ]
