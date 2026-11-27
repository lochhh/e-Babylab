# CDI Instrument Package and Builder — Design

Status: draft for review (2026-11-27)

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
- Nothing records which data, script version or settings produced them. (We could only reconstruct this for the
  Norwegian test files by regenerating them.)

The revamp is the moment to fix the method and simplify the workflow together.

## Goals

1. **One package file per instrument**, with explicit keys and provenance, replacing the 14 CSVs.
2. **One build command**: a Docker image the researcher runs with language, form and measure. It produces the
   package with the corrected norms, a fitted calibration and a quality report.
3. **One upload**: e-Babylab validates the package and registers a **public, versioned** instrument. Re-uploading
   the same build reuses the existing instrument.
4. **Exact calibration**: the builder simulates *e-Babylab's own* adaptive test and scoring, from shared code, so the
   calibration matches what participants get.
5. **Scoring** uses the package's calibration, clamps the estimate to 0–N, and handles ages outside the norms.

## Non-goals

- A maintained catalogue, hosted packages, scheduled rebuilds or server-side builds. These were rejected to keep
  maintenance low (see Approaches).
- Instruments from non-Wordbank data. The package format allows them later, but the builder only reads Wordbank.
- Changing item selection or the θ estimator. With corrected norms, ML vs WLE makes no practical difference
  (held-out r within ±.006). This can be revisited separately.
- The browser port of the CAT. Its reference cases should be regenerated from the new scoring once this lands.

## Anti-goals (failure even if it works)

- **A study's scoring changes part-way through.** An experiment must keep using the instrument version it started
  with; a new build is a new version, never an in-place replacement.
- **A package scored with different code than it was calibrated with.** A calibration fitted for one version of the
  test or scoring code must not be used with another.
- **Silent low quality.** A package whose held-out check is poor (e.g. WG at 8–10 months, small samples) must say
  so where the researcher chooses it.
- **A larger e-Babylab image.** No packages, R or `mirt` in the server image.

## Constraints

- **Researchers run the build locally**, as today. Docker is the only requirement; they need no local R or Python.
  Wordbank access needs their own Redivis API token with data read scopes. This is the same requirement wordbankr
  now imposes on the current R script.
- **Run times on a 16-core laptop:** about 7–8 min for the largest instrument (Norwegian WS: 9,225 children ×
  731 words, dominated by the 2PL fit), about 2–3 min for WG. Slower machines are fine; this is a one-off job.
- **Instruments are public** (`Instrument` has no group scoping; `Experiment.instrument` is a nullable FK).
- **e-Babylab conventions** (`.claude/CLAUDE.md`): test-driven development; pytest runs in the dev container; use
  the Norwegian WS fixture data for CDI tests.

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Pre-built library shipped in the repo or image | No server build, quality-checked; but grows the image and needs a maintainer to rebuild | Rejected: image size |
| A′ | Pre-built for all Wordbank instruments, hosted externally, downloaded on first use | Every language available; no R on the server; but a catalogue, hosting and rebuilds to maintain | Rejected: maintenance |
| B | Built on the server when first selected | Always current; but R, `mirt`, a Redivis token and a job queue on the server, and minutes of waiting | Rejected: image size, complexity |
| **D** | **Researcher runs a build image; one-file upload; first upload becomes public** | Least maintenance; same workflow shape as today but simpler; researchers need Docker and a Redivis token | **Chosen** |

## Design

### 1. Package format

A zip file, `<language>-<form>-<measure>-<build-date>.cdi.zip`, containing:

| File | Columns | Notes |
|---|---|---|
| `instrument.json` | — | Metadata (below) |
| `words.csv` | `word_id, word` | Wordbank item id and definition, word items only |
| `irt.csv` | `word_id, a, b` | Global 2PL (one model on all children), IRT parameterisation |
| `norms.csv` | `word_id, sex, age, response, mean, sd` | `response` 1 = produces/understands, 0 = not; smoothed in difficulty order |
| `calibration.csv` | `sex, age, alpha, beta` | estimate = clamp(α + β × mode, 0, N), with mode the argmax of the summed log-likelihood over 0..N |
| `quality.csv` | `sex, age, n_train, n_test, r, rmse, rmse_age_only` | Held-out check, per age × sex and pooled |

