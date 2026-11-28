# CDI Instrument Package — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 14-CSV CDI instrument with one `.cdi.zip` package built by an R script, calibrated on the
server per test length, and scored with corrected norms.

**Architecture:** A pure-Python core (`cdi/package.py` parses and validates packages, `cdi/cat.py` runs the adaptive
test and scores, pure parts of `cdi/calibration.py` simulate and fit) sits under thin Django layers (models, a
`django.tasks` task, admin, views, import/export). Package contents stay in the stored zip and are parsed once per
process (instruments are immutable); only calibration and quality results go into tables.

**Tech Stack:** Django 6.1 (`django.tasks`), `django-tasks-db` 0.13 (database backend, `db_worker`), catsim 0.21,
numpy, scipy, pandas; R 4 (`dplyr`, `tidyr`, `readr`, `mirt`, `wordbankr`, `zip`, `openssl`) for the builder.

**Spec:** `.claude/plans/cdi-instrument-package-design.md`

## Global Constraints

- Python and pytest run in the dev container: `docker compose -f docker-compose.dev.yml exec web uv run pytest /usr/src/tests/...`.
- TDD; parametrize scenarios with `pytest.mark.parametrize`; check `tests/conftest.py` before adding fixtures.
- Public functions: type hints and Google docstrings with Args/Returns (ruff `D`, convention google).
- `cdi/cat.py` and the pure functions in `cdi/package.py`/`cdi/calibration.py` import nothing from Django.
- `cdi/__init__.py` is empty (no re-exports).
- Sexes are exactly `Female`/`Male`; measures exactly `production`/`comprehension`; forms `WS`/`WG`; WS has no comprehension.
- Test lengths 5..`max_length`; `max_length` defaults to `min(50, n_words)`, can only grow, capped at `n_words`.
- `METHOD_REVISION = 1` in `cdi/cat.py`; bump only when items asked or estimates change.
- Calibration cell rules: fewer than 3 children or no spread in mode → nearest fitted age, same sex, flag `fallback`;
  fewer than 20 → flag `small_cell`. Quality warning: r < .9 for an age, or RMSE ≥ 0.8 × age-only RMSE.
- Commits: verb-first subject, usually no body, never a Co-Authored-By line, no `feat:` prefixes.
- Edit static files in `src/experiments/static/experiments/`, never `src/static/`.

## Decisions made while planning (not in the spec)

- **Storage:** `Instrument.package` (`FileField`, `upload_to="instruments/"`) keeps the zip; parsed contents are cached
  per process by `(pk, package.name)`. Tables only for calibration (`InstrumentCalibration`) and quality
  (`InstrumentQuality`). No word/norm/child tables.
- **Scoring before calibration is ready** (user decision): the CDI always runs; if the instrument has no calibration
  for the current `METHOD_REVISION`, the mode is stored, the estimate left `None`, and the flag `pending_calibration`
  set. The calibration task re-scores those participants when it finishes. So an imported or recalibrating instrument
  never blocks participants (this supersedes "can't run until ready" in §5 import).
- **Mode** is `argmax` over totals 0..N of the summed `norm.logpdf` (no `+1`, no `ones` start); calibration absorbs
  the old offset.
- **Flags** on `SubjectData.cdi_flags`: comma-separated codes `age_out_of_range`, `fallback`, `small_cell`,
  `pending_calibration`.
- **Calibration runs serially** in the worker (about 12 CPU-minutes for Norwegian WS); no process pool.
- **Expand/contract migrations** so every commit passes: add new fields nullable first, switch code, then drop the
  old fields and rows (Decision 1) and make the new fields required.
- **Release notes** go in the PR description ("Behaviour changes to note"), not a file.
- **Fixture data:** built from the user's earlier export at
  `/private/tmp/claude-501/-Users-chlo-Work-junho-babylex-optimisation/192356cd-8649-4c28-add3-8c0194db50f5/scratchpad/wordbank`
  (Norwegian WS production; `admin.csv`, `responses.csv`, `items.csv`). It is in a temp folder, so Task 2 builds the
  fixture first.

## Review Focus

1. **Old exports carry fields that no longer exist** (`assess_type`, `instr_name`, the 14 file FKs): import must
   deserialize with `ignorenonexistent=True` and still succeed. Test in Task 10.
2. **A participant's answers include a word not in the package** (word list changed, or a `CdiResult` label edited):
   scoring must skip unknown labels, not crash. Test in Task 7.
