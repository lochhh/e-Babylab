(target-participant-data)=
# Participant Data and Result Administration

The Participant Data Admin shows the list of participants in all experiments a user has access to.

:::{figure} https://github.com/user-attachments/assets/a7c1a058-c760-41db-8087-e0a9db92d054
:alt: Participant Data Admin

Participant Data Admin
:::

Here, users can view a participant's data, which includes the information provided in the participant form, their screen resolution, participant number, UUID (automatically generated; to distinguish participants from different experiments having the same participant number), participation date, experiment participated in, list assigned, CDI scores (Babylex CDI estimate, CDI mode, theta-based CDI estimate and CDI IRT theta), CDI flags, CDI item responses, and trial results. Users can also remove all of a participant's data and results by deleting the participant.

:::{figure} https://github.com/user-attachments/assets/6ece5fc4-0f36-450d-b192-d6217b5b95df
:alt: Participant data view

Participant data view
:::

## CDI scores

A participant who takes the CDI gets four scores, computed from the same answers when they finish. The Babylex CDI estimate and CDI mode come from the Wordbank norms for the participant's age and sex. The theta-based CDI estimate and CDI IRT theta come from the instrument's item response theory (IRT) model.

- **Babylex CDI estimate**: the participant's estimated score on the full CDI, i.e. the number of words on the full form they would say (production) or understand (comprehension). It is between 0 and the number of words on the form. This is the score to use in analyses. It follows the BabyLex method ([Mayor & Mani, 2019](https://doi.org/10.3758/s13428-018-1146-0)). For each word, the instrument stores the full-CDI scores of Wordbank children of the participant's age and sex who said yes to it and of those who said no. Each answer makes some full-CDI scores more likely than others. The **CDI mode** (below) is the most likely score given all the answers. The estimate is the mode corrected by a calibration line fitted for the experiment's test length and the participant's age and sex (see [Calibration and quality](instrument-administration.md#calibration-and-quality)). It is empty while the instrument is calibrating (flag `pending_calibration`).
- **CDI mode**: the most likely full-CDI score before calibration. Short tests pull it away from the true score in a way that depends on the test length, which the calibration corrects, so don't compare modes across test lengths or use them in place of the estimate. It is kept so that estimates can be recomputed if the calibration changes.
- **Theta-based CDI estimate**: the full-CDI score (number of words) that the CDI IRT theta predicts. For every word on the form, the IRT model gives the probability that a child with this θ says yes to it, and the theta-based estimate is the sum of these probabilities. Like the Babylex estimate it is between 0 and the number of words on the form, but it comes from θ alone. It does not use the norms for the participant's age and sex or the calibration, and the instrument's quality check (see [Calibration and quality](instrument-administration.md#calibration-and-quality)) only covers the Babylex estimate. It shares θ's limitation with all-yes or all-no answers (below). Use it to compare with the Babylex estimate, not in its place.
- **CDI IRT theta**: the participant's ability (θ) on the instrument's IRT model, estimated from their answers in the order the words were asked. This is the score the adaptive test used to choose each next word ([Chai et al., 2020](https://doi.org/10.1044/2020_JSLHR-20-00361)). It is on the IRT model's scale, not a number of words. Higher means more words, and 0 is roughly the average Wordbank child the model was fitted on, across all ages. It does not take the participant's age or sex into account and does not depend on calibration, so it and the theta-based estimate are filled in even while the instrument is calibrating. When every answer is yes (or every answer is no), the answers only show that θ is above (or below) the words asked, so the value is a lower (or upper) bound rather than a precise score. Thetas are only comparable between participants who took the same instrument.

**CDI flags** lists anything to bear in mind:

- `nearest_age`: the instrument has no norms for the participant's age (it is outside the instrument's ages, or in a month the R script left out for too few Wordbank children), so the nearest age with norms was used, however far, both for scoring and calibration.
- `fallback`: the instrument has norms for the participant's age, but too few Wordbank children of this age and sex (fewer than 3, or all with the same test score) to fit a calibration at this test length, so the nearest age's calibration (or else the other sex's) was used.
- `small_cell`: the calibration for this test length, age and sex was fitted on this age and sex's own Wordbank children, but fewer than 20 of them.
- `pending_calibration`: the instrument was still calibrating, so the Babylex estimate is empty for now; it is filled in when calibration finishes.

In the participant report, each CDI answer's column is named `word [item id]` (e.g. `mamma [12]`), using the Wordbank item id, so items that share a word stay apart.