`instrument.json` holds:

- **What it is:** `language`, `form` (`WS`/`WG`), `measure` (`production`/`comprehension`), `n_words`, `ages`,
  `test_length` (the number of items the calibration was fitted for).
- **Where it came from:** `wordbank_retrieved` (date), `n_children`, `builder_version`, and a `data_hash` over
  the exported Wordbank data.
- **What it must be scored with:** `scoring_version`.
- **Summary quality:** pooled r and RMSE, and a `warnings` list.

Identity for de-duplication: (`language`, `form`, `measure`, `test_length`, `data_hash`, `builder_version`,
`scoring_version`). Same identity → same instrument.

Sexes are `Female`/`Male`, as in Wordbank and as the current admin assumes (`choices[0]` = female).

### 2. Shared CAT and scoring module

Move the adaptive test and scoring logic out of the Django views in `src/experiments/cdi.py` into a pure-Python
module with no Django imports, e.g. `src/experiments/cdi_core.py`. It covers:

- first item, θ update and next-item selection (catsim, as today: `NumericalSearchEstimator(method="bounded")`
  with Dodd's heuristic, θ₀ = −5, `MaxInfoSelector`, first item = max peak information);
- scoring: summed `norm.logpdf` over 0..N, mode, calibration, clamp.

Define `SCORING_VERSION` in this module and bump it whenever selection or scoring behaviour changes. The views in
`cdi.py` and the builder both import this module.

Behaviour changes in scoring, all deliberate:

- **`norm.logpdf` instead of `log(norm.pdf(...))`.** This avoids −inf in the tails. It can move the mode in extreme
  cases.
- **Calibration replaces `bmin`/`slope`.**
- **Clamp to 0–N.**
- **Ages outside the package's age range** are scored with the nearest age, and the result is flagged. Today this
  raises a `KeyError`.

### 3. Builder image

**This is a separate image from the e-Babylab server image.** It runs on the researcher's machine. R, wordbankr,
redivis and `mirt` live only here; the server image does not change. The Redivis token is the researcher's own,
passed with `--env-file`, and never reaches e-Babylab.

A Dockerfile in e-Babylab, e.g. `docker/cdi-builder/Dockerfile`, based on `rocker/r-ver:4`, adding Python with the
e-Babylab CDI dependencies (catsim, numpy, pandas, scipy). It copies `cdi_core.py` from the same e-Babylab commit,
so the builder and the server always share scoring code of the same version. The image is published alongside the
e-Babylab release.

Usage:

```sh
docker run --rm --env-file ~/.config/redivis/env -v "$PWD":/out \
  ghcr.io/<org>/ebabylab-cdi-builder:<version> --language Norwegian --form WS --measure production --test-length 25
```

Pipeline (the reference implementation is in the BabyLex optimisation repo, `codex/CH/python-sim/`):

1. **Export** from Wordbank via wordbankr/redivis (`export_wordbank.R`): word items only, the same response
   recoding as today, totals recomputed where NA.
2. **Split** the children 80/20, stratified by age × sex, with a fixed seed (`make_split.py`).
3. **Norms**, fitted on the training split: closed-form normal fits of full-CDI scores (zeros removed) per word ×
   age × sex × response, keeping cells with more than 5 children. Each age's means and SDs are smoothed by a
   polynomial over the words in **difficulty order** (proportion of children at that age producing/understanding
   the word, rounded to 2 dp, stable ties): linear if the age's MAD < 100, else cubic, floor 20
   (`generate_params_fast.R`, `ORDER=difficulty`).
4. **Global 2PL** with `mirt`, fitted on the training split.
5. **Simulate** the e-Babylab test (`cdi_core`) for `test_length` items on the training children. Fit the
   calibration per age × sex: `true ≈ α + β × mode`, by least squares. *(Design call:)* if a cell has fewer than
   20 training children, fit it on that age ± 1 month (same sex) and note this in `quality.csv`.
6. **Held-out check**: score the 20% held-out children with steps 3–5 and record r, RMSE and the age-only baseline
   per age × sex in `quality.csv`. Add warnings, e.g. r < .9 or RMSE not clearly below the age-only RMSE for any age.
7. **Final fit**: refit norms, IRT and calibration on **all** children for the shipped package (the check in step 6
   estimates their accuracy).
8. **Write** the package.

The builder logs progress and run time, and fails clearly if the Redivis token is missing or lacks scope (the
current error, `403 insufficient_scope … data.metadata`, is confusing).

### 4. e-Babylab changes

**Model.** Replace `Instrument`'s 14 `FilerFileField`s with:
- the package file;
- the parsed metadata fields (language, form, measure, test length, n_words, ages, Wordbank date, n_children,
  builder and scoring versions, data hash, quality summary, warnings);
- a uniqueness constraint on the package identity.

The package contents (norms, IRT, calibration) are parsed on upload and stored in a form that is fast to load at
scoring time. Whether that's a JSON field or per-row tables is the builder's call; scoring loads one instrument's
norms for one sex and age.

**Upload and validation (admin).** Upload one `.cdi.zip`. Validation checks:
- every word has IRT parameters and norms for every age × sex × response;
- the ages are contiguous, and the calibration covers the same ages and sexes;
- `scoring_version` equals the server's `SCORING_VERSION`;
- the package identity isn't already registered. If it is, show the existing instrument instead.

Show the quality summary and warnings on the instrument page and in the experiment's instrument dropdown, e.g.
"Norwegian WS production · Wordbank 2026-11 · 25 items · r .99 ⚠ 2 warnings".

**Versioning.** Instruments are never edited in place. A rebuild is a new instrument row. Experiments keep their
FK. Deleting an instrument that experiments use is blocked; it is currently `SET_NULL`, which silently breaks
running studies.

**Scoring.** `estimate_cdi()` uses `cdi_core` with the package's calibration. It stores the estimate, plus the mode
and a flag for out-of-range ages on `SubjectData` (or with the CDI results), so later re-scoring is possible.

**Matching the experiment** *(design call)*: the experiment's instrument dropdown only offers instruments whose
`measure` matches the experiment's assessment type (`COMP`/`PROD`).

**Test length.** The calibration is fitted for `instrument.test_length` items. If `Experiment.num_words` differs,
the admin warns, since the calibration no longer applies exactly. Whether it blocks instead is the open question
below.

**Docs and help text.** Replace the R-script instructions (`INSTRUMENT_HELP_TEXT`, and
`docs/source/user_guide/instrument-administration.md`) with the build-and-upload steps, including the Redivis
token setup. Remove `generateInstrumentFiles.r` from static files.

### 5. Testing

- **Golden cases:** port `check_reference.py`'s three Norwegian cases (word order + estimate) to pytest against
  `cdi_core`. Re-baseline the estimates deliberately when scoring changes, and record the change.
- **Builder:** unit tests for the norm smoothing (difficulty order, thresholds), calibration fit and package writer,
  on a small fixture (subset of Norwegian WS). One slow end-to-end test builds a package from that fixture.
- **Upload validation:** a valid package, each kind of invalid package, a duplicate and a version mismatch
  (parametrized).
- **Fixtures:** a small committed Norwegian WS package replaces the 14-file `real_instrument` fixture.

## Left to the builder

- Storage of parsed package contents (JSON field vs tables), and model/migration details.
- Exact CLI flags, logging format and image tag scheme.
- Admin layout for upload, quality summary and warnings.
- Thresholds for quality warnings (starting points: r < .9 per age, RMSE ≥ 0.8 × age-only RMSE).
- Fixture subset size.

## Open questions for the owner

1. **Existing instruments.** Servers already have 14-file instruments that running experiments use. Convert them,
   keep a read-only legacy path, or drop them as part of the revamp?
2. **Test-length mismatch.** Should a mismatch between `Experiment.num_words` and the package's `test_length` block
   saving, or only warn? Or should the builder fit calibrations for several lengths (e.g. 25 and 50) in one
   package?
3. **Late talkers.** Children with unusually small vocabularies for their age (e.g. 36-month-olds with < 300 words)
   are overestimated, because the "doesn't produce" norms are extrapolated where ≤ 5 children don't produce a word.
   Include a fix in v1 (pool adjacent ages for sparse cells), or ship v1 as is and handle it in a later builder
   version?
