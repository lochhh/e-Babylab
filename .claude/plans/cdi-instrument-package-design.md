# CDI Instrument Package and Server-Side Calibration — Design

Status: approved (2026-11-27); implementation in progress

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
- **Today's correction ignores test length.** `bmin`/`slope` stretches the mode so that answering "no" or "yes" to
  all N words maps to 0 or N. A shorter test never reaches those end points, and nothing checks the correction
  against real children.

Setting up an instrument is also error-prone:

- The researcher downloads and edits an R script, runs it, and uploads 14 CSVs into 14 admin fields.
- The files only line up by row position.
- Nothing records which data, script version or settings produced them.

The revamp is the moment to fix the method and simplify the workflow together.

## Goals

1. **One package file per instrument**, with explicit keys and provenance, replacing the 14 CSVs.
2. **One R script** that the researcher runs with language, form and measure, producing the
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
- A Docker image for the builder script. Researchers need R, as they do today. Add one later if researchers ask.

## Anti-goals (failure even if it works)

- **A study's scoring changes part-way through.** An experiment keeps the instrument version it started with. A new
  build is a new instrument, never an in-place replacement.
- **Scoring with a calibration fitted for different code or a different test length.**
- **Silent low quality.** Poor held-out results (e.g. WG at 8–10 months) must be visible where researchers choose
  an instrument.
- **A larger e-Babylab image, or researchers needing Docker.**

## Constraints

- **Researchers run the script locally**, as today, with R. Wordbank access needs their own Redivis API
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
| **D′** | **Researcher runs an R script; server calibrates on upload** | Researchers need only R, as today. The server always calibrates with its own scoring code, can recalibrate stored instruments after a scoring change, and supports any test length. Cost: a background worker and a few CPU-minutes per instrument | **Chosen** |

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
current error, `403 insufficient_scope … data.metadata`, is confusing).

### 3. Shared CAT and scoring module

The CDI code moves into a subpackage, so the pure scoring code sits apart from the views and the outer
`views.py`:

```
src/experiments/cdi/
  __init__.py     # empty; no re-exports, so each module has one import path
  run.py          # participant-facing views (today's cdi.py)
  cat.py          # pure Python: item selection, scoring, METHOD_REVISION
  calibration.py  # background calibration task (§4)
  package.py      # .cdi.zip validation and import (§5)
```

`src/experiments/urls.py` and the two CDI test modules import `experiments.cdi.run` instead of `experiments.cdi`.

Move the adaptive test and scoring logic out of the views into `cdi/cat.py`, with no Django imports. It covers:

- first item, θ update and next-item selection (catsim, as today: `NumericalSearchEstimator(method="bounded")`
  with Dodd's heuristic, θ₀ = −5, `MaxInfoSelector`, first item = max peak information);
- scoring: running sum of `norm.logpdf` over 0..N, mode, calibration, clamp.

Define `METHOD_REVISION` in this module: a plain integer, incremented whenever a change alters which items are
asked or the estimate they produce. The golden-case tests (§6) record the revision they were baselined with, so a
change that moves an estimate fails the tests until the baseline and the revision are updated together. The live test
views and the calibration job both use this module, so calibration always matches scoring.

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
2. **Fit** `true ≈ α + β × mode` by least squares for each test length (5..`max_length`) × age × sex. Each cell
   is fitted on its own children only, as in the validated reference fit; neighbouring ages are not pooled. Cells
   with fewer than 20 children are flagged as a quality warning. A cell that can't be fitted at all (fewer than 3
   children, or no spread in the mode) uses the nearest fitted age of the same sex, and is flagged, like an age
   outside the norms.
3. **Quality**: simulate the **test** children with the `train` norms and IRT, apply the step-2 calibration, and
   record r, RMSE and the age-only RMSE (training means) per length × age × sex, plus pooled figures. Warnings
   start at r < .9 for an age, or RMSE ≥ 0.8 × the age-only RMSE.