3. **Sex answer matches neither choice exactly** (`" Female "`, `"FEMALE"`): keep today's case-insensitive,
   strip-whitespace match against `choices[0]`. Test in Task 7.
4. **Re-uploading the same package** (identity already registered) must point to the existing instrument and create
   nothing, including no stored file. Test in Task 9.
5. **A word with no variance in Wordbank** (everyone knows it, or nobody): `mirt` can't fit it; the builder must leave
   it out of `words.csv` so every word has IRT parameters. Test in Task 2.

---

### Task 0: Record planning decisions in the design

**Files:** Modify `.claude/plans/cdi-instrument-package-design.md`

- [ ] **Step 1:** Change `Status:` to `approved (2026-11-27); implementation in progress`.
- [ ] **Step 2:** In §5, replace "the experiment can't run until the instrument is `ready`" with the pending-calibration
  behaviour; under **Scoring**, add one sentence: no calibration for the current revision → mode stored, estimate
  empty, `pending_calibration` flag, re-scored when calibration finishes.
- [ ] **Step 3:** Under "Left to the builder", record the storage decision (zip + per-process cache; tables for
  calibration and quality only).
- [ ] **Step 4: Commit** — `git commit -m "Record CDI storage and pending-calibration decisions"`

### Task 1: Move CDI views into a `cdi` subpackage

**Files:**
- Move: `src/experiments/cdi.py` → `src/experiments/cdi/run.py` (`git mv`); create empty `src/experiments/cdi/__init__.py`
- Modify: `src/experiments/urls.py:6`, `tests/test_unit/test_cdi.py:14`, `tests/test_integration/test_estimate_cdi.py:15`
- Test: existing CDI tests

- [ ] **Step 1:** `git mv`, fix relative imports in `run.py` (`from ..forms`, `from ..models`, `from ..views`).
- [ ] **Step 2:** `urls.py`: `from .cdi import run as cdi_run_views` (or `from .cdi import run`) and update the two
  `re_path` targets; tests import `experiments.cdi.run`. Update any `monkeypatch` target strings `experiments.cdi.` →
  `experiments.cdi.run.`.
- [ ] **Step 3:** Run `.../pytest /usr/src/tests` — Expected: same pass count as before the move.
- [ ] **Step 4: Commit** — `git commit -m "Move CDI views into a cdi subpackage"`

### Task 2: Builder R script, its test, and the fixture package

**Files:**
- Create: `src/experiments/static/experiments/build_cdi_instrument.R`
- Create: `tests/r/test_build_cdi_instrument.R`, `tests/r/fixture_export/{admin,responses,items}.csv`
- Create: `tests/data/norwegian-ws-production-package/norwegian-ws-production-fixture.cdi.zip` and `README.md`
- Create: `.github/workflows/test-r.yaml`

**Interfaces:**
- Produces: the package layout of design §1, exactly. `answers` hex: ⌈n_words/4⌉ lowercase hex digits; word *i*
  (0-based, `words.csv` order) is bit `3 - i % 4` of digit `i // 4` (most significant bit first); padding bits 0.
  `data_hash` = lowercase sha256 hex of the `children.csv` bytes as stored in the zip. `instrument.json` keys:
  `language, form, measure, n_words, ages (sorted int list), wordbank_retrieved (YYYY-MM-DD), n_children,
  script_version ("1"), data_hash, split_seed`. `irt.csv` and `norms.csv` rows only for words in `words.csv`.
  `norms.csv`: `sd`, `mean` ≥ 20 (smoothing floor); `response` 1/0.

- [ ] **Step 1: Write the R test** `tests/r/test_build_cdi_instrument.R` with `stopifnot` checks against a tiny
  committed synthetic export (`fixture_export/`: ~120 children, ages 20–21, both sexes, 10 words, one word answered
  1 by every child). Runs the script with `INPUT_DIR=tests/r/fixture_export OUT_DIR=<tmp> LANGUAGE=Test FORM=WS
  MEASURE=production`, unzips the result and asserts:
  - the zip holds exactly the five files; `instrument.json` has every key above, `n_words == 9`;
  - the no-variance word is absent from `words.csv`, `irt.csv` and `norms.csv` (Review Focus 5);
  - `norms.csv` has rows for every `fit ∈ {all,train}` × word × sex × age × response, all `mean`/`sd` ≥ 20;
  - smoothing runs in difficulty order: for one age × sex × response, the smoothed `mean`, re-sorted by that age's
    proportion knowing each word, is monotone for a linear fit (degree 1 when MAD < 100);
  - split: both `train` and `test` non-empty, ~80% train within each age × sex;
  - every `answers` string has `ceiling(9/4)` hex digits and decodes back to `responses.csv`;
  - `data_hash` equals `openssl::sha256(file("children.csv"))`.
