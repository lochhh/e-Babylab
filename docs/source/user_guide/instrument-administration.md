(target-instrument-administration)=
# Instrument Administration

e-Babylab provides the option to administer adaptive, short-form versions of the MacArthur–Bates Communicative Development Inventories (CDIs) as a part of each experiment. CDIs (termed _Instruments_ in e-Babylab) are administered via item response theory and CDI estimates are computed based on prior CDI data (retrieved from [Wordbank](http://wordbank.stanford.edu/)) from children with matching key demographics ([Chai et al., 2020](https://doi.org/10.1044/2020_JSLHR-20-00361); [Mayor & Mani, 2019](https://doi.org/10.3758/s13428-018-1146-0)).

Instruments are shared by everyone on an e-Babylab server. Only users with permission to add instruments can upload one.

## Adding an Instrument

An Instrument is a single package file (`.cdi.zip`) built from Wordbank data by an R script. To add one:

1. **Get a Redivis API token.** The R script downloads Wordbank data with [wordbankr](https://langcog.github.io/wordbankr/), which requires a [Redivis](https://redivis.com) API token: sign up for a free Redivis account, then create a token with data read scopes (`data.metadata` and `data`) in your Redivis workspace settings, and set it as the environment variable `REDIVIS_API_TOKEN` (for example, add `REDIVIS_API_TOKEN=...` to your `~/.Renviron` file).
2. **Run the R script.** Download the R script linked on the Add Instrument page. Set `LANGUAGE` (Wordbank's language name, e.g. `English (American)`), `FORM` (`WS` or `WG`) and `MEASURE` (`production`, or `comprehension` for WG) at the top of the script, or pass them as arguments:

   ```bash
   Rscript build_cdi_instrument.R "English (American)" WS production
   ```

   The script installs the R packages it needs, downloads the data and writes a file such as `english-american-ws-production-2026-11-27.cdi.zip`. Small instruments take a few minutes; the largest (e.g. English (American) WS) can take 15 minutes or more, depending on the computer. Words that every child (or no child) knows, and months with too few children to fit, are left out; the script lists them. If no month has enough children, the script stops with an error and writes no package.

   :::{dropdown} Running the script with Docker (no R installation needed)
   :color: success
   :icon: light-bulb

   If you don't have R but have [Docker](https://www.docker.com/products/docker-desktop/), you can run the script in a container. Start Docker, then save your token in `~/.config/redivis/env`, replacing `your-token` with your token:

   ```bash
   mkdir -p ~/.config/redivis
   echo "REDIVIS_API_TOKEN=your-token" > ~/.config/redivis/env
   ```

   Then from the folder you saved the script to, run:

   ```bash
   docker run --rm --env-file ~/.config/redivis/env -v "$PWD":/out -w /out \
     rocker/r-ver:4 Rscript build_cdi_instrument.R "English (American)" WS production
   ```

   What each part of the command does:

   - `--rm` deletes the container when the script finishes.
   - `--env-file ~/.config/redivis/env` passes your Redivis token to the script.
   - `-v "$PWD":/out` makes your current folder available inside the container as `/out`, and `-w /out` runs the script there, so the package is written to your current folder.
   - `rocker/r-ver:4` is the container image, a standard R 4 installation; Docker downloads it on the first run.
   - `Rscript build_cdi_instrument.R "English (American)" WS production` runs the script, as in step 2.

   Each run installs the R packages again, which adds several minutes. To keep them between runs, add `-v rlib:/usr/local/lib/R/site-library` after `--rm`.
   :::
3. **Upload the package** on the Add Instrument page. You can also choose the longest test length to calibrate (default 50 items).
4. **Wait for "ready".** e-Babylab checks the package, then calibrates the instrument in the background, which takes a few minutes. Its status shows _calibrating_, then _ready_ (or _failed_, with the reason; see [If calibration fails](#if-calibration-fails)). Only ready instruments can be chosen for an experiment.

Uploading a package that is already on the server shows the existing instrument instead of adding a copy. A package built from newer Wordbank data is a new instrument; experiments keep the instrument they were set up with.

## Calibration and quality

When an instrument is added, e-Babylab runs its own adaptive test on the Wordbank children in the package and fits how the test's raw score relates to each child's full-CDI score, separately for every test length, age and sex. It also checks the result on children held out from the fit, comparing it with a baseline that ignores the test, the _age-and-sex mean_: guessing each child's score as the mean score of the training children of the same age and sex.

The instrument page shows this check by age for 5, 10, 25, 50, 75 and 100 items (up to the longest calibrated test), one collapsible section per length whose summary gives the all-ages results and the ages with warnings. The _Full table: every test length, by sex_ link below them shows every length, also by sex. For each age it gives the number of held-out children, the correlation (r) and the error (RMSE, in words) of the estimates, and the RMSE of the age-and-sex mean. An age is marked ⚠️ when:

- r is below .9;
- the RMSE is at least 80% of the age-and-sex mean's, i.e. the test adds little over knowing the child's age and sex; or
- one of its calibration cells has fewer than 20 children or borrows the nearest age's calibration. These cells are listed under _Calibration cells with few children_.

When an experiment is saved, e-Babylab warns about any such ages within the experiment's age range at its test length.

**Test length.** An experiment can use any test length from 5 items up to the instrument's longest calibrated test (50 items unless chosen otherwise at upload). To use a longer test, increase the instrument's longest calibrated test on its page; e-Babylab recalibrates it in the background. The longest calibrated test can only be raised, not lowered: shorter tests are always calibrated, and lowering it would take lengths away from experiments that use them.

**Recalibrate.** The _Recalibrate_ action on the Instrument list re-runs the calibration, but only when something has changed: the last run failed, a longer test length was requested, or an e-Babylab update changed how the adaptive test picks words or computes estimates (each such update raises a method revision number, shown on the instrument page). After such an update, instruments are recalibrated automatically. Participants who finish the CDI while an instrument is calibrating get their Babylex CDI estimate once calibration finishes; their theta-based scores are filled in straight away.

**Ages.** The instrument page shows the youngest and oldest age the instrument has norms for. Participants of other ages, however far outside, are scored with the nearest age that has norms and flagged `nearest_age`, so keep the age question's range in the experiment within the instrument's ages (a narrower range, even a single month, is fine).

## If calibration fails

The instrument's status shows _failed_ and its page shows the error. Superusers can see the full traceback under _Background tasks_ › _Instrument calibration runs_.

- **The worker stopped** (e.g. the server restarted, or ran out of memory). While an instrument calibrates, its _Progress_ shows how many Wordbank children have been simulated, or that it is queued and waiting for a worker. If the worker stops sending updates for 5 minutes, _Progress_ says the worker stopped responding. Check that the `worker` service is running, then select the instrument on the Instrument list and run _Recalibrate_. _Recalibrate_ also restarts a calibration still waiting for a worker, but leaves one that a worker is running.
- **Extending to a longer test failed.** The instrument stays _ready_ for the lengths it was already calibrated for, and its error says what went wrong. Fix the cause and raise the length again.
- **Anything else.** Rebuild the package with the R script linked on the Add Instrument page and upload it again. If it still fails, report the error and traceback to the e-Babylab maintainers.

**Known limitation.** Estimates for late talkers (children who know far fewer words than others their age) tend to be too high, because few Wordbank children of that age answer "no" to the easier words. This is planned to improve in a later version of the R script.
