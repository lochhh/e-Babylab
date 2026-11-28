"""Read and validate CDI instrument packages (``.cdi.zip``).

Packages are built by ``build_cdi_instrument.R``.
"""

import datetime
import functools
import hashlib
import io
import json
import zipfile
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

from .cat import Norms

MEMBERS = ("instrument.json", "words.csv", "children.csv", "norms.csv", "irt.csv")
META_KEYS = (
    "language",
    "form",
    "measure",
    "n_words",
    "max_total",
    "ages",
    "wordbank_retrieved",
    "n_children",
    "script_version",
    "data_hash",
    "split_seed",
)
Fit = Literal["all", "train"]
Sex = Literal["Female", "Male"]
FITS: tuple[Fit, ...] = ("all", "train")
SEXES: tuple[Sex, ...] = ("Female", "Male")
MIN_WORDS = 5


class PackageError(ValueError):
    """A package that can't be used, with every problem found."""

    def __init__(self, problems: list[str]):
        """Store the problems and join them into the message.

        Args:
            problems: One human-readable sentence per problem.

        """
        self.problems = list(problems)
        super().__init__(" ".join(self.problems))


@dataclass(frozen=True, eq=False)
class Cohort:
    """The packaged Wordbank children: each field is an array over the children.

    Attributes:
        data_id: Wordbank administration id.
        age: Age in months.
        sex: ``"Female"`` or ``"Male"``.
        total: Full-CDI score (0..``max_total``).
        split: ``"train"`` or ``"test"``, fixed by the builder's seed.
        answers: 0/1 answers, shape ``(n_children, n_words)``, columns in word order.
    """

    data_id: np.ndarray
    age: np.ndarray
    sex: np.ndarray
    total: np.ndarray
    split: np.ndarray
    answers: np.ndarray


@dataclass(frozen=True, eq=False)
class Package:
    """A validated instrument package.

    Attributes:
        meta: The contents of ``instrument.json``.
        word_ids: Wordbank item ids; their order is the word order used everywhere.
        words: The word shown to parents for each item, in word order.
        ages: Ages in months that have norms, sorted; there may be gaps.
        cohort: The packaged Wordbank children.
        norm_arrays: ``(fit, sex, response)`` to ``(mean, sd)`` arrays of shape
            ``(len(ages), n_words)``; use :meth:`norms` rather than reading these.
        irt_arrays: ``fit`` to the 2PL ``(a, b)`` arrays, in word order; use
            :meth:`irt`.
    """

    meta: dict[str, Any]
    word_ids: tuple[int, ...]
    words: tuple[str, ...]
    ages: tuple[int, ...]
    cohort: Cohort
    norm_arrays: dict[tuple[Fit, Sex, int], tuple[np.ndarray, np.ndarray]]
    irt_arrays: dict[Fit, tuple[np.ndarray, np.ndarray]]

    @property
    def n_words(self) -> int:
        """Number of words the adaptive test can ask.

        Can be lower than ``max_total``: the builder leaves out words that every child
        (or no child) knows, since the IRT model can't fit them.
        """
        return len(self.word_ids)

    @property
    def max_total(self) -> int:
        """Highest possible full-CDI score: every word item on the form.

        Wordbank totals count all of them, including any left out of ``n_words``, so
        scores and estimates range over 0..max_total.
        """
        return int(self.meta["max_total"])

    @property
    def identity(self) -> tuple[str, str, str, str, str]:
        """(language, form, measure, data_hash, script_version) of this build."""
        m = self.meta
        return (
            m["language"],
            m["form"],
            m["measure"],
            m["data_hash"],
            str(m["script_version"]),
        )

    def norms(self, fit: Fit, sex: Sex, age: int) -> Norms:
        """Return the norms for one fit, sex and age.

        Args:
            fit: ``"all"`` or ``"train"``.
            sex: ``"Female"`` or ``"Male"``.
            age: Age in months, within ``ages``.

        Returns:
            The per-word norms, in word order.

        """
        i = self.ages.index(age)
        yes_mean, yes_sd = self.norm_arrays[(fit, sex, 1)]
        no_mean, no_sd = self.norm_arrays[(fit, sex, 0)]
        return Norms(yes_mean[i], yes_sd[i], no_mean[i], no_sd[i])

    def irt(self, fit: Fit) -> tuple[np.ndarray, np.ndarray]:
        """Return the 2PL discrimination and difficulty parameters, in word order.

        Args:
            fit: ``"all"`` or ``"train"``.

        Returns:
            Arrays ``(a, b)``.

        """
        return self.irt_arrays[fit]


