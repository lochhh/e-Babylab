# CDI: designs, decisions and manual tests

All CDI planning in one place:

1. **Instrument packages and server-side calibration**: design (implemented).
2. **Instrument packages: decisions made while planning**: constraints and decisions from the implementation plan. The task-by-task steps were dropped once implemented; they are in git history (`5199232`). Where these differ from the code, the code is authoritative (e.g. the `age_out_of_range` flag became `nearest_age`).
3. **Word labels and estimation docs**: design (approved, not yet implemented).
4. **Manual test plan**.

## CDI Instrument Package and Server-Side Calibration — Design

Status: approved (2026-11-27); implemented

### Why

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

### Goals

1. **One package file per instrument**, with explicit keys and provenance, replacing the 14 CSVs.
2. **One R script** that the researcher runs with language, form and measure, producing the
   package with corrected norms. It is based on the fast generator (closed-form fits, difficulty order).
3. **One upload**: e-Babylab validates the package and registers a **public, versioned** instrument. Re-uploading
   the same build reuses the existing instrument.
4. **Calibration on the server**: on upload, e-Babylab simulates *its own* adaptive test on the packaged Wordbank
   answers and fits the calibration for **every test length from 5 to 50**, plus a held-out quality check.
5. **Scoring** uses the calibration for the experiment's test length, clamps the estimate to 0–N, and handles ages
   outside the norms.

### Non-goals

- A maintained catalogue, hosted packages or scheduled rebuilds (rejected to keep maintenance low).
- R, `mirt` or Redivis on the server.
- Instruments from non-Wordbank data. The format allows them later, but the script only reads Wordbank.
- Changing item selection or the θ estimator. With corrected norms, ML vs WLE makes no practical difference
  (held-out r within ±.006).
- The browser port of the CAT. Its reference cases should be regenerated from the new scoring once this lands.
- Fixing late-talker overestimation (see Decisions); v1 documents it as a known limitation.
- Migrating existing 14-file instruments (see Decisions).
- A Docker image for the builder script. Researchers need R, as they do today. Add one later if researchers ask.

### Anti-goals (failure even if it works)

- **A study's scoring changes part-way through.** An experiment keeps the instrument version it started with. A new
  build is a new instrument, never an in-place replacement.
- **Scoring with a calibration fitted for different code or a different test length.**
- **Silent low quality.** Poor held-out results (e.g. WG at 8–10 months) must be visible where researchers choose
  an instrument.
- **A larger e-Babylab image, or researchers needing Docker.**

### Constraints

- **Researchers run the script locally**, as today, with R. Wordbank access needs their own Redivis API
  token with data read scopes. wordbankr already requires this for the current script.
- **Script run time** on a 16-core laptop: about 10–11 min for the largest instrument (Norwegian WS: 9,225 children ×
  731 words). The 2PL fit runs twice (all children, training split) and dominates. WG takes a few minutes.
- **Server calibration cost**: one 50-item simulation per child, plus one on the training split. That's about
  10–12 CPU-minutes for Norwegian WS (about 3 min on 4 cores), done once per instrument and shared by everyone.
- **Instruments are public** (`Instrument` has no group scoping; `Experiment.instrument` is a nullable FK).
- **e-Babylab conventions** (`.claude/CLAUDE.md`): test-driven development; pytest runs in the dev container; use
  the Norwegian WS fixture data for CDI tests.

### Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | Pre-built packages in the repo or image | Grows the image; needs a maintainer to rebuild | Rejected |
| A′ | Pre-built for all Wordbank instruments, hosted externally | Catalogue, hosting and rebuilds to maintain | Rejected: maintenance |
| B | Built entirely on the server | R, `mirt`, a Redivis token and minutes of waiting on the server | Rejected |
| D | Researcher runs a Docker image that also calibrates | Exact, but requires Docker (admin rights, licences) and ties packages to a scoring version | Superseded by D′ |
| **D′** | **Researcher runs an R script; server calibrates on upload** | Researchers need only R, as today. The server always calibrates with its own scoring code, can recalibrate stored instruments after a scoring change, and supports any test length. Cost: a background worker and a few CPU-minutes per instrument | **Chosen** |

### Design

#### 1. Package format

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

#### 2. Builder script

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

#### 3. Shared CAT and scoring module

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
asked or the estimate they produce. The reference-run tests (§6) record the revision they were baselined with, so a
change that moves an estimate fails the tests until the baseline and the revision are updated together. The live test
views and the calibration job both use this module, so calibration always matches scoring.

Deliberate scoring changes:
- **`norm.logpdf` instead of `log(norm.pdf(...))`**: avoids −inf in the tails, and can move the mode in extreme
  cases.
- **Calibration replaces `bmin`/`slope`.**
- **Clamp to 0–N.**
- **Ages outside the instrument's range** are scored with the nearest age, and the result is flagged. Today this
  raises a `KeyError`.

#### 4. Calibration job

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

#### 5. e-Babylab model and admin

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

