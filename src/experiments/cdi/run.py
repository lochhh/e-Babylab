"""Participant-facing views for the adaptive short CDI, and its scoring."""

import datetime
import logging

from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template import RequestContext, Template
from django.urls import reverse

from ..forms import VocabularyChecklistForm
from ..models import (
    AnswerRadio,
    AnswerText,
    CdiResult,
    Experiment,
    Instrument,
    InstrumentCalibration,
    ListItem,
    Question,
    SubjectData,
)
from ..views import proceed_to_experiment
from . import cat
from . import package as cdi_package
from .package import Sex

logger = logging.getLogger(__name__)

_SK_ADMINISTERED_ITEMS = "administered_items"
_SK_IRT_RUN = "irt_run"
_SK_EST_THETA = "est_theta"
_SK_WORDS = "words"
_SK_RESPONSES = "responses"


def _resolve_context(run_uuid):
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    experiment = get_object_or_404(Experiment, pk=subject_data.experiment.pk)
    return subject_data, experiment


def _render_cdi_page(request, experiment, subject_data, form):
    t = Template(experiment.cdi_page_tpl)
    c = RequestContext(
        request,
        {"subject_data": subject_data, "cdi_form": form, "experiment": experiment},
    )
    return HttpResponse(t.render(c))


class MissingDemographicsError(ValueError):
    """The participant's age or sex, needed to score the CDI, wasn't recorded."""


def _item_bank(instrument):
    package = cdi_package.load(instrument)
    return package, cat.make_item_bank(*package.irt("all"))


def _participant_sex(subject_data, experiment) -> Sex:
    """Map the participant's sex answer to the package's Female/Male.

    The sex question's first choice means female and the second male.
    """
    answer = AnswerRadio.objects.filter(
        subject_data=subject_data, question__question_type="sex"
    ).first()
    if answer is None:
        raise MissingDemographicsError(
            f"Participant {subject_data.pk} has no answer to the sex question."
        )
    choices = (
        Question.objects.filter(experiment=experiment, question_type="sex")
        .first()
        .choices
    )
    female = next(c.strip() for c in choices.split(",") if c.strip())
    return "Female" if answer.body.strip().lower() == female.lower() else "Male"


def _participant_age(subject_data):
    """Return the participant's age in whole months on the day they took part."""
    answer = AnswerText.objects.filter(
        subject_data=subject_data, question__question_type="age"
    ).first()
    if answer is None:
        raise MissingDemographicsError(
            f"Participant {subject_data.pk} has no answer to the age question."
        )
    dob = datetime.date.fromisoformat(answer.body)
    return round((subject_data.created.date() - dob).days / (365 / 12))


def _calibration_line(instrument, length, sex, age):
    """Return the calibration line for this cell, if calibrated for this method."""
    if instrument.method_revision != cat.METHOD_REVISION:
        return None
    return InstrumentCalibration.objects.filter(
        instrument=instrument, length=length, sex=sex, age=age
    ).first()


def estimate_cdi(run_uuid, _recheck=False):
    """Score a participant's CDI answers and store their scores and flags.

    The scores are the calibrated (BabyLex) estimate and its mode, and the IRT theta
    and the full-CDI score that theta predicts.

    Ages without norms (outside the instrument's ages, or in a gap) use the nearest
    age that has them (flag ``nearest_age``). Without a calibration for the current
    method revision, the estimate stays empty (flag ``pending_calibration``) until
    calibration finishes.

    Args:
        run_uuid: The participant's SubjectData id.

    Returns:
        The estimate, or ``None`` while calibration is pending.

    Raises:
        MissingDemographicsError: If the age or sex answer is missing.

    """
    subject_data, experiment = _resolve_context(run_uuid)
    instrument = experiment.instrument
    package = cdi_package.load(instrument)
    sex = _participant_sex(subject_data, experiment)
    age = _participant_age(subject_data)
    flags = []
    # ages outside the norms, or in a month left out for too few children, use the
    # nearest age that has norms (the younger one on a tie)
    norm_age = min(package.ages, key=lambda a: (abs(a - age), a))
    if norm_age != age:
        flags.append("nearest_age")

    # the latest answer to each word counts; ids follow the order words were asked
    latest = sorted(
        CdiResult.objects.filter(subject=run_uuid, word_id__isnull=False)
        .order_by("word_id", "-id")
        .distinct("word_id"),
        key=lambda r: r.id,
    )
    index = {word_id: i for i, word_id in enumerate(package.word_ids)}
    answered = [
        (index[r.word_id], int(bool(r.response))) for r in latest if r.word_id in index
    ]
    items = [item for item, _ in answered]
    responses = [response for _, response in answered]
    mode = cat.mode(
        package.norms("all", sex, norm_age), items, responses, package.max_total
    )
    a, b = package.irt("all")
    theta = cat.ability(cat.make_item_bank(a, b), items, responses)

    line = _calibration_line(instrument, experiment.num_words, sex, norm_age)
    if line:
        estimate = cat.calibrated_estimate(
            mode, line.alpha, line.beta, package.max_total
        )
        flags += [flag for flag in line.flags.split(",") if flag]
    else:
        estimate = None
        flags.append("pending_calibration")

    subject_data.cdi_estimate = estimate
    subject_data.cdi_mode = mode
    subject_data.cdi_theta_estimate = cat.expected_total(a, b, theta)
    subject_data.cdi_irt_theta = theta
    subject_data.cdi_flags = ",".join(flags)
    subject_data.save(
        update_fields=[
            "cdi_estimate",
            "cdi_mode",
            "cdi_theta_estimate",
            "cdi_irt_theta",
            "cdi_flags",
        ]
    )
    logger.info(
        "CDI estimate: %s (mode %s, theta %s, flags %s)", estimate, mode, theta, flags
    )
    # Calibration may have finished while this ran, after its re-score of pending
    # participants: check again so this one isn't missed.
    if (
        line is None
        and not _recheck
        and Instrument.objects.filter(
            pk=instrument.pk, method_revision=cat.METHOD_REVISION
        ).exists()
    ):
        return estimate_cdi(run_uuid, _recheck=True)
    return estimate