4. **Final calibration**: repeat steps 1–2 on **all** children with the `all` norms and IRT. This is what scoring
   uses; step 3 estimates its accuracy.
5. **Store** the calibration (`test_length, sex, age, alpha, beta`) and quality rows, tagged with
   `METHOD_REVISION`. Set the instrument's status to `ready`, or to `failed` with the error.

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

On `Experiment`, remove `assess_type` (see "Measure lives on the instrument" below).

Add related tables, or JSON fields (the builder's call), for norms, IRT, packed answers, calibration and quality.
Scoring loads one instrument's norms for one sex and age, and one calibration row.

**Upload and validation.** Upload one `.cdi.zip`. Validation checks:
- every word has IRT parameters and norms for every fit × age × sex × response;
- the ages are contiguous;
- every child's answer string has `n_words` bits, and both splits are non-empty;
- the identity isn't already registered. If it is, show the existing instrument instead.

On success, queue the calibration job.

**Measure lives on the instrument.** `Instrument.measure` (comprehension/production), taken from the package, is
the only record of the measure. Remove `Experiment.assess_type` (`COMP`/`PROD`): today only the model and admin
form use it, and nothing in the views, templates or scoring reads it. Where the measure is needed (admin summary,
reports), read `experiment.instrument.measure`. Existing experiments lose their stored value; the release notes say
so.

**Dropdown and quality.** The experiment's instrument dropdown lists every `ready` instrument, labelled with its
measure, so the researcher picks the measure by picking the instrument. Labels carry no quality figures, e.g.
"Norwegian WS production · Wordbank 2026-11". An instrument with any quality warning at the experiment's test length
(the saved `num_words`, or the default for a new experiment) is prefixed with ⚠️, e.g. "⚠️ Norwegian WG
comprehension · Wordbank 2026-11". The CDI fieldset's description explains the symbol: "⚠️ marks instruments with
quality warnings at this test length. See the instrument page for details." The instrument page shows quality by
age, sex and length.

**Test length.** Any `Experiment.num_words` from 5 to `max_length` is supported. `max_length` is chosen on upload
(default 50, capped at `n_words`). Above it, the admin warns and offers to extend calibration to that length.
`max_length` only grows: extending re-runs the whole job, and because the job is deterministic and a k-item
test's mode doesn't depend on how far the run continues, lengths already calibrated come out identical, so running
studies' scores don't change. It can't be lowered, which would save no work and could remove the calibration an
experiment uses. New Wordbank data means a new package and so a new instrument, uploaded with its own
`max_length`; the old instrument keeps its own.

**Recalibrate.** An admin action re-runs the job (calibration and quality together), but only when something has
changed: the stored calibration has an older `METHOD_REVISION`, a larger `max_length` is requested, or the last run
failed. Otherwise the action is disabled, since the job is deterministic and would reproduce the stored results. On
startup or deploy, instruments whose stored calibration has an older `METHOD_REVISION` are queued for recalibration
automatically.

**Versioning.** Instruments are never edited in place. A rebuild is a new instrument row, and experiments keep
their FK. Recalibration after a scoring change keeps the same instrument, because the change is the server's, not
the data's. Deleting an instrument that experiments use is blocked; it is currently `SET_NULL`, which silently
breaks running studies.

**Permissions.** Instruments are public, so uploading should be limited to trusted users via the existing Django
add permission on `Instrument`. That's configuration, not new code.

**Scoring.** `estimate_cdi()` uses `cdi.cat` with the calibration for (`num_words`, sex, age). It stores the
estimate, plus the mode and flags on `SubjectData`, so later re-scoring is possible. If the instrument has no calibration for
the current `METHOD_REVISION` (just uploaded, imported or recalibrating), the mode is stored, the estimate left
empty and a `pending_calibration` flag set; the calibration job re-scores those participants when it finishes.

**Experiment import/export.** `import_export.py` today bundles the instrument's CSV files and matches instruments by
`instr_name`. It changes to:
- **Export** includes the instrument's `.cdi.zip` package and its `max_length`.
- **Import** matches on the package identity (`language`, `form`, `measure`, `data_hash`, `script_version`), not the
  name. If that instrument is registered, the experiment links to it. If not, import registers the package with the
  exported `max_length` and queues calibration. Participants can take the CDI meanwhile; their estimates are
  filled in when calibration finishes (see Scoring).
  Registering needs the add permission on `Instrument`; without it, import fails with a message saying so.
- **Old exports** (with the 14 CSVs) import without an instrument, with a warning to choose one, as for experiments
  whose instruments the migration drops (Decision 1).

**Docs and help text.**
- `INSTRUMENT_HELP_TEXT` and `docs/source/user_guide/instrument-administration.md`: replace the R-script instructions
  with: get a Redivis token, run the script, upload the package, and wait for "ready". Remove
  `generateInstrumentFiles.r`.
- `docs/source/user_guide/experiment-setup.md` (CDI Administration): remove `Assessment types`; the measure comes
  from the instrument. Explain the ⚠️ marker, the supported test lengths (5 to `max_length`) and extending them, and
  that ages outside the instrument's norms are scored with the nearest age and flagged instead of having to match.
- `docs/source/user_guide/experiment-administration.md` and `docs/source/faq/general.md`: describe the new
  import/export behaviour.
- `docs/source/user_guide/participant-data.md` and the participant report: list the new stored fields (mode,
  out-of-range-age flag) next to the CDI estimate.
- `docs/source/user_guide/video-tutorials.md`: note that the CDI set-up video shows the old 14-file flow.

**Release notes** collect the behaviour changes:
- existing 14-file instruments are removed, and experiments using them need an instrument chosen again
  (Decision 1);
- `Experiment.assess_type` is removed; the measure comes from the instrument;
- CDI estimates change for new studies: corrected norms, calibration per test length, and clamping to 0–N;
- old experiment exports import without their instrument;
- a background worker service is added to both compose files.

### 6. Testing

- **Golden cases:** run `cdi.cat` on 10–20 real children from the small committed package (below), answering each
  word with the child's Wordbank answer. Choose children across age, sex and vocabulary level, including late
  talkers and children near the ceiling. Record per child the items asked, in order, and the estimate at a few test
  lengths (e.g. 10, 25, 50), with the `METHOD_REVISION` they were baselined with. Re-baseline deliberately when
  results change, and increment the revision in the same change. These replace the three synthetic answer patterns
  in `tests/test_integration/test_estimate_cdi.py` (all no, all yes, alternating; female, 24 months, 5 words).
- **Clamping:** the all-no and all-yes patterns stay as edge cases, now asserting 0 and N. Today they score −3.4
  and 800 on the 731-word Norwegian WS.
- **Calibration job:** on a small committed package (subset of Norwegian WS):
  - a prefix-length test (the mode after k items equals a k-item test's mode);
  - the fit per length/age/sex, the small-cell warning and unfittable-cell fallback, and quality rows;
  - status transitions and failure handling;
  - Recalibrate runs only on an older `METHOD_REVISION`, a larger `max_length` or a failed run (parametrized).
- **Upload validation:** a valid package, each kind of invalid package and a duplicate (parametrized).
- **Import/export:** round trip with the instrument already registered, not registered (queues calibration), without
  the add permission, and an old 14-CSV export (parametrized).
- **Builder script:** a small R test on a fixture export (norm smoothing order, thresholds, package layout), run in
  CI with `r-lib/actions/setup-r`.
- **Fixtures:** the small package replaces the 14-file `real_instrument` fixture in `tests/conftest.py`.

## Left to the builder

- Model/migration details. *(Decided:* the package zip stays as a stored file, parsed once per process since
  instruments never change; only calibration and quality results get tables.*)*
- Retry policy, and how the dropdown shows `calibrating`/`failed`.
- Admin layout for upload, quality and warnings.
- Exact R script arguments and logging.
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
