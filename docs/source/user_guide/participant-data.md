(target-participant-data)=
# Participant Data and Result Administration

The Participant Data Admin shows the list of participants in all experiments a user has access to.

:::{figure} https://github.com/user-attachments/assets/a7c1a058-c760-41db-8087-e0a9db92d054
:alt: Participant Data Admin

Participant Data Admin
:::

Here, users can view a participant's data, which includes the information provided in the participant form, their screen resolution, participant number, UUID (automatically generated; to distinguish participants from different experiments having the same participant number), participation date, experiment participated in, list assigned, CDI estimate, CDI mode, CDI flags, CDI item responses, and trial results. Users can also remove all of a participant's data and results by deleting the participant.

:::{figure} https://github.com/user-attachments/assets/6ece5fc4-0f36-450d-b192-d6217b5b95df
:alt: Participant data view

Participant data view
:::

The **CDI estimate** is the participant's estimated full-CDI score (number of words). The **CDI mode** is the raw score the adaptive test produced before calibration, kept so that estimates can be recomputed. **CDI flags** lists anything to bear in mind:

- `nearest_age`: the instrument has no norms for the participant's age (it is outside the instrument's ages, or in a month the R script left out for too few Wordbank children), so the nearest age with norms was used, however far, both for scoring and calibration.
- `fallback`: the instrument has norms for the participant's age, but too few Wordbank children of this age and sex (fewer than 3, or all with the same test score) to fit a calibration at this test length, so the nearest age's calibration (or else the other sex's) was used.
- `small_cell`: the calibration for this test length, age and sex was fitted on this age and sex's own Wordbank children, but fewer than 20 of them.
- `pending_calibration`: the instrument was still calibrating, so the estimate is empty for now; it is filled in when calibration finishes.

In the participant report, each CDI answer's column is named `word [item id]` (e.g. `mamma [12]`), using the Wordbank item id, so items that share a word stay apart.