def cdi_run(request, run_uuid):
    """Administer a CDI-IRT adaptive vocabulary checklist."""
    subject_data, experiment = _resolve_context(run_uuid)
    package, bank = _item_bank(experiment.instrument)
    first = cat.first_item(bank)
    request.session[_SK_ADMINISTERED_ITEMS] = [first]
    request.session[_SK_IRT_RUN] = 0
    request.session[_SK_EST_THETA] = cat.START_THETA
    request.session[_SK_WORDS] = [package.words[first]]
    request.session[_SK_RESPONSES] = []
    return _render_item(request, experiment, subject_data, package, first)


def _render_item(request, experiment, subject_data, package, item, data=None):
    """Render the page for one item; its form carries the item's word id."""
    form = VocabularyChecklistForm(
        data, word=package.words[item], word_id=package.word_ids[item]
    )
    return _render_cdi_page(request, experiment, subject_data, form)


def _answered_position(request, package):
    """Position in the test of the item the submitted page was for.

    A page reached with the browser's Back button is for an earlier item. Pages
    without a word id (rendered before word ids were added) count as the current one.
    """
    administered = request.session.get(_SK_ADMINISTERED_ITEMS)
    current = request.session.get(_SK_IRT_RUN)
    try:
        word_id = int(request.POST[VocabularyChecklistForm.WORD_ID_FIELD])
    except (KeyError, ValueError):
        return current
    shown = [package.word_ids[item] for item in administered[: current + 1]]
    return shown.index(word_id) if word_id in shown else current


def _finish(request, run_uuid, experiment):
    """Score the CDI and move on to the experiment or the end page."""
    try:
        estimate_cdi(run_uuid)
    except MissingDemographicsError as exc:
        logger.error("Can't score the CDI: %s", exc)
        return HttpResponseRedirect(
            reverse("experiments:experimentError", args=(run_uuid,))
        )
    if ListItem.objects.filter(experiment=experiment):
        return proceed_to_experiment(experiment, run_uuid)
    return HttpResponseRedirect(reverse("experiments:experimentEnd", args=(run_uuid,)))


def cdi_submit(request, run_uuid):
    """Store the submitted item response as a CdiResult.

    A page resubmitted after going back corrects that earlier word: its answer is
    replaced, and the word the participant had reached is chosen again from the
    corrected answers.
    """
    subject_data, experiment = _resolve_context(run_uuid)
    package = cdi_package.load(experiment.instrument)
    administered = request.session.get(_SK_ADMINISTERED_ITEMS)
    current = request.session.get(_SK_IRT_RUN)
    position = _answered_position(request, package)
    item = administered[position]
    word = package.words[item]
    form = VocabularyChecklistForm(
        request.POST, word=word, word_id=package.word_ids[item]
    )
    if not form.is_valid():
        return _render_cdi_page(request, experiment, subject_data, form)

    response = bool(form.cleaned_data[f"word_{word}"])
    # a corrected answer replaces the word's earlier one
    CdiResult.objects.update_or_create(
        subject=subject_data,
        word_id=package.word_ids[item],
        defaults={"given_label": word, "response": response},
    )
    responses = request.session.get(_SK_RESPONSES)
    if position < len(responses):
        responses[position] = int(response)
    else:
        responses.append(int(response))
    request.session[_SK_RESPONSES] = responses
    request.session.modified = True
    count_unique = (
        CdiResult.objects.filter(subject=run_uuid)
        .order_by("word_id")
        .distinct("word_id")
        .count()
    )
    if count_unique >= experiment.num_words:
        return _finish(request, run_uuid, experiment)
    if position < current:
        # a correction: choose the word they had reached again from the new answers
        bank = cat.make_item_bank(*package.irt("all"))
        pending, theta = cat.reselect(bank, administered[:current], responses)
        administered[current] = pending
        words = request.session.get(_SK_WORDS)
        words[current] = package.words[pending]
        request.session[_SK_ADMINISTERED_ITEMS] = administered
        request.session[_SK_WORDS] = words
        request.session[_SK_EST_THETA] = theta
        return _render_item(request, experiment, subject_data, package, pending)
    request.session[_SK_IRT_RUN] = current + 1
    return cdi_generate_next_item(request, run_uuid)


def cdi_generate_next_item(request, run_uuid):
    """Generate and render the next adaptive CDI test item."""
    subject_data, experiment = _resolve_context(run_uuid)
    package, bank = _item_bank(experiment.instrument)
    administered = request.session.get(_SK_ADMINISTERED_ITEMS)
    item, theta = cat.next_item(
        bank,
        administered,
        request.session.get(_SK_RESPONSES),
        request.session.get(_SK_EST_THETA),
    )
    administered.append(item)
    words = request.session.get(_SK_WORDS)
    words.append(package.words[item])
    request.session[_SK_ADMINISTERED_ITEMS] = administered
    request.session[_SK_EST_THETA] = theta
    request.session[_SK_WORDS] = words
    return _render_item(request, experiment, subject_data, package, item)