def encode_answers(bits: np.ndarray) -> str:
    """Pack 0/1 answers into a hex string, first word in the highest bit.

    Args:
        bits: One 0/1 value per word, in word order.

    Returns:
        ``ceil(len(bits) / 4)`` lowercase hex digits.

    """
    n = len(bits)
    padded = np.zeros(-(-n // 8) * 8, dtype=np.uint8)
    padded[:n] = bits
    return np.packbits(padded).tobytes().hex()[: -(-n // 4)]


def decode_answers(hex_str: str, n_words: int) -> np.ndarray:
    """Unpack a hex answer string into 0/1 answers.

    Args:
        hex_str: Hex digits as written by the builder.
        n_words: Number of words to return.

    Returns:
        A ``uint8`` array of length ``n_words``.

    """
    raw = bytes.fromhex(hex_str + "0" * (len(hex_str) % 2))
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[:n_words]


def _read_csv(zf: zipfile.ZipFile, name: str, **kwargs: Any) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(zf.read(name)), keep_default_na=False, **kwargs)


_META_INTS = ("n_words", "max_total", "n_children", "split_seed")
_META_TEXTS = (
    "language",
    "form",
    "measure",
    "wordbank_retrieved",
    "script_version",
    "data_hash",
)


def _check_meta_types(meta: dict[str, Any]) -> None:
    bad = [
        f"{key} must be a whole number"
        for key in _META_INTS
        if not isinstance(meta[key], int) or isinstance(meta[key], bool)
    ]
    bad += [
        f"{key} must be text" for key in _META_TEXTS if not isinstance(meta[key], str)
    ]
    ages = meta["ages"]
    if not isinstance(ages, list) or not all(
        isinstance(a, int) and not isinstance(a, bool) for a in ages
    ):
        bad.append("ages must be a list of whole months")
    if not bad:
        try:
            datetime.date.fromisoformat(meta["wordbank_retrieved"])
        except ValueError:
            bad.append("wordbank_retrieved must be a date (YYYY-MM-DD)")
    if bad:
        raise PackageError([f"instrument.json: {problem}." for problem in bad])


def _check_meta(meta: dict[str, Any], problems: list[str]) -> None:
    missing = [k for k in META_KEYS if k not in meta]
    if missing:
        raise PackageError([f"instrument.json is missing {', '.join(missing)}."])
    _check_meta_types(meta)
    if meta["form"] not in ("WS", "WG"):
        problems.append(f"Form must be WS or WG, not {meta['form']!r}.")
    if meta["measure"] not in ("production", "comprehension"):
        problems.append(
            f"Measure must be production or comprehension, not {meta['measure']!r}."
        )
    if meta["form"] == "WS" and meta["measure"] == "comprehension":
        problems.append("WS forms only measure production, not comprehension.")
    if meta["n_words"] < MIN_WORDS:
        problems.append(f"An instrument needs at least {MIN_WORDS} words.")
    if meta["max_total"] < meta["n_words"]:
        problems.append("max_total can't be lower than n_words.")
    ages = meta["ages"]
    if not ages or ages != sorted(set(ages)):
        problems.append("Ages must be whole months, sorted and without repeats.")


def _norm_arrays(
    norms: pd.DataFrame,
    word_ids: list[int],
    ages: list[int],
    problems: list[str],
) -> dict[tuple[Fit, Sex, int], tuple[np.ndarray, np.ndarray]]:
    keys = ["fit", "sex", "response", "age", "word_id"]
    norms = norms.drop_duplicates(keys).set_index(keys)
    full = pd.MultiIndex.from_product([FITS, SEXES, [0, 1], ages, word_ids], names=keys)
    norms = norms.reindex(full)
    n_missing = int(norms["mean"].isna().sum())
    if n_missing:
        problems.append(
            f"norms.csv is missing {n_missing} of {len(full)} cells"
            " (fit x sex x response x age x word)."
        )
    sd = pd.to_numeric(norms["sd"], errors="coerce").to_numpy(float)
    mean = pd.to_numeric(norms["mean"], errors="coerce").to_numpy(float)
    present = ~norms["mean"].isna().to_numpy()
    if not (np.isfinite(sd[present]) & (sd[present] > 0)).all():
        problems.append("Every norm sd must be a positive number.")
    if not np.isfinite(mean[present]).all():
        problems.append("Every norm mean must be a number.")
    shape = (len(ages), len(word_ids))
    per_group = len(ages) * len(word_ids)
    arrays = {}
    for i, (fit, sex, response) in enumerate(
        (f, s, r) for f in FITS for s in SEXES for r in (0, 1)
    ):
        part = slice(i * per_group, (i + 1) * per_group)
        arrays[(fit, sex, response)] = (
            mean[part].reshape(shape),
            sd[part].reshape(shape),
        )
    return arrays


def _irt_arrays(
    irt: pd.DataFrame, word_ids: list[int], problems: list[str]
) -> dict[Fit, tuple[np.ndarray, np.ndarray]]:
    arrays = {}
    for fit in FITS:
        part = irt[irt["fit"] == fit].drop_duplicates("word_id").set_index("word_id")
        missing = set(word_ids) - set(part.index)
        if missing:
            problems.append(
                f"IRT parameters are missing for {len(missing)} word(s)"
                f" in the {fit} fit."
            )
        part = part.reindex(word_ids)
        a = pd.to_numeric(part["a"], errors="coerce").to_numpy(float)
        b = pd.to_numeric(part["b"], errors="coerce").to_numpy(float)
        if not missing and not (np.isfinite(a).all() and np.isfinite(b).all()):
            problems.append(f"IRT parameters in the {fit} fit must be numbers.")
        arrays[fit] = (a, b)
    return arrays


def _cohort(
    cohort_df: pd.DataFrame,
    n_words: int,
    max_total: int,
    ages: list[int],
    problems: list[str],
) -> Cohort:
    digits = -(-n_words // 4)
    answers_str = cohort_df["answers"].astype(str)
    bad = int((answers_str.str.len() != digits).sum())
    if bad:
        problems.append(
            f"The answers of {bad} child(ren) don't have {n_words} bits"
            f" ({digits} hex digits)."
        )
        answers = np.zeros((len(cohort_df), n_words), dtype=np.uint8)
    else:
        answers = np.array([decode_answers(h, n_words) for h in answers_str])
    splits = set(cohort_df["split"])
    if not splits <= {"train", "test"} or len(splits) != 2:
        problems.append(
            "Children need both a train and a test split, and nothing else."
        )
    if not set(cohort_df["sex"]) <= set(SEXES):
        problems.append("children.csv: the sex column must be Female or Male.")
    if not set(cohort_df["age"]) <= set(ages):
        problems.append("Every child's age must be one of the instrument's ages.")
    if (cohort_df["total"] > max_total).any():
        problems.append("A child's total is higher than max_total.")
    return Cohort(
        data_id=cohort_df["data_id"].to_numpy(int),
        age=cohort_df["age"].to_numpy(int),
        sex=cohort_df["sex"].to_numpy(str),
        total=cohort_df["total"].to_numpy(int),
        split=cohort_df["split"].to_numpy(str),
        answers=answers,
    )


def read_package(data: bytes) -> Package:
    """Parse and validate a ``.cdi.zip`` package.

    Args:
        data: The zip file's bytes.

    Returns:
        The parsed package.

    Raises:
        PackageError: Listing every problem found.

    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PackageError(["The file is not a valid .cdi.zip package."]) from exc
    with zf:
        missing = [m for m in MEMBERS if m not in zf.namelist()]
        if missing:
            raise PackageError([f"The package is missing {', '.join(missing)}."])
        problems: list[str] = []
        try:
            meta = json.loads(zf.read("instrument.json"))
        except json.JSONDecodeError as exc:
            raise PackageError(["instrument.json isn't valid JSON."]) from exc
        _check_meta(meta, problems)
        try:
            words = _read_csv(zf, "words.csv", dtype={"word": str})
            children_bytes = zf.read("children.csv")
            children = _read_csv(zf, "children.csv", dtype={"answers": str})
            norms = _read_csv(zf, "norms.csv")
            irt = _read_csv(zf, "irt.csv")
        except (ValueError, pd.errors.ParserError) as exc:
            raise PackageError([f"A CSV in the package can't be read: {exc}"]) from exc
    try:
        return _parse(meta, words, children_bytes, children, norms, irt, problems)
    except PackageError:
        raise
    except KeyError as exc:
        raise PackageError(
            [f"A CSV in the package is missing the column {exc}."]
        ) from exc
    except (ValueError, TypeError) as exc:
        raise PackageError([f"The package can't be read: {exc}"]) from exc


def _parse(
    meta: dict[str, Any],
    words: pd.DataFrame,
    children_bytes: bytes,
    children: pd.DataFrame,
    norms: pd.DataFrame,
    irt: pd.DataFrame,
    problems: list[str],
) -> Package:
    raw_ids = pd.to_numeric(words["word_id"], errors="coerce")
    if raw_ids.isna().any() or (raw_ids % 1 != 0).any():
        raise PackageError(["words.csv: every word_id must be a whole number."])
    word_ids = raw_ids.astype(int).tolist()
    if len(word_ids) != meta["n_words"]:
        problems.append(
            f"words.csv has {len(word_ids)} words but instrument.json"
            f" says {meta['n_words']}."
        )
    if len(set(word_ids)) != len(word_ids):
        problems.append("words.csv has a duplicate word id.")
    if hashlib.sha256(children_bytes).hexdigest() != meta["data_hash"]:
        problems.append("The data_hash in instrument.json doesn't match children.csv.")
    if len(children) != meta["n_children"]:
        problems.append(
            f"children.csv has {len(children)} children but instrument.json"
            f" says {meta['n_children']}."
        )
    ages = list(meta["ages"])
    norm_arrays = _norm_arrays(norms, word_ids, ages, problems)
    irt_arrays = _irt_arrays(irt, word_ids, problems)
    cohort = _cohort(children, len(word_ids), meta["max_total"], ages, problems)
    if problems:
        raise PackageError(problems)
    return Package(
        meta=meta,
        word_ids=tuple(word_ids),
        words=tuple(words["word"]),
        ages=tuple(ages),
        cohort=cohort,
        norm_arrays=norm_arrays,
        irt_arrays=irt_arrays,
    )


# --- Registering and loading instruments (Django) ------------------------------------

DEFAULT_MAX_LENGTH = 50


class DuplicatePackageError(PackageError):
    """The package's build is already registered."""

    def __init__(self, existing):
        """Keep the existing instrument so callers can point to it.

        Args:
            existing: The registered :class:`~experiments.models.Instrument`.

        """
        self.existing = existing
        super().__init__([f"This package is already registered as {existing}."])


@functools.lru_cache(maxsize=16)
def _load(pk: int, name: str) -> Package:
    from ..models import Instrument

    with Instrument.objects.get(pk=pk).package.open("rb") as f:
        return read_package(f.read())


def load(instrument) -> Package:
    """Return an instrument's parsed package, parsing each package once per process.

    Instruments are never edited in place, so the cache never goes stale.

    Args:
        instrument: An :class:`~experiments.models.Instrument` with a package.

    Returns:
        The parsed package.

    """
    return _load(instrument.pk, instrument.package.name)


def find_registered(package: Package):
    """Return the registered instrument for this package's build, if any.

    Args:
        package: A parsed package.

    Returns:
        The :class:`~experiments.models.Instrument`, or ``None``.

    """
    from ..models import Instrument

    language, form, measure, data_hash, script_version = package.identity
    return Instrument.objects.filter(
        language=language,
        form=form,
        measure=measure,
        data_hash=data_hash,
        script_version=script_version,
    ).first()


def register(
    data: bytes, filename: str, max_length: int | None = None, instrument=None
):
    """Validate a package, register it as a new instrument and queue its calibration.

    Args:
        data: The ``.cdi.zip`` bytes.
        filename: Name to store the package under.
        max_length: Longest test length to calibrate (default 50), capped at the
            number of words.
        instrument: An unsaved instrument to fill in (e.g. the admin's), else new.

    Returns:
        The new :class:`~experiments.models.Instrument`, ``calibrating``.

    Raises:
        PackageError: If the package is invalid.
        DuplicatePackageError: If this build is already registered; nothing is stored.

    """
    from django.core.files.base import ContentFile

    from ..models import Instrument
    from . import calibration

    package = read_package(data)
    existing = find_registered(package)
    if existing:
        raise DuplicatePackageError(existing)
    language, form, measure, data_hash, script_version = package.identity
    meta = package.meta
    instrument = instrument or Instrument()
    instrument.language = language
    instrument.form = form
    instrument.measure = measure
    instrument.n_words = package.n_words
    instrument.age_min = package.ages[0]
    instrument.age_max = package.ages[-1]
    instrument.wordbank_retrieved = datetime.date.fromisoformat(
        meta["wordbank_retrieved"]
    )
    instrument.n_children = len(package.cohort.total)
    instrument.script_version = script_version
    instrument.data_hash = data_hash
    instrument.split_seed = meta["split_seed"]
    instrument.max_length = max(
        calibration.MIN_LENGTH,
        min(max_length or DEFAULT_MAX_LENGTH, package.n_words),
    )
    instrument.status = Instrument.CALIBRATING
    instrument.package.save(filename, ContentFile(data), save=False)
    instrument.save()
    calibration.queue_calibration(instrument)
    return instrument
