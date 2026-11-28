"""Data models for the experiments application."""

import os
import random
import uuid
from typing import ClassVar

from colorfield.fields import ColorField
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.dispatch import receiver
from django.utils.safestring import mark_safe
from filer.fields.file import FilerFileField
from filer.fields.image import FilerImageField
from tinymce import models as tinymce_models

from .cdi import cat
from .gaze import Cell
from .template_defaults import (
    browser_check_page_content,
    cdi_page_content,
    consent_fail_page_content,
    demographic_data_page_content,
    error_page_content,
    experiment_page_content,
    information_page_content,
    introduction_page_content,
    microphone_check_page_content,
    pause_page_content,
    thank_you_abort_page_content,
    thank_you_page_content,
    webcam_check_page_content,
)


def _validate_file_extension(filer_file, allowed_extensions, field_name, errors):
    """Add a ValidationError entry if filer_file extension is not in allowed_extensions.

    allowed_extensions: set of lowercase dot-prefixed strings, e.g. {".csv"}.
    """
    if filer_file:
        ext = os.path.splitext(filer_file.original_filename.lower())[1]
        if ext not in allowed_extensions:
            errors[field_name] = (
                f"File type '{ext or '(none)'}' not allowed. "
                f"Supported: {', '.join(sorted(allowed_extensions))}"
            )