**Scoring.** `estimate_cdi()` uses `cdi.cat` with the calibration for (`num_words`, sex, age). It stores three
scores and the flags on `SubjectData`: the calibrated (Babylex) estimate, the IRT theta, and the full-CDI score that theta
predicts (the sum of each word's 2PL probability of a yes), so researchers can compare the two methods. Re-scoring
recomputes everything from the stored answers. If the instrument has no calibration for the current `METHOD_REVISION`
(just uploaded, imported or recalibrating), theta and its estimate are stored, the Babylex estimate left empty and a
`pending_calibration` flag set; the calibration job re-scores those participants when it finishes.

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
- `docs/source/user_guide/participant-data.md` and the participant report: list the new stored fields (theta,
  theta-based estimate, `nearest_age` flag) next to the CDI estimate.
- `docs/source/user_guide/video-tutorials.md`: note that the CDI set-up video shows the old 14-file flow.

**Release notes** collect the behaviour changes:
- existing 14-file instruments are removed, and experiments using them need an instrument chosen again
  (Decision 1);
- `Experiment.assess_type` is removed; the measure comes from the instrument;
- CDI estimates change for new studies: corrected norms, calibration per test length, and clamping to 0–N;
- old experiment exports import without their instrument;
- a background worker service is added to both compose files.

#### 6. Testing

- **Reference runs:** run `cdi.cat` on 10–20 real children from the small committed package (below), answering each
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

### Left to the builder

- Model/migration details. *(Decided:* the package zip stays as a stored file, parsed once per process since
  instruments never change; only calibration and quality results get tables.*)*
- Retry policy, and how the dropdown shows `calibrating`/`failed`.
- Admin layout for upload, quality and warnings.
- Exact R script arguments and logging.
- Fixture subset size.

### Decisions

1. **Existing 14-file instruments are dropped** in the revamp. The migration removes the old `Instrument` fields and
   rows. Experiments that pointed at them keep their data (`CdiResult`, stored estimates) but have no instrument
   until one is chosen again. The release notes must say this, and admins should re-add the instruments they use
   before upgrading running studies.
2. **Late talkers are a later fix.** v1 ships without it. Planned for a later script version: for sparse "doesn't
   produce" cells (≤ 5 children), pool adjacent ages (and/or sexes) instead of extrapolating the smoothing curve.
   This is also expected to help WG at 8–10 months, where the sparse side is the children who *do* know a word.
   Because the server keeps the answers, a new script version just means re-uploading a package; nothing else
   changes.

## Instrument packages: decisions made while planning

### Global Constraints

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

### Decisions made while planning (not in the spec)

- **Storage:** `Instrument.package` (`FileField`, `upload_to="instruments/"`) keeps the zip; parsed contents are cached
  per process by `(pk, package.name)`. Tables only for calibration (`InstrumentCalibration`) and quality
  (`InstrumentQuality`). No word/norm/child tables.
- **Scoring before calibration is ready** (user decision): the CDI always runs; if the instrument has no calibration
  for the current `METHOD_REVISION`, theta and its estimate are stored, the Babylex estimate left `None`, and the flag `pending_calibration`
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

### Review Focus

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

## CDI word labels: check and fix the words parents see; document how estimation differs from the papers

### Intent

Instrument packages take each word's label from Wordbank. Labels can need fixing before a study:

- **Repeated words.** When two Wordbank items share a word, the R script adds Wordbank's English category code in
  brackets, e.g. `vil (games_routines)`, `hjem (places)` and `den (pronouns)` on Norwegian WS.
- **Wordbank's own English qualifiers.** Examples are `fisk (animal)`, `vann (not beverage)` and `ikke (amount)`.
- **Lab wording.** For example, Nina's Norwegian WG list used in v1 (`fisk (dyr)`, `et vann`, `ikke ("denne, ikke den")`).

Researchers should be able to see every word parents will be shown, and fix the ones they need to, without
rebuilding a package. Researchers typically fix a handful of words they spot; they don't arrive with a full list.

Separately, the instrument docs should say how e-Babylab's CDI estimation differs from the published method
(Mayor & Mani, 2019; Chai et al., 2020), so researchers can describe it in their methods sections.

### Goals

- The instrument page lists its words (`word_id` and the label), marking repeated words.
- An experiment can override the label of any word of its instrument. The test, the stored answers and the reports
  use the override. Scoring is unchanged (it uses `word_id`).
- The experiment page shows the full list of words parents will see, with overridden ones marked.
- Overrides travel with experiment export and import.
- A new section in `docs/source/user_guide/instrument-administration.md` lists the differences from the papers.

### Non-goals

- Editing an instrument's labels, or the package. Instruments stay immutable and shared.
- A labels input to the R script. Researchers don't have full lists ready.
- Detecting Wordbank's English qualifiers automatically. The list is how researchers find them.
- Bulk upload or download of labels.

### Anti-goals

- **One group's wording reaching another group's studies.** Instruments are public and shared across groups.
- **A label change altering scores.** Scoring, calibration and the stored `word_id` never depend on labels.
- **Losing what parents saw.** Each answer's `CdiResult.given_label` keeps recording the label actually shown.

### Approaches considered

1. **Check on the instrument page, fix per experiment (chosen).** Instruments stay immutable. Overrides are scoped to
   a study, so they respect group boundaries and travel with the experiment. The cost is that a lab with several
   studies sets its wording in each (exporting and importing an experiment carries it).
2. **Editable labels on the instrument.** Simplest to build, but an edit changes what parents see in every group's
   experiments using that instrument, including running studies. Rejected.
3. **A new instrument per label set** (with `words.csv` in the package identity). Clean versioning, but each copy
   repeats a calibration that labels don't affect, and the instrument list fills with near-duplicates. Rejected.
4. **An optional labels file for the R script.** Dropped: researchers don't have full word lists ready.

### Design

#### Data

New model `CdiWordLabel`:

| Field | Type |
|---|---|
| `experiment` | FK to `Experiment`, `on_delete=CASCADE` |
| `word_id` | `IntegerField`, Wordbank item id |
| `label` | `CharField(max_length=255)`, the same limit as `CdiResult.given_label` |

It has `unique_together = (experiment, word_id)`, and is ordered by `word_id`.

Effective labels come from one helper in `experiments/cdi/`:

```python
def word_labels(experiment, package) -> tuple[str, ...]:
    """The label of each package word, in package word order, with the experiment's overrides applied."""
```

`run.py` uses it everywhere it now uses `package.words`: the session word list, `_render_item`, and re-rendering
after an answer changes. Nothing else in scoring changes.

#### Instrument page

A collapsed fieldset "Words (N)" (closed by default, N = number of words) with a bordered table, built with the existing
`_table` helper: `Word id`, `Word`, and a marker column. Instruments have hundreds of words, so the table sits in a
scrollable box (about 400px high, `overflow-y: auto`) with a header row that stays at the top while scrolling
(`position: sticky`). A word is marked "repeated" when another label of the instrument has the same
text before ` (`. This detects the script's category suffixes in any language. A one-line note above the table says:

> These are the words as packaged. Experiments can change how a word is shown under Word labels.

#### Experiment page ("CDI administration")

- **Word labels:** an inline of `CdiWordLabel` rows. Each row has a word chooser and a label. The chooser shows
  `word_id – package label`, from the experiment's instrument. An autocomplete or select is left to the builder, as
  long as it can find a word by its label. When no instrument is chosen, the inline is hidden or says to choose an
  instrument first.
- **Words parents will see (N):** a read-only table of every word with its effective label, collapsed by default and
  in the same scrollable box with a sticky header as on the instrument page. Overridden rows show the package label
  as well, e.g. `vil (games_routines) → vil`, and the number of overrides is shown in the heading (e.g. "3 changed").
- **Word labels** (the inline above) is collapsible too: open when the experiment has overrides, closed when it
  has none. It only holds changed words, so it stays short.

The inline avoids a full editable table, which with 731 words plus the rest of the experiment form would exceed
Django's `DATA_UPLOAD_MAX_NUMBER_FIELDS` (1,000, not overridden in `config/settings`).

Validation:
- the `word_id` must belong to the experiment's instrument;
- the label is stripped and must not be blank (deleting the row restores the package label);
- one row per word.

#### Changing instrument, export, import

- **Changing the experiment's instrument:** overrides for `word_id`s the new instrument lacks are deleted on save,
  and the admin shows a message listing them. Overrides for shared ids stay. Rebuilds of the same CDI keep their
  Wordbank ids.
- **Export:** `export_to_zip` serialises the experiment's `CdiWordLabel` rows alongside questions and consent
  questions.
- **Import:** rows are recreated for the new experiment. Rows whose `word_id` isn't in the imported experiment's
  instrument are skipped, with a message; this also covers an import where no instrument could be matched. Old
  exports without labels import as before.
- **Copying an experiment** is done by export and import (there's no copy action), so overrides are copied too.

#### Editing during a study

Allowed. Participants after the change see the new label. Each `CdiResult.given_label` records the label shown, so
reports stay accurate. Scores are unaffected.

#### Docs

**`instrument-administration.md`:**
- A short "Words" paragraph: the instrument page lists the words. Experiments change labels under _Word labels_.
  Repeated words carry Wordbank's English category in brackets. Wordbank's own definitions may contain English
  qualifiers.
- A new section, **"How e-Babylab's estimates differ from the published method"**. This is the content (wording left
  to the builder, in the doc's plain style):

  | | Mayor & Mani (2019) | Chai et al. (2020) | e-Babylab |
  |---|---|---|---|
  | Words asked | random | adaptive: 2PL IRT (`mirt`), maximum information (`mirtCAT`) | adaptive, as Chai et al.: one global 2PL model per instrument (`mirt`); first item has the highest peak information |
  | Ability estimate | none | weighted likelihood (WLE, Warm 1989) | maximum likelihood (catsim), starting at θ = −5; while all answers are the same, Dodd's heuristic moves θ toward the item difficulties. With corrected norms ML and WLE differ by at most .006 in r (Norwegian WS simulations) |
  | Per-word norms | normal fit to each word's histogram of full-CDI scores (age × sex) | normal fit by maximum likelihood, smoothed by a polynomial (linear if the age's MAD < 100, else cubic) | the same, with closed-form normal fits (identical maximum), cells with more than 5 children, smoothing over words in difficulty order as in the original code, and a floor of 20 on smoothed means and SDs |
  | Score | mode of the product of the word distributions, rescaled `N(m − min)/(max − min)`, where min/max are the modes for a virtual child answering every word on the form no/yes | mode of the summed log densities, linearly rescaled to the full range | mode of the summed log densities (`norm.logpdf`), then a calibration line `α + β × mode` fitted per test length, age and sex on simulated tests of the Wordbank children, clamped to 0–N |
  | Scores reported | the rescaled mode | the rescaled mode | the calibrated estimate, plus θ and the full-CDI score θ predicts (sum of each word's 2PL probability of a yes; not calibrated), for comparison |
  | Accuracy checked on | the same Wordbank children (real-data simulations) | the same | 20% of children held out from all fitting, against an age-and-sex-mean baseline (shown on the instrument page) |
  | Ages outside the norms | not covered | not covered | scored with the nearest age with norms, flagged `nearest_age` |
  | Changing an answer | – | – | allowed; the next word is chosen again from the corrected answers |

  It ends with a note: instruments built for e-Babylab v1 (the 14-file instruments) were smoothed in CDI list order,
  not difficulty order, and their `bmin`/`slope` rescaling ignored test length, so v1 estimates are less accurate.
  Rebuilt packages fix both.
- **`participant-data.md`:** the CDI answers' labels are the labels shown, including overrides.
- **`experiment-setup.md`** (CDI Administration): one line pointing to _Word labels_.

### Verification

- **Unit:** `word_labels` applies overrides and keeps package order; the "repeated" marker on the fixture's 9
  repeated labels, and a non-repeated label with brackets isn't marked.
- **Run flow (integration):** with an override, the item page shows the override, `CdiResult.given_label` stores it,
  and the estimate is identical to the same run without overrides. Changing an answer re-renders with the override.
- **Admin:** both word tables render inside the scrollable box with the fieldset collapsed by default; an override
  saves; a blank label, a `word_id` not in the instrument, and a duplicate word are rejected
  (parametrized); switching instrument drops overrides for missing ids with a message; the instrument page shows the
  words table.
- **Export/import:** round trip keeps overrides; import to an instrument lacking an id skips it with a message; an
  old export without labels imports (parametrized).
- **Docs:** `make html` builds without warnings for the edited pages.

### Left to the builder

- The word chooser widget (Grappelli autocomplete or a plain select), as long as words can be found by label.
- The exact wording of the docs section, in the doc's plain style.
- The migration name and admin layout details.

## CDI instrument packages: manual test plan

Package for most checks: `tests/data/norwegian-ws-production-package/norwegian-ws-production-2026-11-29-fixture.cdi.zip`
(Norwegian WS production, ages 22–24 months, 240 children). Calibrating it for 10 items takes seconds;
a full Wordbank package takes minutes.

### Setup

- [x] `docker compose -f docker-compose.dev.yml up -d`, then `exec web python manage.py migrate`.
  **Expect:** the `worker` service is running (`docker compose -f docker-compose.dev.yml ps`).
- [x] On a database copied from `main` that has old 14-file instruments, run `migrate`.
  **Expect:** the old instruments are gone, and experiments that used them still exist with no instrument.

### Admin: instruments (as superuser)

- [x] Open **Instruments → Add**. **Expect:** steps for the Redivis token, R script and upload. The R script link downloads `build_cdi_instrument.R`.
- [x] Upload a file that isn't a package (any `.zip` or `.txt`). **Expect:** a form error: "not a valid .cdi.zip package" for a `.txt`, or the missing files for a `.zip`; no instrument is added.
- [x] Upload the fixture with longest calibrated test 10. **Expect:** status _calibrating_. After a refresh: _ready_, method revision 1, ages 22–24, 731 words.
- [x] Open the instrument. **Expect:**
  - the **Held-out quality** table has a grid, with rows for 10 items at each age plus "all", and a "RMSE of age-and-sex mean" column;
  - **Calibration cells with few children** is a table, or "None.".
- [x] Upload the same fixture again. **Expect:** a message linking to the existing instrument; the instrument count is unchanged.
- [x] On the instrument page, set the longest test to 6. **Expect:** error "can't be lowered". Set it to 800. **Expect:** error "at most 731".
- [x] Set it to 20. **Expect:** _calibrating_, then _ready_. The quality table gains rows for 20 items.
- [x] On the Instrument list, select a ready, unchanged instrument and run **Recalibrate**. **Expect:** warning "Skipped, nothing changed since the last calibration".
- [x] Run `docker compose -f docker-compose.dev.yml stop worker`, then raise the longest test to 25. **Expect:** stays _calibrating_, and _Progress_ (list and instrument page) says "Queued at …, waiting for a worker." Start the worker. **Expect:** it picks the run up and the instrument becomes _ready_.
- [x] While a full Wordbank instrument calibrates, refresh the Instrument list. **Expect:** _Progress_ counts up ("1,200 of 6,000 children simulated (updated …)"), updated about every 10 seconds. Run **Recalibrate** on it. **Expect:** warning "Still calibrating, left running", and nothing is queued.
- [x] Kill the worker mid-run (`docker compose -f docker-compose.dev.yml kill worker`) and wait 5 minutes. **Expect:** _Progress_ says "⚠️ The worker stopped responding at …". Start the worker and run **Recalibrate**. **Expect:** queued, then _ready_.
- [x] Open **Instrument calibration runs** (under Background tasks on the dashboard). **Expect:**
  - one row per run, with the instrument as a link, the status and the times;
  - opening a run shows its details (a traceback if it failed);
  - there is no "Task Results" entry, and Experiments doesn't list calibration runs.
- [x] Log in as a staff user who has no instrument permissions. **Expect:** no Add Instrument page (403), and no Instrument calibration runs.

### Admin: experiment setup

- [x] Open an experiment's **CDI administration** section. **Expect:**
  - the instrument dropdown lists only _ready_ instruments (plus the experiment's current one);
  - there is no add (+), change (pencil) or delete (×) icon next to it, only the view (eye) icon.
- [x] Choose the fixture instrument with 4 words, then with 30 words (above the longest calibrated test). **Expect:** an error each time, giving the allowed range 5 to the longest calibrated test.
- [x] Choose an instrument but have no age or no sex question. **Expect:** an error saying both are needed.
- [x] Add age (range 22–24 months) and sex questions, with 10 words. **Expect:** saves. The help text explains ⚠️ and nearest-age scoring.
- [x] Find an instrument with a quality warning or flagged cell at some length, and set the experiment to that length. **Expect:** the instrument shows as "⚠️ Norwegian WS production · Wordbank …" in the dropdown.

### Running an experiment

- [x] Run as a participant: 23 months old, first sex option. **Expect:**
  - CDI words appear one at a time, and none repeats;
  - after 10 answers you go on to the experiment (or the end page).
- [x] In the admin, open that participant. **Expect:** the Babylex and theta-based CDI estimates are between 0 and 731, the CDI IRT theta is filled in, and the CDI flags are empty or only `small_cell`/`fallback`.
- [x] Run a participant whose age is outside 22–24 months (widen the age range temporarily). **Expect:** an estimate with the `nearest_age` flag.
- [x] Answer a word, press the browser's Back button, change that answer and submit. **Expect:**
  - the next word is chosen again from the changed answer (it can differ from the one you'd reached), and nothing is stored for the word you'd reached;
  - in the admin, the participant has one answer per word, and the earlier word's is the changed one;
  - the test still ends after the set number of distinct words.
- [x] After the last word, press Back, change an answer and submit. **Expect:** you go on to the experiment or end page again, and the CDI scores are recomputed with the changed answer.
- [x] Pending calibration:
  1. stop the worker;
  2. raise the instrument's longest test to 30 and set the experiment to 30 words;
  3. run a participant. **Expect:** an empty estimate with flag `pending_calibration`;
  4. start the worker. **Expect:** after calibration, the participant has an estimate and the flag is gone.
- [x] Download the experiment's results. **Expect:**
  - "Babylex CDI estimate", "Theta-based CDI estimate", "CDI IRT theta" and "CDI flags" columns;
  - the instrument shown as "Norwegian WS production · Wordbank YYYY-MM-DD";
  - word columns named "word [item id]", with duplicate words labelled by category.

### Import / export

- [x] Export an experiment that uses the instrument. **Expect:** the zip holds `instrument/<package>.cdi.zip`, and `experiment.json` has `instrument_package`.
- [x] Import it on the same server. **Expect:** an "… copy" experiment that uses the same instrument; no new instrument is added.
- [x] Import it on a server without that instrument, as a user allowed to add instruments. **Expect:**
  - the instrument is added and calibrating, and the imported experiment uses it;
  - other experiments can only choose it once it's ready.
- [x] Do the same as a user without the add-instrument permission. **Expect:** the import stops with "you don't have permission to add instruments", and nothing is created.
- [x] Import an export whose test length is above the matched instrument's longest test. **Expect:**
  - with permission: a message that the calibration is being extended;
  - without permission: a message to ask someone to extend it.
- [x] Import when another build of the same CDI (different Wordbank data) is on the server. **Expect:** a warning naming the other build.

### R script (optional; needs a Redivis token)

- [x] `Rscript build_cdi_instrument.R Norwegian WS production` (built the 2026-11-29 package the test fixture is cut from). **Expect:**
  - logs naming the words and ages it left out, and repeated words;
  - a `norwegian-ws-production-<date>.cdi.zip` that uploads and reaches _ready_.

## Word labels: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> Remove this section once the work is merged.

**Goal:** Researchers can see every word of an instrument, override how any word is shown in their experiment, and
read how e-Babylab's CDI estimation differs from the published method.

**Architecture:** A `CdiWordLabel` model (experiment, `word_id`, label) holds per-experiment overrides. A pure helper
`experiments/cdi/labels.py` applies them over the package's words. `cdi/run.py` shows those labels instead of
`package.words`. The admin gets collapsed, scrollable read-only word tables (instrument page; experiment page) and a
`CdiWordLabel` inline on the experiment. Export and import carry the overrides. Docs explain labels and the
differences from the papers.

**Tech Stack:** Django 6 admin with Grappelli; pytest with pytest-django; Sphinx/MyST docs.

**Spec:** "CDI word labels" section above, in `.claude/plans/cdi.md`.

### Global Constraints

- Tests run in the dev container: `docker compose -f docker-compose.dev.yml exec web uv run pytest /usr/src/tests/<path>`.
  Full suite: `… uv run pytest /usr/src/tests`.
- TDD; parametrize scenarios; reuse `tests/conftest.py` fixtures (`cdi_instrument`, `cdi_subject_factory`,
  `experiment_factory`, `admin_client`, `package_variant`). `cdi_instrument` is session-scoped: never change it, only
  create `CdiWordLabel` rows (function-scoped DB rows roll back).
- Public functions: type hints and Google docstrings (Args/Returns).
- `experiments/cdi/labels.py` imports nothing from Django models at module level (pure helpers take plain values).
- Scoring never reads labels. `METHOD_REVISION` and `reference_runs.json` stay unchanged.
- Word table box: `max-height: 400px; overflow-y: auto`; header cells `position: sticky; top: 0; background: #fff`.
- Collapsed fieldsets use Grappelli classes `("grp-collapse grp-closed",)`.
- Commits: verb-first summary, optional bullets on why, no `feat:` prefix, no Co-Authored-By line.

### Review Focus

1. **Two overrides giving two words the same label** (e.g. both `fisk` copies relabelled `fisk`). The form field is
   named `word_{label}`, so each page must still submit and store the right `word_id`. Test: Task 2
   `test_override_shared_by_two_words_stores_each_word_id`.
2. **An override with characters that are special in HTML or field names** (`<b>`, quotes, `&`). It must be escaped
   in every table and still round-trip through the item form. Test: Task 2 `test_override_with_special_characters`;
   Task 3 tables assert escaping.
3. **An experiment whose instrument is removed** (set to empty) while it has overrides. Overrides are dropped with a
   message, and the page still renders. Test: Task 4 `test_clearing_instrument_drops_overrides`.
4. **A participant mid-test when an override is added.** Their next page uses the new label, and earlier answers keep
   the label they were shown. Test: Task 2 `test_override_added_mid_test_applies_to_later_words`.
5. **Importing an experiment whose instrument couldn't be matched.** All overrides are skipped with one message, and
   the import succeeds. Test: Task 5 `test_import_without_instrument_skips_overrides`.

### File Structure

- `src/experiments/models.py`: `CdiWordLabel`.
- `src/experiments/migrations/0024_cdiwordlabel.py`: generated.
- `src/experiments/cdi/labels.py`: `word_labels`, `apply_overrides`, `repeated_words`.
- `src/experiments/cdi/run.py`: use effective labels.
- `src/experiments/admin.py`: `scrolling_table`, the words fieldset on `InstrumentAdmin`, `CdiWordLabelInline`, and
  the words fieldset on `ExperimentAdmin` with clean-up on save.
- `src/experiments/import_export.py`: export and import `CdiWordLabel` rows.
- `docs/source/user_guide/instrument-administration.md`, `experiment-setup.md`, `participant-data.md`.
- Tests: `tests/test_unit/test_cdi_labels.py` (new), `tests/test_unit/test_cdi.py`, `tests/test_unit/test_admin.py`,
  `tests/test_integration/test_import_export.py`.

---

### Task 1: Model and label helpers

**Files:** Create `src/experiments/cdi/labels.py`, `tests/test_unit/test_cdi_labels.py`; modify
`src/experiments/models.py`; generate the migration.

**Interfaces (produces):**
- `class CdiWordLabel(models.Model)`, with fields:
  - `experiment = ForeignKey(Experiment, on_delete=CASCADE, related_name="cdi_word_labels")`;
  - `word_id = IntegerField("Wordbank item id")`;
  - `label = CharField("label shown", max_length=255)`;
  - `Meta: unique_together = [("experiment", "word_id")]; ordering = ["word_id"]`.

  `__str__` returns `f"{word_id}: {label}"`.
- `apply_overrides(word_ids: Sequence[int], words: Sequence[str], overrides: Mapping[int, str]) -> tuple[str, ...]`:
  the package words in order, each replaced by its override if any. Ids not in `word_ids` are ignored.
- `word_labels(experiment, package) -> tuple[str, ...]`: `apply_overrides(package.word_ids, package.words,
  dict(experiment.cdi_word_labels.values_list("word_id", "label")))`. Its import of the model is local, inside the
  function.
- `repeated_words(words: Sequence[str]) -> frozenset[int]`: indices of words whose text before the first `" ("`
  (stripped) is shared with another word that also has a `" ("` suffix. Words without a suffix are never marked.

- [ ] **Step 1: Write the failing tests** in `tests/test_unit/test_cdi_labels.py`:

```python
@pytest.mark.parametrize("overrides, expected", [
    ({}, ("a", "b (x)", "b (y)")),
    ({20: "b"}, ("a", "b", "b (y)")),
    ({99: "z"}, ("a", "b (x)", "b (y)")),   # unknown id ignored
])
def test_apply_overrides(overrides, expected):
    assert apply_overrides([10, 20, 30], ["a", "b (x)", "b (y)"], overrides) == expected

@pytest.mark.parametrize("words, expected", [
    (["a", "b (x)", "b (y)"], {1, 2}),
    (["fisk (animal)", "vann (beverage)"], set()),         # bracketed but not repeated
    (["(meite)mark", "(leke)bamse"], set()),               # brackets not a " (" suffix
    (["det (pronouns)", "det (quantifiers)", "det"], {0, 1}),
])
def test_repeated_words(words, expected): assert repeated_words(words) == frozenset(expected)

def test_repeated_words_on_fixture(fixture_package_bytes):
    words = read_package(fixture_package_bytes).words
    assert repeated_words(words) == frozenset()   # fixture predates category suffixes

@pytest.mark.django_db
def test_word_labels_applies_experiment_overrides(cdi_instrument, experiment_factory):
    experiment = experiment_factory(instrument=cdi_instrument)
    package = cdi_package.load(cdi_instrument)
    CdiWordLabel.objects.create(experiment=experiment, word_id=package.word_ids[3], label="new")
    labels = word_labels(experiment, package)
    assert labels[3] == "new" and labels[:3] == package.words[:3] and len(labels) == package.n_words

@pytest.mark.django_db
def test_one_override_per_word(cdi_instrument, experiment_factory):
    experiment = experiment_factory(instrument=cdi_instrument)
    CdiWordLabel.objects.create(experiment=experiment, word_id=1, label="a")
    with pytest.raises(IntegrityError):
        CdiWordLabel.objects.create(experiment=experiment, word_id=1, label="b")
```

  Check `experiment_factory`'s signature in `tests/conftest.py`. If it doesn't take `instrument`, set it after
  creation.
- [ ] **Step 2:** Run `… pytest /usr/src/tests/test_unit/test_cdi_labels.py`. Expect an ImportError.
- [ ] **Step 3:** Add the model and the helpers. Run `docker compose -f docker-compose.dev.yml exec web uv run python
  manage.py makemigrations experiments -n cdiwordlabel`.
- [ ] **Step 4:** Run the file again. Expect PASS. Then run `… pytest /usr/src/tests/test_integration/test_migrations.py`.
  Expect PASS.
- [ ] **Step 5:** Commit with the message `Store per-experiment CDI word label overrides`.

### Task 2: The CDI test shows the experiment's labels

**Files:** Modify `src/experiments/cdi/run.py`. Test: `tests/test_unit/test_cdi.py`.

**Interfaces:**
- Consumes `word_labels` (Task 1).
- `_render_item(request, experiment, subject_data, package, labels, item, data=None)`: the form gets
  `word=labels[item]`.
- In `cdi_run`, `cdi_submit` and `cdi_generate_next_item`, compute `labels = word_labels(experiment, package)` once,
  and use `labels[...]` wherever `package.words[...]` is used now (the session word list, the form,
  `given_label`, re-selection after a correction).
  - In `cdi_submit`, the answered word's label is the one in the session word list at `position`:
    `request.session[_SK_WORDS][position]`, i.e. what that page showed. A mid-test override then can't break the
    submitted field name.

- [ ] **Step 1: Write the failing tests**, reusing `_start`, `_answer` and `_answer_page`. Use a helper
  `_override(subject, item, label)` that creates a `CdiWordLabel` for `package.word_ids[item]` on
  `subject.experiment`.

```python
def test_override_is_shown_and_stored(client, cdi_subject_factory, cdi_instrument):
    # override the first item's word "→ new"; page shows "new"; answering stores given_label "new"
    # and word_id unchanged
@pytest.mark.parametrize("label", ["<b>&\"x\"", "ord med mellomrom"])
def test_override_with_special_characters(client, cdi_subject_factory, cdi_instrument, label):
    # page escapes it (b"&lt;b&gt;" in content for the first); answering stores it exactly
def test_estimate_unchanged_by_overrides(client, cdi_subject_factory, cdi_instrument):
    # two subjects, same 6 answers from package.cohort.answers[0]; one experiment overrides every asked word;
    # both SubjectData end with the same cdi_estimate, cdi_irt_theta and cdi_theta_estimate
def test_override_shared_by_two_words_stores_each_word_id(client, cdi_subject_factory, cdi_instrument):
    # override the first two asked words (run once to learn them) both to "same"; answer both;
    # CdiResult rows have the two distinct word_ids, both given_label "same"
def test_override_added_mid_test_applies_to_later_words(client, cdi_subject_factory, cdi_instrument):
    # answer item 1; add override for the item now pending; next render shows it;
    # first CdiResult keeps its original label
def test_correction_rerenders_with_override(client, cdi_subject_factory, cdi_instrument):
    # as test_going_back_corrects_the_earlier_word, with the re-chosen word overridden: response shows override,
    # session words[1] == override
```

- [ ] **Step 2:** Run `… pytest /usr/src/tests/test_unit/test_cdi.py`. Expect the new tests to FAIL: pages show
  package words.
- [ ] **Step 3:** Change `run.py` as described above.
- [ ] **Step 4:** Run `… pytest /usr/src/tests/test_unit/test_cdi.py /usr/src/tests/test_integration/test_estimate_cdi.py`.
  Expect every test to PASS, the old ones included.
- [ ] **Step 5:** Commit with the message `Show an experiment's CDI word labels in the test`.

### Task 3: Words table on the instrument page

**Files:** Modify `src/experiments/admin.py`. Test: `tests/test_unit/test_admin.py` (`TestInstrumentAdmin`).

**Interfaces (produces):**
- Module-level `scrolling_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> SafeString`. It renders
  the bordered table with the same cell style as `InstrumentAdmin._table`, inside
  `<div class="cdi-words" style="max-height: 400px; overflow-y: auto">`, with sticky header cells. Every value is
  escaped through `format_html`.
- On `InstrumentAdmin`:
  - a read-only `words_table(obj)` showing columns `Word id`, `Word` and `` (marker "repeated" for
    `repeated_words`), preceded by the note "These are the words as packaged. Experiments can change how a word is
    shown under Word labels.";
  - `get_fieldsets` appends `(f"Words ({package.n_words})", {"classes": ("grp-collapse grp-closed",), "fields":
    ("words_table",)})` for an existing object, and `get_readonly_fields` includes `words_table`;
  - if the package can't be loaded (a failed upload), the fieldset title is "Words" and the field shows "-".

- [ ] **Step 1: Write the failing tests**

```python
def test_instrument_page_lists_words_collapsed(self, admin_client, cdi_instrument):
    # GET change page: contains 'Words (731)', the fieldset has grp-closed, 'class="cdi-words"', 'max-height: 400px',
    # 'position: sticky', and a known word/id pair from the package (first word)
@pytest.mark.parametrize("words, marked", [(["a", "b (x)", "b (y)"], [False, True, True]), (["a", "c"], [False, False])])
def test_words_table_marks_repeated_words(self, admin_site, words, marked):
    # call InstrumentAdmin.words_table on an object whose package loader is patched to return words;
    # count "repeated" cells per row
def test_scrolling_table_escapes():
    assert "&lt;b&gt;" in scrolling_table(["Word"], [["<b>"]])
```

- [ ] **Step 2:** Run `… pytest /usr/src/tests/test_unit/test_admin.py -k "Instrument or scrolling"`. Expect FAIL.
- [ ] **Step 3:** Implement as described above.
- [ ] **Step 4:** Run the same command. Expect PASS.
- [ ] **Step 5:** Commit with the message `List an instrument's words on its page`.

### Task 4: Word labels on the experiment page

**Files:** Modify `src/experiments/admin.py`. Test: `tests/test_unit/test_admin.py` (a new `TestExperimentWordLabels`
class, using `admin_client` and real POSTs to the change view).

**Interfaces (produces):**
- `CdiWordLabelInline(admin.TabularInline)`:
  - `model = CdiWordLabel`, `extra = 0`, `fields = ("word_id", "label")`, `verbose_name_plural = "Word labels"`.
  - `get_formset(request, obj=None, **kw)` replaces the form's `word_id` field with
    `forms.TypedChoiceField(coerce=int, choices=[(id, f"{label} ({id})") ...])` over the instrument's package words
    in package order. Labels come first so a select's type-ahead finds words by label.
  - The form's `clean_label` strips the value and rejects blank: "Enter a label, or delete the row to show the word
    as packaged."
  - Duplicates are rejected by the formset's unique check.
- `ExperimentAdmin`:
  - `get_inline_instances` adds `CdiWordLabelInline` only when `obj` exists and has an instrument. It sets the
    instance's `classes`/`inline_classes` to open (`("grp-collapse grp-open",)`) when the experiment has overrides,
    otherwise closed.
  - `get_fieldsets` appends, after "CDI administration" and only when `obj.instrument` is set, a fieldset titled
    `f"Words parents will see ({n_words}, {n_changed} changed)"` with `("grp-collapse grp-closed",)` and the
    read-only field `cdi_words`.
  - Use Grappelli's placeholder fieldset so the inline sits next to it: `("Word labels", {"classes":
    ("placeholder cdi_word_labels-group",), "fields": ()})`.
  - `cdi_words(obj)` is a `scrolling_table` with columns `Word id`, `Word shown`, `As packaged` (filled only for
    overridden words).
  - `save_related(request, form, formsets, change)`: after `super()`, delete overrides whose `word_id` isn't in the
    current instrument's package (all of them if there's no instrument). If any were deleted, call
    `messages.warning`: "Removed word labels for words not in <instrument>: <id: label, …>."

- [ ] **Step 1: Write the failing tests**

```python
def test_inline_hidden_without_instrument(...)            # change page of experiment without instrument: no "Word labels" inline
def test_override_saves(...)                              # POST inline row (word_id, "nytt ord") -> one CdiWordLabel
@pytest.mark.parametrize("word_id, label, error", [
    (VALID, "   ", "Enter a label"),
    (999999, "x", "Select a valid choice"),
])
def test_invalid_override_rejected(..., word_id, label, error)
def test_duplicate_word_rejected(...)                     # two rows same word_id -> form error, nothing saved
def test_words_parents_will_see_shows_overrides(...)      # heading "Words parents will see (731, 1 changed)"; the overridden row
                                                          # shows the new label and the packaged one;
                                                          # grp-closed and class="cdi-words"
@pytest.mark.parametrize("has_overrides, cls", [(True, "grp-open"), (False, "grp-closed")])
def test_inline_open_only_with_overrides(...)
def test_saving_drops_overrides_for_missing_words(...)   # override with a word_id not in the package (created via ORM);
                                                          # save the change form unchanged -> row deleted, warning lists it
def test_clearing_instrument_drops_overrides(...)         # POST instrument="" -> all overrides deleted, warning, 302
```

  Build the POST data from the change page's form (management-form fields for every inline), as existing
  `test_admin.py` POST tests do. Check for a helper there before writing one.
- [ ] **Step 2:** Run `… pytest /usr/src/tests/test_unit/test_admin.py -k WordLabels`. Expect FAIL.
- [ ] **Step 3:** Implement as described above.
- [ ] **Step 4:** Run `… pytest /usr/src/tests/test_unit/test_admin.py`. Expect the whole file to PASS.
- [ ] **Step 5:** Commit with the message `Let experiments override how CDI words are shown`.

### Task 5: Export and import overrides

**Files:** Modify `src/experiments/import_export.py`. Test: `tests/test_integration/test_import_export.py`.

**Interfaces:**
- Export: `json_data["cdiwordlabels"] = serialize("json", CdiWordLabel.objects.filter(experiment=experiment_id))`.
- Import (after the experiment exists):
  - for each row in `raw.get("cdiwordlabels", [])`, remap `experiment`, clear the id, and save if its `word_id` is in
    the imported experiment's instrument package;
  - otherwise skip it and collect a warning: "Skipped word labels for words not in the instrument: …". With no
    instrument, the warning is "Skipped N word labels: the experiment has no CDI instrument."
  - Exports without the key import unchanged.

- [ ] **Step 1: Write the failing tests**

```python
def test_round_trip_keeps_word_labels(...)          # export experiment with 2 overrides on cdi_instrument; import; new experiment has both
def test_import_skips_labels_for_missing_words(...) # edit experiment.json: add a row with word_id 999999 -> skipped, warning returned
def test_import_without_instrument_skips_overrides(...)  # remove instrument_package + instrument from json -> 0 rows, one warning
def test_import_old_export_without_labels(...)      # delete "cdiwordlabels" key -> imports, no warning about labels
```

- [ ] **Step 2:** Run `… pytest /usr/src/tests/test_integration/test_import_export.py`. Expect FAIL.
- [ ] **Step 3:** Implement as described above.
- [ ] **Step 4:** Run the same file. Expect PASS.
- [ ] **Step 5:** Commit with the message `Carry CDI word labels through experiment export and import`.

### Task 6: Docs

**Files:** `docs/source/user_guide/instrument-administration.md`, `experiment-setup.md`, `participant-data.md`.

- [ ] **Step 1:** `instrument-administration.md`:
  - Add a "Words" paragraph after "Adding an Instrument": the instrument page lists the words (collapsed). Repeated
    words carry Wordbank's English category code in brackets, and Wordbank's definitions may contain English
    qualifiers. Experiments change labels under _Word labels_; scores don't change.
  - Add a section "How e-Babylab's estimates differ from the published method" with the spec's table and its closing
    note on v1 instruments (list-order smoothing, `bmin`/`slope` ignoring test length). Cite Mayor & Mani (2019) and
    Chai et al. (2020) with the DOIs already used at the top of the page.
- [ ] **Step 2:** `experiment-setup.md` (CDI Administration): one paragraph on _Word labels_ and _Words parents will
  see_. `participant-data.md`: the CDI answer labels are the labels shown, including overrides.
- [ ] **Step 3:** Build the docs: `cd docs && make html`. Expect no new warnings for these pages. If Sphinx isn't
  installed locally, run it the way the repo's docs workflow does (check `.github/workflows`).
- [ ] **Step 4:** Commit with the message `Document CDI word labels and how estimation differs from the papers`.

### Task 7: Full check

- [ ] **Step 1:** Run the full suite: `docker compose -f docker-compose.dev.yml exec web uv run pytest /usr/src/tests`.
  Expect all tests to pass.
- [ ] **Step 2:** Manual check in the dev admin (`http://localhost:8080/admin/`):
  - the instrument page shows "Words (731)", collapsed, scrolling with a sticky header;
  - on an experiment, add two overrides; "Words parents will see" shows them;
  - run the experiment and see the override on the item page;
  - the participant's report shows the override as the item label.
- [ ] **Step 3:** Add the manual checks above to section 4 ("Manual test plan") under a "Word labels" heading, and
  commit with the message `Add word label checks to the CDI manual test plan`.