- [ ] **Step 2: Run it** (Docker, reusing the `rlib` volume):
  `docker run --rm -v rlib:/usr/local/lib/R/site-library -v "$PWD":/w -w /w rocker/r-ver:4 Rscript tests/r/test_build_cdi_instrument.R`
  — Expected: FAIL (script missing).
- [ ] **Step 3: Implement `build_cdi_instrument.R`**, porting `generate_params_fast.R` (difficulty order only) and
  `export_wordbank.R` from `junho-babylex-optimisation/codex/CH/python-sim/`:
  - settings at the top (`LANGUAGE`, `FORM`, `MEASURE`, `SPLIT_SEED <- 1`, `SCRIPT_VERSION <- "1"`), overridable by
    env vars or `commandArgs`; `INPUT_DIR` (skip Wordbank, read the three CSVs) and `OUT_DIR` (default `.`);
  - installs missing packages; without `INPUT_DIR`, stops with a clear message if `REDIVIS_API_TOKEN` is unset, and
    wraps the Wordbank calls to turn `403 insufficient_scope` into "Your Redivis token needs data read scopes
    (data.metadata and data)";
  - split: `set.seed(SPLIT_SEED)`, 80% per age × sex (`slice_sample(prop = 0.8)`);
  - norms and 2PL each for `all` and `train`; drop words with no variance in either fit before writing anything;
  - writes `<language>-<form>-<measure>-<retrieved-date>.cdi.zip` with `zip::zip` (lowercase, spaces → `-`).
- [ ] **Step 4: Run the R test** — Expected: exits 0.
- [ ] **Step 5: Build the full Norwegian WS package** from the earlier export (`INPUT_DIR` = the path under
  "Decisions"; `wordbank_retrieved` = `2026-11-27`). Keep it in the scratchpad, not in git.
- [ ] **Step 6: Cut the committed fixture** with a short Python snippet (record it in the fixture `README.md`): keep
  `words.csv` and `irt.csv` whole; keep `norms.csv` rows for ages 22–24 only; keep 40 children per age × sex at ages
  22–24 (seed 1, keeping their `split`), so 240 children; set `ages = [22, 23, 24]`, `n_children = 240`, recompute
  `data_hash`. Target size under 1 MB.
- [ ] **Step 7:** Add a separate workflow `.github/workflows/test-r.yaml` that runs only when the script or its test
  changes (`on: push/pull_request` with `paths: [src/experiments/static/experiments/build_cdi_instrument.R, tests/r/**,
  .github/workflows/test-r.yaml]`) plus `workflow_dispatch` for a manual run. Job: `r-lib/actions/setup-r` (pinned by
  commit SHA like the other actions), install `dplyr tidyr readr mirt zip openssl`, run the R test.
- [ ] **Step 8: Commit** — two commits: `Add CDI instrument builder script` (script, R test, CI) and
  `Add Norwegian WS fixture package` (zip + README).

### Task 3: Package parsing and validation

**Files:**
- Create: `src/experiments/cdi/package.py` (pure part)
- Test: `tests/test_unit/test_cdi_package.py`

**Interfaces:**
- Produces:
  - `class PackageError(ValueError)` with `problems: list[str]`; `str()` joins them.
  - `@dataclass(frozen=True) class Norms: yes_mean, yes_sd, no_mean, no_sd: np.ndarray` (each `(n_words,)`) —
    defined in `cat.py` (Task 4) and imported here; define it first if Task 3 runs before Task 4.
  - `@dataclass(frozen=True) class Package` with `meta: dict`, `word_ids: tuple[int, ...]`, `words: tuple[str, ...]`,
    `ages: tuple[int, ...]`, `children: Children`; methods `norms(fit: str, sex: str, age: int) -> Norms`,
    `irt(fit: str) -> tuple[np.ndarray, np.ndarray]` (a, b), property `identity -> tuple[str, str, str, str, str]`
    (language, form, measure, data_hash, script_version), property `n_words -> int`.
  - `@dataclass(frozen=True) class Children: data_id, age, total: np.ndarray[int]; sex, split: np.ndarray[str];
    answers: np.ndarray[uint8] (n_children, n_words)`.
  - `read_package(data: bytes) -> Package` — raises `PackageError` listing every problem found.
  - `decode_answers(hex_str: str, n_words: int) -> np.ndarray` and `encode_answers(bits) -> str` (tests and fixture).

