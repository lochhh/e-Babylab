"""Forms for participant data, consent, CDI, and experiment management."""

import datetime
import logging
import uuid
from collections import Counter
from typing import ClassVar

from django import forms
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models import Max, Q
from django.forms import models
from django.forms.widgets import DateInput
from django.urls import reverse
from django.utils.html import format_html

from .cdi import package as cdi_package
from .cdi.calibration import MIN_LENGTH
from .models import (
    ANSWER_TYPE_MODEL,
    Experiment,
    Instrument,
    InstrumentCalibration,
    InstrumentQuality,
    Question,
    SubjectData,
)

# Create a logger for this file
logger = logging.getLogger(__name__)


class ConsentForm(forms.Form):
    """Generates list of Y/N questions for the consent form."""

    def __init__(self, *args, **kwargs):
        """Build consent fields from the experiment's consent questions."""
        experiment = kwargs.pop("experiment")
        super().__init__(*args, **kwargs)

        for q in experiment.consent_questions():
            self.fields[f"question_{q.pk}"] = forms.ChoiceField(
                label=q.text,
                widget=forms.RadioSelect,
                choices=(
                    [
                        ("yes", q.response_yes),
                        ("no", q.response_no),
                    ]
                ),
            )
            self.fields[f"question_{q.pk}"].widget.attrs["class"] = (
                "required list-unstyled"
            )


