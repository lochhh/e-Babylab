(target-experiment-administration)=
# Experiment Administration

The experiments a user has access to (i.e. has permission to change or delete) are shown in the Experiment Admin.

:::{figure} https://github.com/user-attachments/assets/9b130c55-4934-4cb7-a2e8-2c9fbaa341f1
:alt: Experiment Admin

Experiment Admin
:::

A normal user has access to experiments they own and those shared within the group(s) they belong to. On the other hand, a site administrator has access to all experiments on e-Babylab, and hence is shown the full list of experiments stored in the database.

Clicking on **Add experiment** redirects users to the setup page of a new experiment. In order to access an experiment webpage or to obtain the URL of an experiment (e.g., to be sent to participants), users can click on **Go to experiment** and the experiment will open in a new tab.

Clicking the **Download results** button allows users to download a `.zip` file containing the participant data and results as well as any media recordings of an experiment. The results from each participant are output to an `.xlsx` file with its name taking the form `participant number_experiment name_participation date_unique ID`. This file contains the following worksheets:

1. **Participant** — contains the participant form responses, aspect ratio and resolution of their screen, consent and CDI form responses.
2. **Trials** — contains the details of every trial (e.g., stimuli presented, start time, finish time), the response time and responses given (e.g., keys pressed, mouse click coordinates), as well as the file names of any media recordings taking the form `participant number_trial number_trial label_unique ID`. The `Trial Type` column gives the type of trial (Regular, Eye-tracking calibration or Attention getter) and the `Dwell (ms)` column gives the gaze dwell time on the trial's dwell target from the trial's start (empty when not applicable). Attention getter rows carry the trial number of the trial that triggered them, and `PAUSE` rows carry the trial that was on screen when the participant paused. An eye-tracking calibration repeated after resuming from the pause page carries the trial number of the trial that follows it, so its validation results apply to the trials from that number onwards. If the participant pauses again before that trial is completed, the calibration is repeated again under the same trial number; the latest one applies. When a trial number and label are recorded more than once like this, later media recordings get a numbered suffix (e.g., `_2`, `_3`) instead of replacing the earlier one. A recording whose file name ends in `_partial` (e.g., `3_trial2_look_<unique ID>_partial.webm`) belongs to a completed trial whose upload did not finish, for example because the participant ended the experiment while it was still uploading. It may be complete or cut short: compare its length with the trial's duration. If a participant left only a few minutes ago, their unfinished recordings may only appear in a later download.
3. **EyeTrackingData** _(optional)_ — contains the trial details (i.e., trial number, trial label, trial code, trial type, grid layout (nrows, ncols)), time t, gaze location (x,y), gaze area (row,col). Time t is in milliseconds from the trial's start, i.e., once its stimuli are shown (the trial's start time); gaze recorded while the stimuli were still loading has a negative t. Results recorded with versions before this change measure t from when gaze recording began, which was slightly before the trial's start.
4. **EyeTrackingValidation** _(optional)_ — contains the last 50 gaze locations (x,y) for each _calibration_ trial, trial details (i.e., trial number, trial label, trial code, target location (target_x,target_y)), accuracy, precision root mean square, precision standard deviation (x,y). See [Validation Measures](#validation-measures) for the definitions.

The options to **import** and **export** experiment setups are also provided and may be useful when a user wishes to share an experiment setup but not their participant data and results, or when a user needs to duplicate an experiment setup.

**Exporting** an experiment produces a `.zip` file containing the full experiment configuration together with all referenced media files (audio stimuli, visual stimuli, and loading image). If the experiment uses a CDI instrument, the instrument's package (`.cdi.zip`) is included as well.

**Importing** a `.zip` file recreates the experiment on the target e-Babylab instance. Media files are stored under `experiments/<experiment name>/` in the file manager if they do not already exist in the `experiments/` folder. If the same build of the CDI instrument is already on the target instance, it is reused. Otherwise the bundled package is added as a new instrument and calibrated in the background; this needs permission to add instruments, and the import stops with a message if you don't have it. The imported experiment uses the new instrument straight away, so participants can take the CDI while it calibrates; their estimates are filled in when calibration finishes. (Other experiments can only choose the instrument once it is ready.) If other builds of the same CDI (e.g. from different Wordbank data) are already on the server, a message names them, so you can switch the experiment to one of them deliberately. If an experiment with the same name already exists, the imported experiment is renamed with a `copy` suffix (e.g. `My Experiment copy`, `My Experiment copy 1`, etc.).

(target-validation-measures)=
## Validation Measures

**Accuracy**
: The mean Euclidean distance between gaze locations (x,y) and the centre position of the target (target_x,target_y).

**Precision RMS**
: The root mean square of the distance between successive gaze locations (x,y).

**Precision SD x and Precision SD y**
: The deviation from the mean location of all gaze locations (x,y) in the horizontal and vertical directions respectively.
