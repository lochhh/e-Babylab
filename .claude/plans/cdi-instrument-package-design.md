# CDI Instrument Package and Server-Side Calibration — Design

Status: approved (2026-11-27); implementation on hold

## Why

CDI-IRT scores in e-Babylab are much less accurate than they should be. A simulation on Wordbank Norwegian data
(write-up: `junhochai/BabyLex2.0-Optimisation`, branch `ch/norm-order`, `codex/CH/python-sim/README.md`) found:

- **The norms are smoothed in the wrong order.** `generateInstrumentFiles.r` smooths each word's norms with a
  polynomial over the CDI's list order instead of word difficulty. `fill_in_and_sort` computes the difficulty order
  (`word_purr`) but never uses it. This removes most of the per-word information.
- **The fix works.** Smoothing in difficulty order, plus a calibration fitted on simulated tests of real children,
  takes held-out accuracy at 25 items from r .93 / RMSE ~90 words to r .99 / RMSE ~36 (WS production). For WG
  comprehension it goes from r .85 / RMSE ~57 to r .97 / RMSE ~25. The current WG files barely beat guessing
  from age and sex.

Setting up an instrument is also error-prone:

- The researcher downloads and edits an R script, runs it, and uploads 14 CSVs into 14 admin fields.
- The files only line up by row position.
- Nothing records which data, script version or settings produced them.

The revamp is the moment to fix the method and simplify the workflow together.

## Goals

1. **One package file per instrument**, with explicit keys and provenance, replacing the 14 CSVs.
2. **One R script** (Docker optional) that the researcher runs with language, form and measure, producing the
   package with corrected norms. It is based on the fast generator (closed-form fits, difficulty order).
3. **One upload**: e-Babylab validates the package and registers a **public, versioned** instrument. Re-uploading
   the same build reuses the existing instrument.
4. **Calibration on the server**: on upload, e-Babylab simulates *its own* adaptive test on the packaged Wordbank
   answers and fits the calibration for **every test length from 5 to 50**, plus a held-out quality check.
5. **Scoring** uses the calibration for the experiment's test length, clamps the estimate to 0–N, and handles ages
   outside the norms.

## Non-goals

- A maintained catalogue, hosted packages or scheduled rebuilds (rejected to keep maintenance low).
- R, `mirt` or Redivis on the server.
- Instruments from non-Wordbank data. The format allows them later, but the script only reads Wordbank.
- Changing item selection or the θ estimator. With corrected norms, ML vs WLE makes no practical difference
  (held-out r within ±.006).
- The browser port of the CAT. Its reference cases should be regenerated from the new scoring once this lands.
- Fixing late-talker overestimation (see Decisions); v1 documents it as a known limitation.
- Migrating existing 14-file instruments (see Decisions).

## Anti-goals (failure even if it works)

- **A study's scoring changes part-way through.** An experiment keeps the instrument version it started with. A new
  build is a new instrument, never an in-place replacement.
- **Scoring with a calibration fitted for different code or a different test length.**
- **Silent low quality.** Poor held-out results (e.g. WG at 8–10 months) must be visible where researchers choose
  an instrument.
- **A larger e-Babylab image, or researchers needing Docker.**

## Constraints

- **Researchers run the script locally**, as today, with R or Docker. Wordbank access needs their own Redivis API
  token with data read scopes. wordbankr already requires this for the current script.
- **Script run time** on a 16-core laptop: about 10–11 min for the largest instrument (Norwegian WS: 9,225 children ×
  731 words). The 2PL fit runs twice (all children, training split) and dominates. WG takes a few minutes.
- **Server calibration cost**: one 50-item simulation per child, plus one on the training split. That's about
  10–12 CPU-minutes for Norwegian WS (about 3 min on 4 cores), done once per instrument and shared by everyone.
- **Instruments are public** (`Instrument` has no group scoping; `Experiment.instrument` is a nullable FK).
- **e-Babylab conventions** (`.claude/CLAUDE.md`): test-driven development; pytest runs in the dev container; use
  the Norwegian WS fixture data for CDI tests.

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Pre-built packages in the repo or image | Grows the image; needs a maintainer to rebuild | Rejected |
| A′ | Pre-built for all Wordbank instruments, hosted externally | Catalogue, hosting and rebuilds to maintain | Rejected: maintenance |
| B | Built entirely on the server | R, `mirt`, a Redivis token and minutes of waiting on the server | Rejected |
| D | Researcher runs a Docker image that also calibrates | Exact, but requires Docker (admin rights, licences) and ties packages to a scoring version | Superseded by D′ |
| **D′** | **Researcher runs an R script (Docker optional); server calibrates on upload** | Researchers need only R, as today. The server always calibrates with its own scoring code, can recalibrate stored instruments after a scoring change, and supports any test length. Cost: a background worker and a few CPU-minutes per instrument | **Chosen** |

## Design

### 1. Package format

A zip file, `<language>-<form>-<measure>-<retrieved-date>.cdi.zip`:

| File | Columns | Notes |
|---|---|---|
| `instrument.json` | — | Metadata (below) |
| `words.csv` | `word_id, word` | Wordbank item id and definition, word items only; defines word order everywhere else |
| `children.csv` | `data_id, age, sex, total, split, answers` | One row per Wordbank child. `split` is `train`/`test`. `answers` is a hex string with one bit per word, in `words.csv` order (1 = produces/understands). About 1 MB for Norwegian WS once zipped |
| `norms.csv` | `fit, word_id, sex, age, response, mean, sd` | `fit` is `all` or `train`; `response` 1/0; smoothed in difficulty order |
| `irt.csv` | `fit, word_id, a, b` | Global 2PL, IRT parameterisation; `fit` as above |

`instrument.json` holds:
- `language`, `form` (`WS`/`WG`), `measure` (`production`/`comprehension`), `n_words`, `ages`;
- `wordbank_retrieved` (date), `n_children`, `script_version`, `data_hash` (over `children.csv`), and the split
  seed.

Identity for de-duplication: (`language`, `form`, `measure`, `data_hash`, `script_version`).

Sexes are `Female`/`Male`, as in Wordbank and as the current admin assumes (`choices[0]` = female).

### 2. Builder script

`src/experiments/static/experiments/build_cdi_instrument.R` replaces `generateInstrumentFiles.r` and is served from
the Instrument admin. It's based on `generate_params_fast.R` and `export_wordbank.R` from the reference repo:

1. **Export** from Wordbank via wordbankr/redivis: word items only, the same response recoding as today, totals
   recomputed where NA.
2. **Split** children 80/20, stratified by age × sex, with a fixed seed recorded in `instrument.json`.
3. **Norms**, twice (all children; training split): closed-form normal fits of full-CDI scores (zeros removed)
   per word × age × sex × response, keeping cells with more than 5 children. Each age is smoothed by a polynomial
   over words in **difficulty order** (proportion producing/understanding at that age, rounded to 2 dp, stable
   ties): linear if the age's MAD < 100, else cubic, floor 20.
4. **Global 2PL** with `mirt`, twice (all; train), using all cores (`mirtCluster`).
5. **Write** the package, including the packed answers.

Usage: set `LANGUAGE`, `FORM` and `MEASURE` at the top of the script (or pass them as arguments) and run it with
`Rscript`. It installs its own R packages. It fails clearly if the Redivis token is missing or lacks scope (the
current error, `403 insufficient_scope … data.metadata`, is confusing). A Docker image that runs the same script is
published for researchers who prefer not to install R. Both routes produce identical packages.

### 3. Shared CAT and scoring module

Move the adaptive test and scoring logic out of the Django views in `src/experiments/cdi.py` into a pure-Python
module with no Django imports, e.g. `src/experiments/cdi_core.py`. It covers:

- first item, θ update and next-item selection (catsim, as today: `NumericalSearchEstimator(method="bounded")`
  with Dodd's heuristic, θ₀ = −5, `MaxInfoSelector`, first item = max peak information);
- scoring: running sum of `norm.logpdf` over 0..N, mode, calibration, clamp.

Define `SCORING_VERSION` in this module and bump it whenever selection or scoring changes. The live test views and
the calibration job both use this module, so calibration always matches scoring.

Deliberate scoring changes:
- **`norm.logpdf` instead of `log(norm.pdf(...))`**: avoids −inf in the tails, and can move the mode in extreme
  cases.
- **Calibration replaces `bmin`/`slope`.**
- **Clamp to 0–N.**
- **Ages outside the instrument's range** are scored with the nearest age, and the result is flagged. Today this
  raises a `KeyError`.

### 4. Calibration job

Runs in the background after upload, and on the "Recalibrate" admin action.

1. **Simulate** each **training** child's test once, up to `max_length` items (default 50, capped at `n_words`),
   using the `train` norms and IRT. Record the mode after each item from the running sum.
2. **Fit** `true ≈ α + β × mode` by least squares for each test length (5..`max_length`) × age × sex. *(Design
   call:)* cells with fewer than 20 children are fitted on age ± 1 month (same sex) and flagged.
3. **Quality**: simulate the **test** children with the `train` norms and IRT, apply the step-2 calibration, and
   record r, RMSE and the age-only RMSE (training means) per length × age × sex, plus pooled figures. Warnings
   start at r < .9 for an age, or RMSE ≥ 0.8 × the age-only RMSE.
4. **Final calibration**: repeat steps 1–2 on **all** children with the `all` norms and IRT. This is what scoring
   uses; step 3 estimates its accuracy.
5. **Store** the calibration (`test_length, sex, age, alpha, beta`) and quality rows, tagged with
   `SCORING_VERSION`. Set the instrument's status to `ready`, or to `failed` with the error.

**Worker** *(decided)*: Django 6's built-in Tasks API (`django.tasks`: `@task`, `.enqueue()`) with the
`django-tasks` database backend (the API's reference backend), so the queue lives in the existing Postgres, with no
Redis or Celery. One extra service in `docker-compose.yml` and `docker-compose.dev.yml` runs `manage.py db_worker`.
Tests use Django's built-in `ImmediateBackend`, so they need no worker. A synchronous management command
(`calibrate_instrument <id>`) runs the same task for manual use. Confirm during planning that the current
`django-tasks` release supports the project's Django and Postgres versions.

**Status**: `calibrating` → `ready` / `failed`. Only `ready` instruments appear in the experiment dropdown.

### 5. e-Babylab model and admin

**Model.** Replace `Instrument`'s 14 `FilerFileField`s with:
- the package file and the parsed metadata fields (language, form, measure, n_words, ages, Wordbank date,
  n_children, script version, data hash);
- status and error;
- `max_length`.

Add related tables, or JSON fields (the builder's call), for norms, IRT, packed answers, calibration and quality.
Scoring loads one instrument's norms for one sex and age, and one calibration row.

**Upload and validation.** Upload one `.cdi.zip`. Validation checks:
- every word has IRT parameters and norms for every fit × age × sex × response;
- the ages are contiguous;
- every child's answer string has `n_words` bits, and both splits are non-empty;
- the identity isn't already registered. If it is, show the existing instrument instead.

On success, queue the calibration job.

**Dropdown and quality.** The experiment's instrument dropdown only lists `ready` instruments whose `measure`
matches the experiment's assessment type (`COMP`/`PROD`) *(design call)*. Each shows a summary for the experiment's
test length, e.g. "Norwegian WS production · Wordbank 2026-11 · r .99 at 25 items ⚠ 2 warnings". The instrument
page shows quality by age, sex and length.

**Test length.** Any `Experiment.num_words` from 5 to `max_length` is supported. Above that, the admin warns and
offers to extend calibration to that length (re-run the job with a larger `max_length`).

**Recalibrate.** An admin action re-runs the job, e.g. after `SCORING_VERSION` changes or a failure. On startup or
deploy, instruments whose stored calibration has an older `SCORING_VERSION` are queued for recalibration
automatically.

**Versioning.** Instruments are never edited in place. A rebuild is a new instrument row, and experiments keep
their FK. Recalibration after a scoring change keeps the same instrument, because the change is the server's, not
the data's. Deleting an instrument that experiments use is blocked; it is currently `SET_NULL`, which silently
breaks running studies.

**Permissions.** Instruments are public, so uploading should be limited to trusted users via the existing Django
add permission on `Instrument`. That's configuration, not new code.

**Scoring.** `estimate_cdi()` uses `cdi_core` with the calibration for (`num_words`, sex, age). It stores the
estimate, plus the mode and an out-of-range-age flag on `SubjectData` (or with the CDI results), so later re-scoring
is possible.

**Docs and help text.** Replace the R-script instructions (`INSTRUMENT_HELP_TEXT`,
`docs/source/user_guide/instrument-administration.md`) with: get a Redivis token, run the script (or the Docker
image), upload the package, and wait for "ready". Remove `generateInstrumentFiles.r`.

### 6. Testing

- **Golden cases:** port `check_reference.py`'s three Norwegian cases (word order + estimate) to pytest against
  `cdi_core`. Re-baseline the estimates deliberately for the scoring changes, and record the change.
- **Calibration job:** on a small committed package (subset of Norwegian WS):
  - a prefix-length test (the mode after k items equals a k-item test's mode);
  - the fit per length/age/sex, the pooling rule, and quality rows;
  - status transitions and failure handling.
- **Upload validation:** a valid package, each kind of invalid package and a duplicate (parametrized).
- **Builder script:** a small R test on a fixture export (norm smoothing order, thresholds, package layout), run in
  CI via Docker.
- **Fixtures:** the small package replaces the 14-file `real_instrument` fixture in `tests/conftest.py`.

## Left to the builder

- Storage of package contents (related tables vs JSON fields), and model/migration details.
- Retry policy, and how the dropdown shows `calibrating`/`failed`.
- Admin layout for upload, quality and warnings.
- Exact R script arguments and logging; Docker image tag scheme.
- Fixture subset size.

## Decisions

1. **Existing 14-file instruments are dropped** in the revamp. The migration removes the old `Instrument` fields and
   rows. Experiments that pointed at them keep their data (`CdiResult`, stored estimates) but have no instrument
   until one is chosen again. The release notes must say this, and admins should re-add the instruments they use
   before upgrading running studies.
2. **Late talkers are a later fix.** v1 ships without it. Planned for a later script version: for sparse "doesn't
   produce" cells (≤ 5 children), pool adjacent ages (and/or sexes) instead of extrapolating the smoothing curve.
   This is also expected to help WG at 8–10 months, where the sparse side is the children who *do* know a word.
   Because the server keeps the answers, a new script version just means re-uploading a package; nothing else
   changes.
