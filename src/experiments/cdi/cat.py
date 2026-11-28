"""Adaptive CDI test and scoring, shared by the live test and the calibration job.

Pure Python: no Django imports, so the calibration job and tests can run it directly.
"""

from dataclasses import dataclass

import numpy as np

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