class SubjectDataForm(models.ModelForm):
    """Generates the questions and answer fields for the participant data form."""

    class Meta:
        """Configure model and hidden resolution fields."""

        model = SubjectData
        fields = ("resolution_w", "resolution_h")
        widgets = {
            "resolution_w": forms.HiddenInput(),
            "resolution_h": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        """Build participant data fields from the experiment's subject questions."""
        experiment = kwargs.pop("experiment")
        self.experiment = experiment
        super().__init__(*args, **kwargs)
        self.uuid = uuid.uuid4().hex

        data = kwargs.get("data")
        self._question_fields: dict[str, Question] = {}
        for q in experiment.subject_questions():
            field_name = f"question_{q.pk}"
            self._question_fields[field_name] = q
            self.fields[field_name] = self._build_question_field(q)
            self.fields[field_name].required = q.required
            self.fields[field_name].widget.attrs["class"] = (
                "required list-unstyled" if q.required else "list-unstyled"
            )
            if data:
                self.fields[field_name].initial = data.get(field_name)

    def _build_question_field(self, q):
        """Return the appropriate form field for a question type."""
        match q.question_type:
            case Question.TEXT:
                return forms.CharField(
                    label=q.text, widget=forms.Textarea(attrs={"rows": 1})
                )
            case Question.RADIO | Question.SEX:
                return forms.ChoiceField(
                    label=q.text, widget=forms.RadioSelect, choices=q.get_choices()
                )
            case Question.SELECT:
                return forms.ChoiceField(
                    label=q.text,
                    widget=forms.Select,
                    choices=(("", "-------------"), *q.get_choices()),
                )
            case Question.SELECT_MULTIPLE:
                return forms.MultipleChoiceField(
                    label=q.text,
                    widget=forms.CheckboxSelectMultiple,
                    choices=q.get_choices(),
                )
            case Question.INTEGER:
                return forms.IntegerField(label=q.text, localize=True)
            case Question.NUM_RANGE:
                lo, hi = q.get_choices()
                field = forms.IntegerField(
                    label=q.text,
                    min_value=int(lo[0]),
                    max_value=int(hi[0]),
                    localize=True,
                )
                field.widget.attrs["step"] = "1"
                return field
            case Question.AGE:
                return forms.DateField(
                    label=q.text,
                    widget=DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
                )

    def clean(self):
        """Validate responses and compute participant age from any date fields."""
        cleaned_data = super().clean()

        age_question = next(
            (
                q
                for q in self._question_fields.values()
                if q.question_type == Question.AGE
            ),
            None,
        )
        if not age_question:
            return cleaned_data

        field_name = f"question_{age_question.pk}"
        dob = cleaned_data.get(field_name)
        if not isinstance(dob, datetime.date):
            return cleaned_data

        age_mo = (datetime.date.today() - dob).days / (365 / 12)
        age_range = age_question.get_choices()
        min_age, max_age = int(age_range[0][0]), int(age_range[1][0])
        if age_mo < min_age:
            self.add_error(field_name, f"Min: {min_age} mo.")
        if age_mo > max_age:
            self.add_error(field_name, f"Max: {max_age} mo.")
        logger.info(f"Age in months: {round(age_mo)}")
        return cleaned_data

    def save(self, commit=True):
        """Save the SubjectData object."""
        subject_data = super().save(commit=False)
        subject_data.experiment = self.experiment
        subject_data.id = self.uuid
        max_id = SubjectData.objects.filter(experiment=self.experiment.pk).aggregate(
            Max("participant_id")
        )["participant_id__max"]
        subject_data.participant_id = (max_id or 0) + 1
        subject_data.save()

        for field_name, q in self._question_fields.items():
            field_value = self.cleaned_data[field_name]
            a = ANSWER_TYPE_MODEL[q.question_type](question=q)
            a.body = field_value
            logger.info(
                f'Creating answer to "{q.text}" '
                f"(question {q.pk}) of type "
                f"{q.question_type}: {field_value}"
            )
            a.subject_data = subject_data
            a.save()
        return subject_data


class QuestionInlineFormSet(models.BaseInlineFormSet):
    """Formset for demographic questions that pre-populates default fields."""

    def __init__(self, *args, **kwargs):
        """Pre-populate age/sex fields when no questions exist yet."""
        experiment = kwargs.get("instance")
        if (
            experiment
            and not Question.objects.filter(experiment=experiment.pk).exists()
        ):
            kwargs.update(
                {
                    "initial": [
                        {
                            "text": "Date of birth",
                            "question_type": "age",
                            "required": True,
                        },
                        {
                            "text": "Sex",
                            "question_type": "sex",
                            "choices": "Female, Male",
                            "required": True,
                        },
                    ]
                }
            )
        super().__init__(*args, **kwargs)

    def clean(self):
        """Require age and sex questions when the experiment administers a CDI.

        CDI estimates depend on the participant's age and sex, so both must be asked.
        """
        super().clean()
        if not self.instance.instrument_id:
            return
        asked = {
            form.cleaned_data.get("question_type")
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("required")
        }
        if not {Question.AGE, Question.SEX} <= asked:
            raise ValidationError(
                "Experiments with a CDI instrument need a required age and a required"
                " sex question, to compute CDI estimates."
            )


class ExperimentForm(forms.ModelForm):
    """Provides the multi-select fields containing a list of all existing groups."""

    class Meta:
        """Configure model and include all fields."""

        model = Experiment
        fields = "__all__"

    sharing_groups = forms.ModelMultipleChoiceField(
        queryset=Group.objects.all(),
        required=False,
        widget=FilteredSelectMultiple("groups", is_stacked=False),
    )

    def __init__(self, *args, **kwargs):
        """Offer ready instruments, marking those with warnings at this test length.

        Each label gives the Wordbank children and the longest calibrated test; builds
        that would still share a label are told apart by their data hash.

        The experiment's current instrument stays listed even while it recalibrates.
        """
        super().__init__(*args, **kwargs)
        field = self.fields["instrument"]
        ready = Q(status=Instrument.READY)
        if self.instance.instrument_id:
            ready |= Q(pk=self.instance.instrument_id)
        field.queryset = Instrument.objects.filter(ready)
        length = self.instance.num_words
        warned = set(
            InstrumentQuality.objects.filter(length=length, warning=True).values_list(
                "instrument", flat=True
            )
        ) | set(
            InstrumentCalibration.objects.filter(length=length)
            .exclude(flags="")
            .values_list("instrument", flat=True)
        )

        def describe(obj):
            parts = [str(obj)]
            if obj.n_children:
                parts.append(f"{obj.n_children:,} children")
            if obj.max_length:
                parts.append(f"up to {obj.max_length} items")
            return " · ".join(parts)

        names = Counter(describe(instrument) for instrument in field.queryset)

        def label(obj):
            name = describe(obj)
            if names[name] > 1:  # e.g. two builds of the same size on the same day
                name = f"{name} (build {obj.data_hash[:7]})"
            return f"⚠️ {name}" if obj.pk in warned else name

        field.label_from_instance = label

    def clean(self):
        """Check the test length is one the instrument is calibrated for."""
        cleaned = super().clean()
        instrument = cleaned.get("instrument")
        num_words = cleaned.get("num_words")
        if (
            instrument
            and instrument.max_length
            and num_words is not None
            and not MIN_LENGTH <= num_words <= instrument.max_length
        ):
            self.add_error(
                "num_words",
                f"This instrument is calibrated for {MIN_LENGTH}-"
                f"{instrument.max_length} items. Increase its longest calibrated"
                " test on the instrument page to use more.",
            )
        return cleaned

    def clean_sharing_groups(self):
        """Validate sharing_groups is consistent with sharing_option."""
        sharing_option = self.cleaned_data.get("sharing_option")
        groups = self.cleaned_data.get("sharing_groups")

        if sharing_option == "GRP" and not groups:
            raise ValidationError("Please select at least one group.")
        if groups and sharing_option != "GRP":
            raise ValidationError(
                'Groups are selected but sharing is not set to "Group members only".'
                " Either choose that option or clear the groups."
            )
        return groups


class _WordCheckbox(forms.CheckboxInput):
    """A checkbox that also submits which word it is for.

    The hidden input is part of the widget, so templates that render each field
    (including experiments' saved copies) send it without changes.
    """

    def __init__(self, word_id, attrs=None):
        super().__init__(attrs)
        self.word_id = word_id

    def render(self, name, value, attrs=None, renderer=None):
        """Render the checkbox and a hidden input with the word id."""
        checkbox = super().render(name, value, attrs, renderer)
        return format_html(
            '{}<input type="hidden" name="{}" value="{}">',
            checkbox,
            VocabularyChecklistForm.WORD_ID_FIELD,
            self.word_id,
        )


class VocabularyChecklistForm(forms.Form):
    """Generates the vocabulary checklist form."""

    WORD_ID_FIELD = "cdi_word_id"

    def __init__(self, *args, **kwargs):
        """Build a single checkbox field for the given CDI word (and its word id)."""
        word = kwargs.pop("word", None)
        word_id = kwargs.pop("word_id", None)
        super().__init__(*args, **kwargs)

        if word:
            field_name = f"word_{word}"
            self.fields[field_name] = forms.BooleanField(
                label=word,
                required=False,
                widget=_WordCheckbox(word_id, attrs={"class": "list-unstyled"}),
            )


class ImportForm(forms.Form):
    """Provides the form for ZIP file upload when an experiment is to be imported."""

    import_file = forms.FileField(label="ZIP File")


class InstrumentUploadForm(forms.ModelForm):
    """Upload a CDI instrument package (.cdi.zip) built by the R script."""

    package_file = forms.FileField(
        label="Package (.cdi.zip)",
        help_text="The file written by build_cdi_instrument.R.",
    )

    class Meta:
        """Only the longest test length is chosen; the rest comes from the package."""

        model = Instrument
        fields = ["max_length"]
        help_texts: ClassVar = {
            "max_length": "Longest test to calibrate, in items (default 50)."
        }

    def __init__(self, *args, **kwargs):
        """Default the longest calibrated test to 50 items."""
        super().__init__(*args, **kwargs)
        self.fields["max_length"].initial = cdi_package.DEFAULT_MAX_LENGTH
        self.fields["max_length"].min_value = MIN_LENGTH
        self.package_bytes = b""

    def clean(self):
        """Validate the package and reject a build that is already registered."""
        cleaned = super().clean()
        upload = cleaned.get("package_file")
        if upload:
            self.package_bytes = upload.read()
            try:
                package = cdi_package.read_package(self.package_bytes)
            except cdi_package.PackageError as exc:
                self.add_error("package_file", exc.problems)
                return cleaned
            existing = cdi_package.find_registered(package)
            if existing:
                url = reverse(
                    "admin:experiments_instrument_change", args=(existing.pk,)
                )
                self.add_error(
                    "package_file",
                    format_html(
                        'This package is already registered as <a href="{}">{}</a>.',
                        url,
                        existing,
                    ),
                )
        return cleaned


class InstrumentChangeForm(forms.ModelForm):
    """Extend an instrument's calibration to longer tests."""

    class Meta:
        """Everything else about an instrument is fixed by its package."""

        model = Instrument
        fields = ["max_length"]
        help_texts: ClassVar = {
            "max_length": "Raise to calibrate longer tests. It can't be lowered."
        }

    def clean_max_length(self):
        """Allow only growth, up to the number of words."""
        value = self.cleaned_data["max_length"]
        current = self.instance.max_length or 0
        if value is None or value < current:
            raise ValidationError(
                f"The longest calibrated test can't be lowered below {current}."
            )
        if value > self.instance.n_words:
            raise ValidationError(
                f"An instrument with {self.instance.n_words} words can be calibrated"
                f" for at most {self.instance.n_words} items."
            )
        return value
