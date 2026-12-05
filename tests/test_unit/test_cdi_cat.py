"""Unit tests for the pure CDI adaptive test and scoring module."""

import json
import pathlib

import numpy as np
import pytest
from catsim.irt import inf_hpc, max_info_hpc
from scipy.stats import norm

from experiments.cdi import cat
from experiments.cdi.package import read_package

_REFERENCE_RUNS = json.loads(
    (
        pathlib.Path(__file__).parents[1]
        / "data"
        / "norwegian-ws-production-package"
        / "reference_runs.json"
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


@pytest.mark.parametrize("child", [0, 3, 5])
def test_ability_is_the_theta_after_the_last_answer(package, bank, child):
    """The ability is the theta the live test reaches after every answer."""
    answers = package.cohort.answers[child]
    items, responses = cat.simulate_test(bank, answers, 10)
    theta = cat.START_THETA
    for k in range(1, len(items) + 1):
        _, theta = cat.next_item(bank, items[:k], responses[:k], theta)

    assert cat.ability(bank, items, responses) == pytest.approx(theta)


@pytest.mark.parametrize("response", [0, 1], ids=["all-no", "all-yes"])
def test_ability_is_finite_for_uniform_answers(package, bank, response):
    """All-no and all-yes answers still give a finite ability."""
    items, responses = cat.simulate_test(bank, np.full(package.n_words, response), 10)

    assert np.isfinite(cat.ability(bank, items, responses))


def test_ability_without_items_is_none(bank):
    """With nothing answered there is no ability estimate."""
    assert cat.ability(bank, [], []) is None


@pytest.mark.parametrize(
    ("theta", "expected"),
    [
        pytest.param(0.0, 1 / (1 + np.exp(1)) + 1 / (1 + np.exp(-2)), id="zero"),
        pytest.param(1.0, 0.5 + 1 / (1 + np.exp(-4)), id="one"),
    ],
)
def test_expected_total_sums_the_probability_of_each_word(theta, expected):
    """The expected total adds every word's 2PL probability of a yes."""
    a = np.array([1.0, 2.0])
    b = np.array([1.0, -1.0])

    assert cat.expected_total(a, b, theta) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("theta", "bound"), [(-50.0, 0), (50.0, "n")], ids=["low", "high"]
)
def test_expected_total_approaches_zero_and_n(package, theta, bound):
    """Very low and very high thetas expect none and all of the words."""
    a, b = package.irt("all")
    expected = 0 if bound == 0 else package.n_words

    assert cat.expected_total(a, b, theta) == pytest.approx(expected, abs=1e-6)


def test_expected_total_without_theta_is_none(package):
    """Without a theta there is no expected total."""
    assert cat.expected_total(*package.irt("all"), None) is None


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


def test_reference_runs_match_the_method_revision():
    """Reference runs were recorded with the current method revision."""
    assert _REFERENCE_RUNS["method_revision"] == cat.METHOD_REVISION


@pytest.mark.parametrize(
    "case", _REFERENCE_RUNS["cases"], ids=lambda case: str(case["data_id"])
)
def test_reference_runs(package, bank, case):
    """Reference runs get the recorded items and modes."""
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