- [ ] **Step 1: Write failing tests** (fixture zip from Task 2 via a `fixture_package_bytes` session fixture in
  `tests/conftest.py`):
  - `test_read_package_fixture`: `n_words` equals the row count of the fixture's `words.csv`, `ages == (22, 23, 24)`,
    `children.answers.shape == (240, n_words)`, `norms("all", "Female", 23).yes_mean.shape == (n_words,)`.
  - `test_encode_decode_round_trip` parametrized over n_words 1, 4, 5, 731.
  - `test_read_package_rejects` parametrized over a helper that rewrites one member of the fixture zip; each case
    asserts the `PackageError` message contains the given text:
    missing member (`"norms.csv"`), word without IRT row (`"IRT"`), missing norm cell (`"norms"`), non-contiguous ages
    (`"contiguous"`), answer string of wrong length (`"answers"`), empty test split (`"split"`), data hash mismatch
    (`"data_hash"`), duplicate word text (`"duplicate"`), WS comprehension (`"comprehension"`), `n_words < 5`,
    sd ≤ 0 or NaN (`"sd"`), not a zip (`"zip"`).
- [ ] **Step 2: Run** `.../pytest /usr/src/tests/test_unit/test_cdi_package.py -v` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** with `zipfile` + `pandas`; norms kept as arrays indexed `[fit][(sex, response)]` of shape
  `(n_ages, n_words)` in `words.csv` order.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Add CDI package parsing and validation"`

### Task 4: Adaptive test and scoring core

**Files:**
- Create: `src/experiments/cdi/cat.py`
- Create: `tests/data/norwegian-ws-production-package/golden_cases.json`
- Test: `tests/test_unit/test_cdi_cat.py`

