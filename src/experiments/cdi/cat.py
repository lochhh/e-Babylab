"""Adaptive CDI test and scoring, shared by the live test and the calibration job.

Pure Python: no Django imports, so the calibration job and tests can run it directly.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from catsim import ItemBank
from catsim.estimation import NumericalSearchEstimator
from catsim.irt import inf_hpc, max_info_hpc
from catsim.selection import MaxInfoSelector
from scipy.stats import norm

# Increment whenever a change alters which items are asked or the estimate they give.
# Stored calibrations from another revision are recalibrated automatically.
METHOD_REVISION = 1
START_THETA = -5.0  # start low: assume a child knows few words


@dataclass(frozen=True, eq=False)
class Norms:
    """Per-word normal norms of full-CDI scores for one sex and age, in word order.

    ``yes_*`` describe children who produce or understand the word, ``no_*`` those
    who don't.
    """

    yes_mean: np.ndarray
    yes_sd: np.ndarray
    no_mean: np.ndarray
    no_sd: np.ndarray


def make_item_bank(a: np.ndarray, b: np.ndarray) -> ItemBank:
    """Build a catsim item bank for a 2PL model.

    Args:
        a: Discrimination per word.
        b: Difficulty per word.

    Returns:
        An item bank with no guessing (c = 0) and an upper asymptote of 1.

    """
    zeros = np.zeros_like(a, dtype=float)
    return ItemBank(np.column_stack([a, b, zeros, zeros + 1]))


def _peak_information_order(bank: ItemBank) -> np.ndarray:
    items = bank.items
    return (-inf_hpc(max_info_hpc(items), items)).argsort()


def first_item(bank: ItemBank) -> int:
    """Return the item with the highest peak information.

    Args:
        bank: The item bank.

    Returns:
        Index of the first item to ask.

    """
    return int(_peak_information_order(bank)[0])


def next_item(
    bank: ItemBank,
    administered: Sequence[int],
    responses: Sequence[int],
    theta: float,
) -> tuple[int, float]:
    """Update the ability estimate and choose the next item.

    Args:
        bank: The item bank.
        administered: Items asked so far, in order.
        responses: The 0/1 answer to each of them.
        theta: The current ability estimate.

    Returns:
        The next item and the updated ability estimate. While the estimate is
        infinite, the next item is the most informative one not yet asked.

    """
    theta = NumericalSearchEstimator(method="bounded").estimate(
        item_bank=bank,
        administered_items=list(administered),
        response_vector=[bool(r) for r in responses],
        est_theta=theta,
    )
    if np.isinf(theta):
        asked = set(administered)
        item = next(int(i) for i in _peak_information_order(bank) if i not in asked)
    else:
        item = int(
            MaxInfoSelector().select(
                item_bank=bank, administered_items=list(administered), est_theta=theta
            )
        )
    return item, float(theta)


def _replay(
    bank: ItemBank, administered: Sequence[int], responses: Sequence[int]
) -> tuple[int, float]:
    theta = START_THETA
    item = first_item(bank)
    for k in range(1, len(administered) + 1):
        item, theta = next_item(bank, administered[:k], responses[:k], theta)
    return item, theta


def reselect(
    bank: ItemBank, administered: Sequence[int], responses: Sequence[int]
) -> tuple[int, float]:
    """Choose the next item again after an answer was changed.

    The ability estimate is recomputed from ``START_THETA`` along the items asked,
    so the choice is the one a test given these answers would have made.

    Args:
        bank: The item bank.
        administered: Items asked so far, in order.
        responses: The (corrected) 0/1 answer to each of them.

    Returns:
        The next item and the updated ability estimate.

    """
    return _replay(bank, administered, responses)


def ability(
    bank: ItemBank, administered: Sequence[int], responses: Sequence[int]
) -> float | None:
    """Return the IRT ability (theta) after every answer.

    The estimate is replayed from ``START_THETA`` along the items in the order they
    were asked, as the live test computes it. While all answers are the same,
    catsim's heuristic moves theta toward the item difficulties, so it stays finite.

    Args:
        bank: The item bank.
        administered: Items asked, in order.
        responses: The 0/1 answer to each of them.

    Returns:
        Theta on the instrument's IRT scale, or ``None`` with no answers.

    """
    if len(administered) == 0:
        return None
    return _replay(bank, administered, responses)[1]


def expected_total(a: np.ndarray, b: np.ndarray, theta: float | None) -> float | None:
    r"""Return the full-CDI score a child of ability ``theta`` is expected to get.

    The sum over every word on the form of its 2PL probability of a yes:
    :math:`\sum_i 1 / (1 + e^{-a_i (\theta - b_i)})`.

    Args:
        a: Discrimination per word.
        b: Difficulty per word.
        theta: The ability estimate, or ``None``.

    Returns:
        The expected number of words, or ``None`` without a theta.

    """
    if theta is None:
        return None
    return float(np.sum(1 / (1 + np.exp(-a * (theta - b)))))


def simulate_test(
    bank: ItemBank, answers: np.ndarray, n_items: int
) -> tuple[list[int], list[int]]:
    """Run the adaptive test on a child whose answer to every word is known.

    Args:
        bank: The item bank.
        answers: The child's 0/1 answer to every word, in word order.
        n_items: Number of items to ask.

    Returns:
        The items asked, in order, and the child's answers to them.

    """
    items = [first_item(bank)]
    responses = [int(answers[items[0]])]
    theta = START_THETA
    while len(items) < n_items:
        item, theta = next_item(bank, items, responses, theta)
        items.append(item)
        responses.append(int(answers[item]))
    return items, responses


def modes_after_each_item(
    norms: Norms,
    items: Sequence[int],
    responses: Sequence[int],
    max_total: int,
) -> np.ndarray:
    """Return the most likely full-CDI score after each answer.

    Each answer adds the log density of that word's yes or no norm at every possible
    score 0..``max_total``; the mode is the score with the highest running sum.

    Args:
        norms: Norms for the participant's sex and age.
        items: Items asked, in order.
        responses: The 0/1 answer to each.
        max_total: Highest possible full-CDI score.

    Returns:
        The mode after 1, 2, ... ``len(items)`` answers.

    """
    if len(items) == 0:
        return np.zeros(0, dtype=int)
    asked = np.asarray(items)
    yes = np.asarray(responses).astype(bool)
    mean = np.where(yes, norms.yes_mean[asked], norms.no_mean[asked])
    sd = np.where(yes, norms.yes_sd[asked], norms.no_sd[asked])
    scores = np.arange(max_total + 1)
    log_density = norm.logpdf(scores[None, :], mean[:, None], sd[:, None])
    return np.argmax(np.cumsum(log_density, axis=0), axis=1)


def mode(
    norms: Norms, items: Sequence[int], responses: Sequence[int], max_total: int
) -> int:
    """Return the most likely full-CDI score after all answers (0 with none).

    Args:
        norms: Norms for the participant's sex and age.
        items: Items asked.
        responses: The 0/1 answer to each.
        max_total: Highest possible full-CDI score.

    Returns:
        The mode.

    """
    modes = modes_after_each_item(norms, items, responses, max_total)
    return int(modes[-1]) if len(modes) else 0


def calibrated_estimate(mode: int, alpha: float, beta: float, max_total: int) -> float:
    """Apply a calibration line to a mode and clamp to 0..``max_total``.

    Args:
        mode: The raw mode.
        alpha: Calibration intercept.
        beta: Calibration slope.
        max_total: Highest possible full-CDI score.

    Returns:
        The estimate of the child's full-CDI score.

    """
    return float(min(max(alpha + beta * mode, 0.0), max_total))