class Instrument(models.Model):
    """A CDI instrument: one uploaded package (``.cdi.zip``) and its calibration.

    Instruments are never edited in place: a new build of the same CDI is a new row.
    """

    CALIBRATING = "calibrating"
    READY = "ready"
    FAILED = "failed"
    STATUSES = ((CALIBRATING, "calibrating"), (READY, "ready"), (FAILED, "failed"))
    MEASURES = (("production", "production"), ("comprehension", "comprehension"))

    instr_name = models.CharField("instrument name", max_length=200)
    package = models.FileField(upload_to="instruments/", blank=True)
    language = models.CharField(max_length=100, blank=True)
    form = models.CharField(max_length=2, blank=True)
    measure = models.CharField(max_length=13, choices=MEASURES, blank=True)
    n_words = models.PositiveIntegerField("words", null=True, blank=True)
    age_min = models.PositiveSmallIntegerField("youngest age", null=True, blank=True)
    age_max = models.PositiveSmallIntegerField("oldest age", null=True, blank=True)
    wordbank_retrieved = models.DateField(
        "Wordbank data retrieved", null=True, blank=True
    )
    n_children = models.PositiveIntegerField("Wordbank children", null=True, blank=True)
    script_version = models.CharField(max_length=20, blank=True)
    data_hash = models.CharField(max_length=64, blank=True)
    split_seed = models.IntegerField(null=True, blank=True)
    max_length = models.PositiveSmallIntegerField(
        "longest calibrated test", null=True, blank=True
    )
    status = models.CharField(max_length=11, choices=STATUSES, default=CALIBRATING)
    error = models.TextField(blank=True)
    method_revision = models.PositiveIntegerField(
        "calibrated with method revision", null=True, blank=True
    )
    words_list = FilerFileField(
        null=True,
        blank=False,
        related_name="instrument_words_list",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    irt_params = FilerFileField(
        verbose_name="IRT parameters",
        null=True,
        blank=False,
        related_name="instrument_irt_params",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_lm_np_mean = FilerFileField(
        verbose_name="NP: M (female)",
        null=True,
        blank=False,
        related_name="instrument_f_lm_np_mean",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_lm_np_sd = FilerFileField(
        verbose_name="NP: SD (female)",
        null=True,
        blank=False,
        related_name="instrument_f_lm_np_sd",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_lm_p_mean = FilerFileField(
        verbose_name="P: M (female)",
        null=True,
        blank=False,
        related_name="instrument_f_lm_p_mean",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_lm_p_sd = FilerFileField(
        verbose_name="P: SD (female)",
        null=True,
        blank=False,
        related_name="instrument_f_lm_p_sd",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_bmin = FilerFileField(
        verbose_name="BMin (female)",
        null=True,
        blank=False,
        related_name="instrument_f_bmin",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    f_slope = FilerFileField(
        verbose_name="Slope (female)",
        null=True,
        blank=False,
        related_name="instrument_f_slope",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_lm_np_mean = FilerFileField(
        verbose_name="NP: M (male)",
        null=True,
        blank=False,
        related_name="instrument_m_lm_np_mean",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_lm_np_sd = FilerFileField(
        verbose_name="NP: SD (male)",
        null=True,
        blank=False,
        related_name="instrument_m_lm_np_sd",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_lm_p_mean = FilerFileField(
        verbose_name="P: M (male)",
        null=True,
        blank=False,
        related_name="instrument_m_lm_p_mean",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_lm_p_sd = FilerFileField(
        verbose_name="P: SD (male)",
        null=True,
        blank=False,
        related_name="instrument_m_lm_p_sd",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_bmin = FilerFileField(
        verbose_name="BMin (male)",
        null=True,
        blank=False,
        related_name="instrument_m_bmin",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )
    m_slope = FilerFileField(
        verbose_name="Slope (male)",
        null=True,
        blank=False,
        related_name="instrument_m_slope",
        on_delete=models.SET_NULL,
        help_text="Only .csv files are supported.",
    )

    _CSV_FILE_FIELDS: ClassVar[list[str]] = [
        "words_list",
        "irt_params",
        "f_lm_np_mean",
        "f_lm_np_sd",
        "f_lm_p_mean",
        "f_lm_p_sd",
        "f_bmin",
        "f_slope",
        "m_lm_np_mean",
        "m_lm_np_sd",
        "m_lm_p_mean",
        "m_lm_p_sd",
        "m_bmin",
        "m_slope",
    ]

    def clean(self):
        """Validate that all file fields reference .csv files."""
        errors = {}
        for field_name in self._CSV_FILE_FIELDS:
            _validate_file_extension(
                getattr(self, field_name), {".csv"}, field_name, errors
            )
        if errors:
            raise ValidationError(errors)

    class Meta:
        """One row per build of an instrument."""

        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["language", "form", "measure", "data_hash", "script_version"],
                condition=~Q(data_hash=""),
                name="unique_instrument_build",
            )
        ]

    def __str__(self):
        """Return e.g. "Norwegian WS production · Wordbank 2026-11"."""
        if not self.data_hash:
            return self.instr_name
        return (
            f"{self.language} {self.form} {self.measure}"
            f" · Wordbank {self.wordbank_retrieved:%Y-%m}"
        )

    def needs_calibration(self, max_length: int | None = None) -> bool:
        """Whether re-running the calibration would change anything.

        Args:
            max_length: A requested longest test length, if extending.

        Returns:
            True if the last run failed, the stored calibration is from another method
            revision, or ``max_length`` exceeds the calibrated length; False while a
            calibration is running.

        """
        if self.status == self.CALIBRATING:
            return False
        return (
            self.status == self.FAILED
            or self.method_revision != cat.METHOD_REVISION
            or (max_length or 0) > (self.max_length or 0)
        )

    def warned_lengths(self) -> set[int]:
        """Test lengths with a quality warning or a flagged calibration cell."""
        quality = self.instrumentquality_set.filter(warning=True)
        flagged = self.instrumentcalibration_set.exclude(flags="")
        return set(quality.values_list("length", flat=True)) | set(
            flagged.values_list("length", flat=True)
        )


class InstrumentCalibration(models.Model):
    """The calibration line for one instrument, test length, sex and age."""

    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE)
    length = models.PositiveSmallIntegerField()
    sex = models.CharField(max_length=6)
    age = models.PositiveSmallIntegerField()
    alpha = models.FloatField()
    beta = models.FloatField()
    n = models.PositiveIntegerField()
    flags = models.CharField(max_length=50, blank=True)

    class Meta:
        """One line per cell."""

        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["instrument", "length", "sex", "age"],
                name="unique_calibration_cell",
            )
        ]


class InstrumentQuality(models.Model):
    """Held-out accuracy for one test length; ``sex``/``age`` None means pooled."""

    instrument = models.ForeignKey(Instrument, on_delete=models.CASCADE)
    length = models.PositiveSmallIntegerField()
    sex = models.CharField(max_length=6, null=True, blank=True)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    n = models.PositiveIntegerField()
    r = models.FloatField(null=True, blank=True)
    rmse = models.FloatField()
    age_only_rmse = models.FloatField()
    warning = models.BooleanField(default=False)


class Experiment(models.Model):
    """The first and outermost layer of an experiment.

    This is where the general settings are defined.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    exp_name = models.CharField("experiment name", max_length=200)
    created_on = models.DateTimeField("date created", auto_now_add=True)
    PRIVATE = "OWN"
    MEMBERSONLY = "GRP"
    PUBLIC = "PUB"

    SHARING_OPTIONS = (
        (PRIVATE, "Only me"),
        (MEMBERSONLY, "Group members only"),
        (PUBLIC, "Everyone"),
    )
    sharing_option = models.CharField(
        "sharing options", max_length=3, choices=SHARING_OPTIONS, default=PRIVATE
    )
    sharing_groups = models.ManyToManyField(Group, blank=True)
    LEASTPLAYED = "LPF"
    SEQUENTIAL = "SEQ"
    RANDOM = "RAN"

    LIST_SELECTION_STRATEGIES = (
        (LEASTPLAYED, "Least played"),
        (SEQUENTIAL, "Sequential"),
        (RANDOM, "Random"),
    )
    list_selection_strategy = models.CharField(
        "list selection strategy",
        max_length=3,
        choices=LIST_SELECTION_STRATEGIES,
        default=LEASTPLAYED,
    )
    include_pause_page = models.BooleanField(
        default=True,
        help_text=(
            "When global timeout is encountered / exit button is pressed,"
            " go to pause page instead of ending experiment immediately."
        ),
    )
    loading_image = FilerImageField(
        null=True,
        blank=True,
        related_name="experiment_loading_image",
        on_delete=models.SET_NULL,
        help_text=(
            "Shown at the end of the experiment,"
            " if media recordings are still being uploaded."
        ),
    )
    show_gaze_estimations = models.BooleanField(
        default=False,
        help_text=(
            "Display webgazer estimations during experiment (for debugging purposes)."
        ),
    )
    ALL = "ALL"
    EYE = "EYE"
    VIDEO = "VID"
    AUDIO = "AUD"
    NONE = "NON"

    RECORDING_OPTIONS = (
        (NONE, "Key/Click responses only"),
        (AUDIO, "Audio + key/click responses"),
        (VIDEO, "Video + key/click responses"),
        (EYE, "Eye-tracking + key/click responses"),
        (ALL, "Eye-tracking + video + key/click responses"),
    )
    recording_option = models.CharField(
        max_length=3, choices=RECORDING_OPTIONS, default=NONE
    )
    general_onset = models.IntegerField(
        "wait to enable key/click response (ms)", default=0
    )

    # Templates
    information_page_tpl = tinymce_models.HTMLField(
        "welcome page template", default=information_page_content
    )
    browser_check_page_tpl = tinymce_models.HTMLField(
        "browser check page template", default=browser_check_page_content
    )
    introduction_page_tpl = tinymce_models.HTMLField(
        "consent form template", default=introduction_page_content
    )
    consent_fail_page_tpl = tinymce_models.HTMLField(
        "consent failed page template", default=consent_fail_page_content
    )
    demographic_data_page_tpl = tinymce_models.HTMLField(
        "demographic data page template", default=demographic_data_page_content
    )
    cdi_page_tpl = tinymce_models.HTMLField(
        "CDI page template", default=cdi_page_content
    )
    webcam_check_page_tpl = tinymce_models.HTMLField(
        "webcam check page template (ignore if not applicable)",
        default=webcam_check_page_content,
    )
    microphone_check_page_tpl = tinymce_models.HTMLField(
        "microphone check page template (ignore if not applicable)",
        default=microphone_check_page_content,
    )
    experiment_page_tpl = tinymce_models.HTMLField(
        "experiment page template", default=experiment_page_content
    )
    pause_page_tpl = tinymce_models.HTMLField(
        "pause page template", default=pause_page_content
    )
    thank_you_page_tpl = tinymce_models.HTMLField(
        "standard end page template", default=thank_you_page_content
    )
    thank_you_abort_page_tpl = tinymce_models.HTMLField(
        "end page after discontinuation template", default=thank_you_abort_page_content
    )
    error_page_tpl = tinymce_models.HTMLField(
        "error page template", default=error_page_content
    )

    # CDI
    instrument = models.ForeignKey(
        Instrument, on_delete=models.PROTECT, null=True, blank=True
    )
    COMP = "COMP"
    PROD = "PROD"

    ASSESSMENT_TYPES = (
        (COMP, "Comprehension"),
        (PROD, "Production"),
    )
    assess_type = models.CharField(
        "assessment type", max_length=4, choices=ASSESSMENT_TYPES, default=COMP
    )
    num_words = models.IntegerField("vocabulary checklist length", default=25)
    typical_dev = models.BooleanField(
        "for typically-developing children",
        default=True,
        help_text=(
            "Uncheck this box if experiment involves non-typically developing children."
        ),
    )

    def __str__(self):
        """Return the experiment name."""
        return self.exp_name

    def subject_questions(self):
        """Return a Queryset of all questions in the participant data form."""
        return Question.objects.filter(experiment=self.pk).order_by("position")

    def consent_questions(self):
        """Return a Queryset of all questions in the consent form."""
        return ConsentQuestion.objects.filter(experiment=self.pk).order_by("position")

    def get_list_item(self):
        """Select a ListItem according to the experiment's list selection strategy."""
        li_all = ListItem.objects.filter(experiment=self.pk).filter(exclude_list=False)

        if not li_all.exists():
            return None

        # get a flattened list of all ListItem ID's
        li_all_id = list(li_all.order_by("id").values_list("id", flat=True))

        if self.list_selection_strategy == "LPF":  # least played list
            li_count = {}
            # for each list item, count subject data
            for li in li_all:
                li_count[li.pk] = SubjectData.objects.filter(listitem=li.pk).count()
            lowest_li = min(li_count, key=li_count.get)
            return ListItem.objects.get(
                pk=lowest_li
            )  # returns listitem with lowest count
        elif self.list_selection_strategy == "SEQ":  # select list in a sequential order
            # get newest subject with non-null list item
            subject = (
                SubjectData.objects.filter(experiment=self.pk)
                .exclude(listitem__isnull=True)
                .order_by("-participant_id")
                .first()
            )
            if subject:
                index = li_all_id.index(subject.listitem.id) + 1
                if index < len(li_all_id):
                    return ListItem.objects.get(
                        pk=li_all_id[index]
                    )  # get subsequent list
            return li_all.order_by("id").first()  # return list with lowest id
        else:  # randomly select listitem
            return ListItem.objects.get(pk=random.choice(li_all_id))


class ListItem(models.Model):
    """The second layer of an experiment that allows for variations of an experiment.

    An experiment is made up of at least one list.
    """

    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE)
    list_name = models.CharField(max_length=20)
    global_timeout = models.IntegerField("global timeout (ms)", default=300000)
    exclude_list = models.BooleanField("do not include this list", default=False)

    def __str__(self):
        """Return the list name."""
        return self.list_name


class OuterBlockItem(models.Model):
    """The third layer of an experiment.

    The outer block has a fixed order and will hence be presented according to the
    position number.
    Each list is made up of at least one outer block.
    """

    listitem = models.ForeignKey(ListItem, on_delete=models.CASCADE)
    outer_block_name = models.CharField(max_length=20)
    position = models.PositiveSmallIntegerField("Position", null=True)
    randomise_inner_blocks = models.BooleanField(default=False)

    class Meta:
        """Orders outer blocks by position."""

        ordering = ["position"]

    def __str__(self):
        """Return the outer block name."""
        return self.outer_block_name


class BlockItem(models.Model):
    """The fourth layer of an experiment and can be seen as the inner block.

    The order of (inner) blocks can either be fixed or randomised, depending on the
    outer block settings.
    Each (inner) block is made up of at least one trial.
    """

    outerblockitem = models.ForeignKey(OuterBlockItem, on_delete=models.CASCADE)
    label = models.CharField(max_length=20)
    comment = models.TextField(blank=True, null=True)
    background_colour = ColorField(default="#FFFFFF")
    randomise_trials = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField("Position", null=True)

    class Meta:
        """Orders inner blocks by position."""

        ordering = ["position"]

    def __str__(self):
        """Return the block label."""
        return self.label


def visual_folder(instance, filename):
    """Return upload path for visual stimuli files."""
    return "/".join(
        [
            "uploads",
            instance.blockitem.listitem.experiment.exp_name,
            instance.blockitem.listitem.list_name,
            "visual",
            filename,
        ]
    )


def audio_folder(instance, filename):
    """Return upload path for audio stimuli files."""
    return "/".join(
        [
            "uploads",
            instance.blockitem.listitem.experiment.exp_name,
            instance.blockitem.listitem.list_name,
            "audio",
            filename,
        ]
    )


def default_calibration_points():
    """Return default eye-tracking calibration points as percentage coordinates."""
    return [
        [50, 50],
        [50, 12],
        [12, 12],
        [12, 50],
        [12, 88],
        [50, 88],
        [88, 88],
        [88, 50],
        [88, 12],
    ]


class TrialItem(models.Model):
    """The fifth and innermost layer of an experiment.

    The order of trials can either be fixed or randomised, depending on the (inner)
    block settings.
    """

    NO = "NO"
    YES = "YES"

    USER_INPUT_OPTIONS = (
        (NO, "Do not require user input"),
        (YES, "Require user input"),
    )

    REGULAR = "REG"
    CALIBRATION = "CAL"
    ATTENTION_GETTER = "AG"
    TRIAL_TYPE_OPTIONS = (
        (REGULAR, "Regular"),
        (CALIBRATION, "Eye-tracking calibration"),
        (ATTENTION_GETTER, "Attention getter"),
    )
    ANY = "ANY"
    CELL = "CELL"

    DWELL_TARGET_OPTIONS = (
        (ANY, "Anywhere on screen"),
        (CELL, "Specific grid cell"),
    )

    blockitem = models.ForeignKey(BlockItem, on_delete=models.CASCADE)
    label = models.CharField(max_length=20)
    code = models.CharField(max_length=20)
    visual_onset = models.IntegerField("visual onset (ms)", default=0)
    audio_onset = models.IntegerField("audio onset (ms)", default=0)
    audio_file = FilerFileField(
        null=True,
        blank=True,
        related_name="trial_audio_file",
        on_delete=models.SET_NULL,
    )
    visual_file = FilerFileField(
        null=True,
        blank=False,
        related_name="trial_visual_file",
        on_delete=models.SET_NULL,
    )
    user_input = models.CharField(max_length=3, choices=USER_INPUT_OPTIONS, default=NO)
    response_keys = models.CharField(
        "response key(s)",
        max_length=200,
        blank=True,
        null=True,
        help_text=(
            "Provide a comma-separated list if multiple response keys are allowed "
            "(e.g., click, up, down, left, right, a, b)."
        ),
    )
    max_duration = models.IntegerField(
        mark_safe("maximum duration (ms)"),
        help_text=(
            "This value will be ignored for video trials"
            " which do not require user input."
        ),
    )
    record_media = models.BooleanField(
        default=True,
        help_text=(
            "This value will be ignored if the experiment is set"
            " to record key/click responses only."
        ),
    )
    record_gaze = models.BooleanField(
        "enable eye-tracking",
        default=True,
        help_text=(
            "This value will be ignored if the experiment is not set"
            " to record eye-tracking data."
        ),
    )
    calibration_points = models.JSONField(
        default=default_calibration_points,
        null=False,
        help_text=mark_safe(
            'These values will be ignored if the trial type is not "Eye-tracking'
            ' calibration"'
            " or the experiment is not set to record eye-tracking data.<br/>"
            "The duration for which each calibration point is shown is determined"
            " by dividing the <em>maximum duration</em> with the number of"
            " calibration points."
        ),
    )
    grid_row = models.PositiveSmallIntegerField(
        "rows", default=1, validators=[MinValueValidator(1)]
    )
    grid_col = models.PositiveSmallIntegerField(
        "columns", default=1, validators=[MinValueValidator(1)]
    )
    trial_type = models.CharField(
        "trial type",
        max_length=3,
        choices=TRIAL_TYPE_OPTIONS,
        default=REGULAR,
        help_text=(
            "Calibration and attention getter trials need an experiment that"
            " records eye-tracking. Attention getters are skipped in the normal"
            " trial order and only shown when another trial's gaze dwell time"
            " check fails."
        ),
    )
    attention_getter = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="triggering_trials",
        limit_choices_to={"trial_type": ATTENTION_GETTER},
        help_text=(
            "If the participant looked at the dwell target for less than the"
            " minimum dwell time, show the selected attention getter once,"
            " straight after this trial. The experiment then carries on with the"
            " next trial; this trial is not repeated."
        ),
    )
    min_dwell_time = models.PositiveIntegerField(
        "minimum dwell time (ms)",
        null=True,
        blank=True,
        help_text=(
            "How long the participant must look at the dwell target during this"
            " trial. If they look for less, the attention getter is shown next."
        ),
    )
    dwell_target_type = models.CharField(
        "dwell target",
        max_length=4,
        choices=DWELL_TARGET_OPTIONS,
        default=ANY,
        help_text=(
            "Only used for 'Specific grid cell'. Row/column are 1-based and must"
            " lie within this trial's grid — set rows/columns in the Grid section"
            " first."
        ),
    )
    dwell_target_row = models.PositiveSmallIntegerField(
        "target row",
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="1-based; must be within the trial's grid.",
    )
    dwell_target_col = models.PositiveSmallIntegerField(
        "target column",
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="1-based; must be within the trial's grid.",
    )
    position = models.PositiveSmallIntegerField("Position", null=True)

    _AUDIO_EXTENSIONS: ClassVar[set[str]] = {".mp3", ".wav"}
    _VISUAL_EXTENSIONS: ClassVar[set[str]] = {
        ".gif",
        ".jpg",
        ".jpeg",
        ".png",
        ".mp4",
        ".ogg",
        ".webm",
    }
    _VIDEO_EXTENSIONS: ClassVar[set[str]] = {".mp4", ".ogg", ".webm"}

    class Meta:
        """Orders trials by position and guards dwell-check consistency."""

        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=Q(attention_getter__isnull=True, min_dwell_time__isnull=True)
                | Q(attention_getter__isnull=False, min_dwell_time__isnull=False),
                name="trialitem_dwell_check_complete",
                violation_error_message=(
                    "Set both an attention getter and a minimum dwell time, or neither."
                ),
            ),
            models.CheckConstraint(
                # ponytail: Meta cannot see class constants; "AG" == ATTENTION_GETTER
                condition=~Q(trial_type="AG") | Q(attention_getter__isnull=True),
                name="trialitem_attention_getter_not_nested",
                violation_error_message=(
                    "An attention getter cannot have its own gaze dwell time check."
                ),
            ),
            models.CheckConstraint(
                condition=Q(grid_row__gte=1, grid_col__gte=1),
                name="trialitem_grid_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(dwell_target_row__isnull=True) | Q(dwell_target_row__gte=1)
                )
                & (Q(dwell_target_col__isnull=True) | Q(dwell_target_col__gte=1)),
                name="trialitem_dwell_target_positive",
            ),
        ]

    def clean(self):
        """Validate file extensions and the dwell-check configuration."""
        errors = {}
        _validate_file_extension(
            self.audio_file, self._AUDIO_EXTENSIONS, "audio_file", errors
        )
        _validate_file_extension(
            self.visual_file, self._VISUAL_EXTENSIONS, "visual_file", errors
        )
        self._validate_dwell_check(errors)
        if errors:
            raise ValidationError(errors)

    def _validate_dwell_check(self, errors):
        """Add cross-field and cross-row dwell-check errors to ``errors``."""
        ag = self.attention_getter
        if ag is not None:
            if not ag.is_attention_getter:
                errors["attention_getter"] = (
                    "Choose a trial marked as an attention getter."
                )
            elif self.blockitem_id and (
                ag.blockitem.outerblockitem.listitem_id
                != self.blockitem.outerblockitem.listitem_id
            ):
                errors["attention_getter"] = (
                    "The attention getter must be in the same list as this trial."
                )
        if self.min_dwell_time is not None and self.is_calibration:
            errors["min_dwell_time"] = (
                "Gaze dwell time checks are not available on calibration trials."
            )
        if (
            self.min_dwell_time is not None
            and self.max_duration is not None
            and self.min_dwell_time > self.max_duration
            and not self._ignores_max_duration
        ):
            errors.setdefault(
                "min_dwell_time",
                f"Must not exceed the maximum duration ({self.max_duration} ms);"
                " otherwise the attention getter is shown after every run of"
                " this trial.",
            )
        if self.min_dwell_time is not None and not self.record_gaze:
            errors.setdefault(
                "min_dwell_time",
                "Gaze dwell time checks need eye-tracking enabled on this trial.",
            )
        if self.dwell_target_type == self.CELL:
            if self.grid_row == 1 and self.grid_col == 1:
                errors["dwell_target_type"] = (
                    "Set the grid rows/columns to pick a specific cell, or use"
                    " 'Anywhere on screen'."
                )
            elif self.dwell_target_row is None or self.dwell_target_col is None:
                errors["dwell_target_type"] = (
                    "Set a target row and column for a specific grid cell."
                )
            else:
                if self.dwell_target_row > self.grid_row:
                    errors["dwell_target_row"] = (
                        f"The grid only has {self.grid_row} row(s)."
                    )
                if self.dwell_target_col > self.grid_col:
                    errors["dwell_target_col"] = (
                        f"The grid only has {self.grid_col} column(s)."
                    )
        if self.pk and not self.is_attention_getter:
            users = list(
                TrialItem.objects.filter(attention_getter_id=self.pk).values_list(
                    "label", flat=True
                )
            )
            if users:
                errors["trial_type"] = (
                    "Still used as the attention getter of: "
                    f"{', '.join(users)}. Remove those references first."
                )

    @property
    def _ignores_max_duration(self) -> bool:
        """Return True for video trials without user input (they run to the end)."""
        return self.has_video and self.user_input == self.NO

    @property
    def has_video(self) -> bool:
        """Return True if the visual stimulus is a video file."""
        name = (self.visual_file.original_filename or "") if self.visual_file else ""
        return os.path.splitext(name.lower())[1] in self._VIDEO_EXTENSIONS

    @property
    def is_calibration(self) -> bool:
        """Return True if this is an eye-tracker calibration trial."""
        return self.trial_type == self.CALIBRATION

    @property
    def is_attention_getter(self) -> bool:
        """Return True if this is an attention getter trial."""
        return self.trial_type == self.ATTENTION_GETTER

    @property
    def dwell_target(self) -> Cell | None:
        """Return the dwell-check target cell, or None for anywhere on screen."""
        if self.dwell_target_type == self.CELL:
            return (self.dwell_target_row, self.dwell_target_col)
        return None

    def __str__(self):
        """Return the trial label."""
        return self.label


class SubjectData(models.Model):
    """Participant session data linked to trial results and demographic form answers.

    Stores TrialResult and AnswerBase records for a single experiment run.
    """

    # id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    id = models.CharField("Unique ID", primary_key=True, max_length=36)
    participant_id = models.IntegerField("Participant Number", blank=True, null=True)
    cdi_estimate = models.FloatField(null=True, blank=True, default=None)
    cdi_mode = models.IntegerField("CDI mode", null=True, blank=True)
    cdi_flags = models.CharField("CDI flags", max_length=200, blank=True)
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT)
    listitem = models.ForeignKey(
        ListItem, on_delete=models.PROTECT, blank=True, null=True
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    resolution_w = models.IntegerField("Resolution Width", default=0)
    resolution_h = models.IntegerField("Resolution Height", default=0)

    class Meta:
        """Sets human-readable verbose names for admin display."""

        verbose_name = "Participant data"
        verbose_name_plural = "Participant data"

    def __str__(self):
        """Return the participant session ID."""
        return f"{self.id}"


class TrialResult(models.Model):
    """A TrialResult is the data collected for a trial."""

    subject = models.ForeignKey(SubjectData, on_delete=models.CASCADE)
    trialitem = models.ForeignKey(TrialItem, on_delete=models.PROTECT)
    date = models.DateField(auto_now_add=True)
    start_time = models.FloatField(blank=True, null=True)
    end_time = models.FloatField(blank=True, null=True)
    key_pressed = models.CharField(blank=True, null=True, max_length=255)
    webcam_file = models.FileField(upload_to=visual_folder, blank=True, null=True)
    trial_number = models.IntegerField(default=0)
    resolution_w = models.IntegerField("Resolution width", default=0)
    resolution_h = models.IntegerField("Resolution height", default=0)
    webgazer_data = models.JSONField(blank=True, null=False, default=list)

    @property
    def filename(self):
        """Return the webcam/audio file name."""
        return os.path.basename(self.webcam_file.name)


def _delete_file(path):
    """Delete the file at the given path from the filesystem."""
    if os.path.isfile(path):
        os.remove(path)


@receiver(
    models.signals.post_delete,
    sender=TrialResult,
    dispatch_uid="webcamfile_delete_signal",
)
def delete_file(sender, instance, *args, **kwargs):
    """Delete the associated webcam file when a TrialResult is deleted."""
    if instance.webcam_file.name:
        _delete_file(os.path.join(settings.WEBCAM_ROOT, instance.webcam_file.name))


def validate_list(value):
    """Verify the value contains at least two comma-separated items."""
    # split by comma and remove empty strings
    values = list(filter(None, [x.strip() for x in value.split(",")]))
    if len(values) < 2:
        raise ValidationError(
            {
                "choices": (
                    "The selected question type requires an associated list of"
                    " choices. Choices must contain more than one item."
                )
            }
        )


def validate_range(value):
    """Verify the value contains valid min and max range values."""
    try:
        # split by comma and remove empty strings
        values = list(filter(None, [x.strip() for x in value.split(",")]))
        if len(values) != 2:
            raise ValidationError(
                {
                    "choices": (
                        "The selected question type requires"
                        " a minimum and a maximum value."
                    )
                }
            )

        # convert list to integers
        min_max = list(map(int, values))
        if min_max[0] >= min_max[1]:
            raise ValidationError(
                {
                    "choices": (
                        "The minimum value must be greater than the maximum value."
                    )
                }
            )
    except ValueError as e:
        raise ValidationError({"choices": ("The values can only be integers.")}) from e


class Question(models.Model):
    """Used in the demographic/participant data form.

    This can be 1 of 8 different types.
    """

    TEXT = "text"
    RADIO = "radio"
    SELECT = "select"
    SELECT_MULTIPLE = "select-multiple"
    INTEGER = "integer"
    NUM_RANGE = "number-range"
    AGE = "age"
    SEX = "sex"

    QUESTION_TYPES = (
        (TEXT, "text"),
        (RADIO, "radio"),
        (SELECT, "select"),
        (SELECT_MULTIPLE, "select multiple"),
        (INTEGER, "integer"),
        (NUM_RANGE, "integer range"),
        (AGE, "age"),
        (SEX, "sex"),
    )

    text = models.TextField()
    required = models.BooleanField()
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE)
    question_type = models.CharField(
        max_length=200, choices=QUESTION_TYPES, default=TEXT
    )
    choices = models.TextField(
        blank=True,
        null=True,
        help_text=(
            'For types "radio", "select", and "select multiple", provide a'
            " comma-separated list of options (e.g., a, b, c)."
            ' For type "integer range", provide the min and max integers'
            " (e.g., 1, 10) for range check."
            ' For type "age", provide the min and max integers (in months)'
            " for age check (e.g., 12, 36 - for limiting participation to"
            " 1-to-3-year-olds)."
            ' For type "sex", provide the female followed by the male'
            " display text (e.g., female, male)."
        ),
    )
    position = models.PositiveSmallIntegerField("Position", null=True)

    class Meta:
        """Orders questions by position."""

        ordering = ["position"]

    def clean(self):
        """Validate choice-based question types have properly formatted choices."""
        if (
            self.question_type == Question.RADIO
            or self.question_type == Question.SELECT
            or self.question_type == Question.SELECT_MULTIPLE
            or self.question_type == Question.SEX
        ):
            validate_list(self.choices)
        if (
            self.question_type == Question.NUM_RANGE
            or self.question_type == Question.AGE
        ):
            validate_range(self.choices)

    def get_choices(self):
        """Parse choices into a tuple for the 'choices' argument of a form widget."""
        choices = self.choices.split(",")
        choices_list = []
        for c in choices:
            c = c.strip()
            if c != "":
                choices_list.append((c, c))
        choices_tuple = tuple(choices_list)
        return choices_tuple

    def __str__(self):
        """Return the question text."""
        return self.text


class AnswerBase(models.Model):
    """The base class for different answer types used in the participant data form.

    As with the Question model, an Answer can be 1 of 5 different types.
    """

    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    subject_data = models.ForeignKey(SubjectData, on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)


# these type-specific answer models use a text field to allow for flexible
# field sizes, depending on the question the answer corresponds to.
# any "required" attribute will be enforced by the form.
class AnswerText(AnswerBase):
    """Answer for text-type Question."""

    body = models.TextField(blank=True, null=True)


class AnswerRadio(AnswerBase):
    """Answer for radio-type Question."""

    body = models.TextField(blank=True, null=True)


class AnswerSelect(AnswerBase):
    """Answer for select-type Question."""

    body = models.TextField(blank=True, null=True)


class AnswerSelectMultiple(AnswerBase):
    """Answer for multiselect-type Question."""

    body = models.TextField(blank=True, null=True)


class AnswerInteger(AnswerBase):
    """Answer for integer-type Question."""

    body = models.IntegerField(blank=True, null=True)


ANSWER_TYPE_MODEL = {
    Question.TEXT: AnswerText,
    Question.AGE: AnswerText,
    Question.RADIO: AnswerRadio,
    Question.SEX: AnswerRadio,
    Question.SELECT: AnswerSelect,
    Question.SELECT_MULTIPLE: AnswerSelectMultiple,
    Question.INTEGER: AnswerInteger,
    Question.NUM_RANGE: AnswerInteger,
}


class ConsentQuestion(models.Model):
    """A yes/no consent question.

    Stores custom response labels instead of answer models.
    """

    text = models.TextField()
    experiment = models.ForeignKey(Experiment, on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField("Position", null=True)
    response_yes = models.CharField("yes", max_length=50, default="Yes")
    response_no = models.CharField("no", max_length=50, default="No")

    class Meta:
        """Orders consent questions by position."""

        ordering = ["position"]

    def __str__(self):
        """Return the consent question text."""
        return self.text


class CdiResult(models.Model):
    """The response for a CDI item."""

    subject = models.ForeignKey(SubjectData, on_delete=models.CASCADE)
    given_label = models.CharField("item", blank=True, null=True, max_length=255)
    word_id = models.IntegerField("Wordbank item id", null=True, blank=True)
    response = models.BooleanField(blank=True, null=True)