**Interfaces:**
- Consumes: `Package` (Task 3) in tests only.
- Produces:
  - `METHOD_REVISION: int = 1`, `START_THETA = -5.0`
  - `make_item_bank(a: np.ndarray, b: np.ndarray) -> catsim.ItemBank` (columns a, b, c=0, d=1)
  - `first_item(bank) -> int` — max peak information (today's `sort_items(...)[0]`)
  - `next_item(bank, administered: Sequence[int], responses: Sequence[int], theta: float) -> tuple[int, float]` —
    `NumericalSearchEstimator(method="bounded")`, then `MaxInfoSelector`; if θ is infinite, the highest-peak-information
    item not yet administered (today's fallback)
  - `simulate_test(bank, answers: np.ndarray, n_items: int) -> tuple[list[int], list[int]]`
  - `modes_after_each_item(norms: Norms, items: Sequence[int], responses: Sequence[int]) -> np.ndarray` (length
    `len(items)`; entry k = mode after k+1 items)
  - `mode(norms, items, responses) -> int` (last entry of the above; `0` for no items)
  - `calibrated_estimate(mode: int, alpha: float, beta: float, n_words: int) -> float` — `α + β·mode` clamped to
    `[0, n_words]`

- [ ] **Step 1: Write failing tests:**
  - `test_modes_match_direct_logpdf_sum`: for a random 10-item sequence, `modes_after_each_item` equals
    `argmax(sum(norm.logpdf(arange(N+1), m, s)))` computed per prefix.
  - `test_prefix_property`: `simulate_test(bank, answers, 10)[0][:k] == simulate_test(bank, answers, k)[0]` for k in
    (5, 7) on a fixture child.
  - `test_first_item_is_max_peak_information` against `catsim.irt.inf_hpc/max_info_hpc` directly.
  - `test_calibrated_estimate_clamps` parametrized: (mode, α, β, N) → expected, including below 0 → 0 and above N → N.
  - `test_golden_cases` parametrized over `golden_cases.json` entries: items asked in order and `mode` at lengths
    10, 25, 50 match; the file's `method_revision` equals `cat.METHOD_REVISION`.
- [ ] **Step 2: Run** `.../test_cdi_cat.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement `cat.py`.** Then create `golden_cases.json`: 12 fixture children, 4 per age 22–24, 2 per sex,
  chosen by total so each age has one below the 10th percentile (late talker), one above the 90th, two in between;
  record `data_id`, `items` (50), `modes` {10, 25, 50}, and top-level `method_revision: 1`. Generate with a snippet run
  once in the container; record the command in the fixture README.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Add pure CDI adaptive test and scoring module"`

### Task 5: Calibration and quality fitting (pure)

**Files:**
- Create: `src/experiments/cdi/calibration.py` (pure functions only in this task)
- Test: `tests/test_unit/test_cdi_calibration.py`

**Interfaces:**
- Consumes: `Package`, `cat.simulate_test`, `cat.modes_after_each_item`, `cat.make_item_bank`.
- Produces:
  - `@dataclass(frozen=True) class CalibrationFit: length: int; sex: str; age: int; alpha: float; beta: float;
    n: int; flags: tuple[str, ...]`
  - `@dataclass(frozen=True) class QualityRow: length: int; sex: str | None; age: int | None; n: int;
    r: float | None; rmse: float; age_only_rmse: float; warning: bool`
  - `simulate_modes(package: Package, fit: str, rows: np.ndarray, max_length: int) -> np.ndarray` — shape
    `(len(rows), max_length)`, child *i* simulated with the `fit` IRT and scored with the `fit` norms at its own age/sex
  - `fit_calibration(modes, totals, ages, sexes, ages_range: Sequence[int], max_length: int) -> list[CalibrationFit]`
    — one row per length 5..max_length × sex × age in `ages_range`, by `numpy.polyfit(mode, total, 1)`
  - `assess_quality(calibration, modes, totals, ages, sexes, train_means: dict[tuple[int, str], float], n_words) ->
    list[QualityRow]` — rows per (length, age, sex), (length, age, None) and (length, None, None); `r` is `None` with
    fewer than 3 children or zero variance; `warning` only on (length, age, None) rows
  - `run_calibration(package: Package, max_length: int) -> tuple[list[CalibrationFit], list[QualityRow]]` — design §4
    steps 1–4 (train fit → quality on test → final fit on all)

- [ ] **Step 1: Write failing tests** on synthetic arrays (no simulation) for the fit rules, and one small end-to-end run:
  - `test_fit_recovers_line`: totals = 3 + 2·mode exactly → α≈3, β≈2, no flags.
  - `test_cell_flags` parametrized: n=25 → `()`, n=10 → `("small_cell",)`, n=2 → `("fallback", "small_cell")` with
    α/β copied from the nearest fitted age of the same sex (ties → the younger age), constant mode → `fallback`.
  - `test_quality_warning` parametrized: r=.95 & rmse ratio .5 → no warning; r=.85 → warning; ratio .8 → warning.
  - `test_run_calibration_fixture`: `run_calibration(fixture_package, max_length=6)` returns
    `2 lengths × 2 sexes × 3 ages = 12` calibration rows and quality rows for lengths 5, 6; all α, β finite.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Add CDI calibration and quality fitting"`

### Task 6: Background worker

**Files:**
- Modify: `pyproject.toml`, `uv.lock` (`uv add django-tasks-db` on the host), `src/config/settings.py`,
  `docker-compose.yml`, `docker-compose.dev.yml`, `tests/conftest.py`
- Test: `tests/test_unit/test_config.py`

- [ ] **Step 1: Write failing tests** in `test_config.py`: `"django_tasks_db" in settings.INSTALLED_APPS`, and
  `TASKS["default"]["BACKEND"] == "django_tasks_db.DatabaseBackend"` when read from `config.settings` (reload the
  module the way the existing config tests do); plus a test that the test session uses
  `django.tasks.backends.immediate.ImmediateBackend`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement:** add the dependency; settings `TASKS = {"default": {"BACKEND": "django_tasks_db.DatabaseBackend", "QUEUES": ["default"]}}`;
  in `tests/conftest.py` `pytest_configure` set `settings.TASKS` to the ImmediateBackend; add a `worker` service to
  both compose files (same image/env/volumes as `web`, command `python manage.py db_worker`, dev waits for `db`
  with `wait-for-it.sh`); rebuild the dev image (`docker compose -f docker-compose.dev.yml up -d --build`).
- [ ] **Step 4: Run** the full suite, then `docker compose -f docker-compose.dev.yml exec worker python manage.py db_worker --help`
  — Expected: PASS, and the help text prints (confirms `django-tasks-db` works on Django 6.1). If it fails on 6.1,
  stop and ask the user.
- [ ] **Step 5: Commit** — `git commit -m "Add a database-backed task worker"`

### Task 7: New instrument model, calibration task and scoring

**Files:**
- Modify: `src/experiments/models.py`; Create migration `0021_cdi_package.py`
- Modify: `src/experiments/cdi/package.py` (Django part), `src/experiments/cdi/calibration.py` (task),
  `src/experiments/cdi/run.py`
- Create: `src/experiments/management/commands/calibrate_instrument.py`
- Modify: `tests/conftest.py` (new `cdi_instrument` fixture), `tests/test_unit/test_cdi.py`,
  `tests/test_integration/test_estimate_cdi.py`

**Interfaces:**
- Produces (models, expand step — new fields nullable, old 14 fields untouched):
  - `Instrument`: `package` (`FileField`, `upload_to="instruments/"`), `language`, `form`, `measure` (choices
    `production`/`comprehension`), `n_words`, `age_min`, `age_max`, `wordbank_retrieved` (`DateField`), `n_children`,
    `script_version`, `data_hash`, `split_seed`, `max_length`, `status` (`calibrating`/`ready`/`failed`, default
    `calibrating`), `error` (`TextField`, blank), `method_revision` (`IntegerField`, null — revision of the stored
    calibration). `UniqueConstraint` on (language, form, measure, data_hash, script_version).
    `__str__` → `"Norwegian WS production · Wordbank 2026-11"` (language as stored, `wordbank_retrieved` as `YYYY-MM`).
    `needs_calibration(max_length: int | None = None) -> bool`: `status == "failed"` or
    `method_revision != cat.METHOD_REVISION` or `(max_length or 0) > self.max_length`.
    `warned_lengths() -> set[int]`: lengths with a quality warning or a flagged calibration row.
  - `InstrumentCalibration(instrument FK CASCADE, length, sex, age, alpha, beta, n, flags CharField blank)`, unique on
    (instrument, length, sex, age).
  - `InstrumentQuality(instrument FK CASCADE, length, sex null, age null, n, r null, rmse, age_only_rmse, warning)`.
  - `SubjectData`: `cdi_mode` (`IntegerField`, null), `cdi_flags` (`CharField(max_length=200, blank=True)`).
  - `Experiment.instrument` → `on_delete=models.PROTECT`.
- Produces (functions):
  - `package.load(instrument) -> Package` — `functools.lru_cache` on `(instrument.pk, instrument.package.name)`.
  - `package.register(data: bytes, filename: str, max_length: int | None = None) -> Instrument` — validates, creates
    the row with parsed metadata and `max_length = min(max_length or 50, n_words)`, enqueues calibration; raises
    `DuplicatePackage(existing: Instrument)` (subclass of `PackageError`) when the identity exists, storing nothing.
  - `calibration.calibrate_instrument` — `@task`, arg `instrument_id: int`; sets `calibrating`, runs
    `run_calibration`, replaces calibration and quality rows and sets `method_revision`, `status="ready"` in one
    transaction; on exception `status="failed"`, `error=str(exc)`; afterwards re-scores every `SubjectData` of
    experiments using the instrument whose `cdi_flags` contains `pending_calibration`.
  - `run.estimate_cdi(run_uuid) -> float | None` — loads the package, maps sex (case-insensitive, stripped, against
    `choices[0]`) to `Female`/`Male`, clamps age to `[age_min, age_max]` (flag `age_out_of_range`), maps
    `CdiResult.given_label` to word indices skipping unknown labels, computes `cat.mode` with the `all` norms; looks up
    `InstrumentCalibration(length=experiment.num_words, sex, age)` only when
    `instrument.method_revision == cat.METHOD_REVISION`; with a row, `cat.calibrated_estimate` and the row's flags;
    without, estimate `None` and `pending_calibration`. Saves `cdi_estimate`, `cdi_mode`, `cdi_flags`.
  - `cdi_run` / `cdi_submit` / `cdi_generate_next_item` use `package.load(...)`, `cat.make_item_bank(*pkg.irt("all"))`,
    `cat.first_item`, `cat.next_item`; session keeps only `administered_items`, `responses`, `est_theta`, `words`,
    `irt_run`.
  - `manage.py calibrate_instrument <id> [--max-length N]` — runs `calibrate_instrument.call(id)` synchronously.
- Fixture: session-scoped `cdi_instrument` in `tests/conftest.py` = `package.register(fixture bytes, max_length=10)`
  (calibrates immediately under ImmediateBackend).

- [ ] **Step 1: Write failing tests:**
  - models: `needs_calibration` parametrized over (status, method_revision, requested max_length) → bool, covering
    the spec's three triggers and the "nothing changed" case; `__str__`; `PROTECT` blocks deleting a used instrument.
  - `register`: creates `ready` instrument with metadata from the fixture and 6 lengths × 2 × 3 calibration rows;
    second call raises `DuplicatePackage` and `Instrument.objects.count()` stays 1 and no new file is stored
    (Review Focus 4).
  - task: failure path (monkeypatch `run_calibration` to raise) → `status == "failed"` and `error` set.
  - `estimate_cdi` (rewrite `test_estimate_cdi.py` around `cdi_instrument`, `num_words=10`): parametrized
    real-children cases from `golden_cases.json` answered through `CdiResult`s give `cdi_mode` equal to the golden
    mode at 10; all-no / all-yes 10-item patterns give `0 <= estimate <= n_words` (exact 0 / N depends on the fitted
    line, so the exact clamp is pinned by `test_calibrated_estimate_clamps` in Task 4); age 30 months → `age_out_of_range` flag and age 24 used; sex `" FEMALE "` scored as
    Female (Review Focus 3); unknown label skipped (Review Focus 2); instrument with `method_revision=None` →
    estimate `None`, `pending_calibration`, then running the task fills the estimate and clears the flag.
  - views (`test_cdi.py`): rewrite the mocked tests around `cdi_instrument` and the test client — first item equals
    `cat.first_item`; submitting `num_words` answers redirects to the experiment or end page.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** models + migration (`makemigrations`, check it only adds fields/models and alters the FK),
  then the functions above, then the command.
- [ ] **Step 4: Run** the full suite — Expected: PASS.
- [ ] **Step 5: Commit** — two commits: `Add package-based instrument fields and calibration tables`
  (models, migration, register, task, command) and `Score CDIs with the package and per-length calibration`
  (run.py, tests).

### Task 8: Re-queue outdated calibrations after migrate

**Files:** Modify `src/experiments/apps.py`; Test `tests/test_unit/test_apps.py`

- [ ] **Step 1: Write failing test:** after creating an instrument with `method_revision = cat.METHOD_REVISION - 1`
  and `status="ready"`, sending `post_migrate` for the experiments app enqueues (monkeypatch `.enqueue`) exactly that
  instrument; one with the current revision or `status="calibrating"` is not enqueued.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** a `post_migrate` receiver connected in `ExperimentsConfig.ready()` (sender = this app).
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Recalibrate instruments after a method revision change"`

### Task 9: Admin — upload, instrument page, recalibrate, dropdown

**Files:**
- Modify: `src/experiments/admin.py`, `src/experiments/forms.py` (`ExperimentForm`), `src/experiments/models.py`
  (remove `Experiment.assess_type`; migration `0022_remove_experiment_assess_type.py`),
  `src/experiments/reporter.py:201-205`
- Test: `tests/test_unit/test_admin.py`, `tests/test_unit/test_forms.py`, `tests/test_unit/test_reporter.py`

**Interfaces:**
- `InstrumentAdmin`: add form has `package` (file) and `max_length` only; save calls `package.register`; a
  `DuplicatePackage` becomes a form error with a link to the existing instrument's change page. Change form: metadata,
  status, error read-only; `max_length` editable, must be ≥ current and ≤ `n_words`; a larger value enqueues
  calibration. Read-only quality table (lengths 10, 25, 50 and `max_length` that exist; per age, sexes pooled: n, r,
  RMSE, age-only RMSE, ⚠️ on warnings) and a list of flagged calibration cells. Changelist action "Recalibrate":
  enqueue for selected instruments where `needs_calibration()`; message names skipped ones ("nothing changed").
  `INSTRUMENT_HELP_TEXT` links `/static/experiments/build_cdi_instrument.R` and lists the four steps (token, run,
  upload, wait for "ready").
- `ExperimentForm`: instrument queryset = `ready` instruments plus the instance's current one; labels prefixed `"⚠️ "`
  when `instance.num_words` (default 25) is in `warned_lengths()`; `clean()` rejects `num_words` < 5 or >
  `instrument.max_length` with "This instrument is calibrated for 5–{max_length} items. Increase its max length on the
  instrument page to use more."
- CDI fieldset: drop `assess_type`; append to its description: "⚠️ marks instruments with quality warnings at this
  test length. See the instrument page for details."
- Reporter: "CDI instrument" uses `str(instrument)`; add "CDI mode" and "CDI flags" after "CDI estimate".
  `SubjectDataAdmin.readonly_fields` gains `cdi_mode`, `cdi_flags`.

- [ ] **Step 1: Write failing tests** (admin client as superuser and as a staff user without `add_instrument`):
  upload fixture → instrument `ready`; duplicate upload → error containing the existing change URL; user without add
  permission gets 403 on the add page; `max_length` lower than current rejected; raising it enqueues; Recalibrate
  action parametrized over the four `needs_calibration` cases; dropdown excludes `calibrating`/`failed`, includes the
  current one, prefixes ⚠️ only for a warned length; `num_words` 4 and `max_length + 1` rejected; reporter columns.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**, including the `assess_type` removal migration (also drop it from `test_forms.py:581`).
- [ ] **Step 4: Run** the full suite — Expected: PASS.
- [ ] **Step 5: Commit** — `Add instrument package upload and quality page`, then
  `Show quality warnings in the instrument dropdown`, then `Remove the experiment assessment type`.

### Task 10: Experiment import/export

**Files:** Modify `src/experiments/import_export.py`, `src/experiments/views.py:83-97`; Test
`tests/test_unit/test_import_export.py`, `tests/test_integration/test_import_export.py`

**Interfaces:**
- `export_to_zip`: when an instrument is set, write `instrument/<package basename>` and
  `json_data["instrument_package"] = {"zip_path": ..., "max_length": ..., "identity": [...]}`; no serialized
  `Instrument`, no instrument media.
- `import_from_zip(request, zip_bytes) -> list[str]` (warnings): identity match → link; else, if
  `request.user.has_perm("experiments.add_instrument")`, `package.register(bytes, name, max_length)`, otherwise
  `ValueError("This experiment uses a CDI instrument that isn't on this server, and you don't have permission to add
  instruments.")`. Old format (`"instrument"` key or media with `source == "instrument"`): skip those files, leave the
  FK empty, return the warning "This export uses the old CDI instrument format. Choose an instrument for the
  experiment." All `serializers.deserialize` calls pass `ignorenonexistent=True`.
- `experiment_import` view adds each returned warning with `messages.warning`.

- [ ] **Step 1: Write failing tests** parametrized over: instrument registered (reused, no new row), not registered
  (registered, `ready` under ImmediateBackend), no add permission (ValueError message), old 14-CSV export built from a
  committed JSON snippet with `assess_type` and `instr_name` (imports, FK empty, warning; Review Focus 1), no
  instrument at all (unchanged behaviour).
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Export and import experiments with their CDI package"`

### Task 11: Drop the 14-file instruments

**Files:**
- Modify: `src/experiments/models.py` (remove `instr_name`, the 14 `FilerFileField`s, `_CSV_FILE_FIELDS`, `clean`;
  new fields non-null), migration `0023_drop_legacy_instruments.py` (RunPython: clear `Experiment.instrument`, delete
  all instruments whose `package` is empty; then remove/alter fields)
- Delete: `src/experiments/static/experiments/generateInstrumentFiles.r`, `tests/data/norwegian-ws-production/`
- Modify: `.claude/CLAUDE.md` (point CDI tests at `tests/data/norwegian-ws-production-package/`), `tests/conftest.py`
  (remove `real_instrument`, `instrument_factory`, `_NORWEGIAN_WS_FILES`)
- Test: `tests/test_integration/test_migrations.py`

- [ ] **Step 1: Write failing migration test** (pattern of the existing ones): at `0022`, create a legacy instrument
  and an experiment pointing at it; migrate to `0023`; the instrument is gone, the experiment remains with
  `instrument_id is None`, its `SubjectData.cdi_estimate` unchanged.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; grep for `instr_name`, `_CSV_FILE_FIELDS`, `real_instrument`, `generateInstrumentFiles`
  and remove every use.
- [ ] **Step 4: Run** the full suite — Expected: PASS.
- [ ] **Step 5: Commit** — `git commit -m "Drop the 14-file CDI instruments"`

### Task 12: Docs

**Files:** Modify `docs/source/user_guide/instrument-administration.md`, `experiment-setup.md` (CDI Administration,
lines 79–82), `experiment-administration.md:25-27`, `participant-data.md:12`, `video-tutorials.md:28`,
`docs/source/faq/general.md:59-61`

- [ ] **Step 1:** Rewrite each section as listed in design §5 "Docs and help text"; describe the flags in
  `participant-data.md` by their codes; state the late-talker limitation in `instrument-administration.md`.
- [ ] **Step 2:** Build the docs — `uv run --group docs sphinx-build -W docs/source docs/build` on the host —
  Expected: no warnings.
- [ ] **Step 3: Commit** — `git commit -m "Document the CDI instrument package workflow"`
