"""Views for the experiment participant flow and admin actions."""

import json
import logging
import os.path
import random as _random
import uuid
from itertools import chain

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template import RequestContext, Template
from django.urls import reverse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from .captcha import captcha_context, get_captcha_provider
from .decorators import login_required
from .forms import ConsentForm, ImportForm, SubjectDataForm
from .gaze import dwell_time, parse_samples
from .import_export import export_to_zip, import_from_zip
from .models import (
    BlockItem,
    Experiment,
    OuterBlockItem,
    SubjectData,
    TrialItem,
    TrialResult,
)
from .reporter import Reporter
from .webcam import recover_recordings

# Create a logger for this file
logger = logging.getLogger(__name__)


def _render_tpl(request, tpl_string, context=None):
    return HttpResponse(
        Template(tpl_string).render(RequestContext(request, context or {}))
    )


def proceed_to_experiment(experiment, run_uuid):
    """Redirect to webcam test or experiment run based on the recording option."""
    # skip webcam/microphone test if experiment not configured to record video/audio.
    if experiment.recording_option == "NON" or experiment.recording_option == "EYE":
        return HttpResponseRedirect(
            reverse("experiments:experimentRun", args=(run_uuid,))
        )
    else:  # capture audio/video
        return HttpResponseRedirect(reverse("experiments:webcamTest", args=(run_uuid,)))


@login_required(next_url="/admin/experiments/experiment")
def experiment_report(request, experiment_id):
    """Generate a zip of participant results and webcam/audio data for an experiment."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)

    r = Reporter(experiment)
    filename = r.create_report()
    logger.info(f"Successfully created report with name {filename}.")

    fs = FileSystemStorage(
        location=settings.REPORTS_ROOT, base_url=settings.REPORTS_URL
    )

    return redirect(fs.url(os.path.basename(filename)))


def experiment_export(request, experiment_id):
    """Export an experiment and its media files as a ZIP archive."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    zip_bytes = export_to_zip(experiment_id)
    response = HttpResponse(zip_bytes, content_type="application/zip")
    response["Content-Disposition"] = (
        f'attachment; filename="{experiment.exp_name}.zip"'
    )
    return response


def experiment_import(request):
    """Render the import page or the experiments list after import."""
    if request.method == "POST":
        form = ImportForm(request.POST, request.FILES)
        if form.is_valid():
            zip_data = request.FILES["import_file"].read()
            try:
                warnings = import_from_zip(request, zip_data)
            except ValueError as e:
                form.add_error("import_file", str(e))
            else:
                for warning in warnings:
                    messages.warning(request, warning)
                return redirect("/admin/experiments/experiment")
    else:
        form = ImportForm()
    return render(request, "admin/experiments/import_form.html", {"form": form})


def information_page(request, experiment_id):
    """Generate the information/welcome page for an experiment."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    return _render_tpl(
        request, experiment.information_page_tpl, {"experiment": experiment}
    )


def browser_check(request, experiment_id):
    """Generate the browser check page for an experiment.

    Only Firefox and Chrome are supported.
    """
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    return _render_tpl(
        request, experiment.browser_check_page_tpl, {"experiment": experiment}
    )


def consent_form(request, experiment_id):
    """Generate the consent form of an experiment."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    form = ConsentForm(experiment=experiment)
    return _render_tpl(
        request,
        experiment.introduction_page_tpl,
        {"consent_form": form, "experiment": experiment},
    )


def consent_form_submit(request, experiment_id):
    """Validate the consent form of an experiment."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    form = ConsentForm(request.POST, experiment=experiment)
    # on submit, require all answers to be yeses to proceed,
    # else render consent fail page
    if form.is_valid():
        for key, value in request.POST.items():
            if key.startswith("question_") and value.lower() == "no":
                return _render_tpl(
                    request,
                    experiment.consent_fail_page_tpl,
                    {"experiment": experiment},
                )
        return HttpResponseRedirect(
            reverse("experiments:subjectForm", args=(experiment_id,))
        )
    return _render_tpl(
        request,
        experiment.introduction_page_tpl,
        {"consent_form": form, "experiment": experiment},
    )


def subject_form(request, experiment_id):
    """Generate the demographic/participant data form of an experiment."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    form = SubjectDataForm(experiment=experiment)
    return _render_tpl(
        request,
        experiment.demographic_data_page_tpl,
        {
            "subject_data_form": form,
            "experiment": experiment,
            **captcha_context(),
        },
    )


def subject_form_submit(request, experiment_id):
    """Validate the demographic/participant data form."""
    experiment = get_object_or_404(Experiment, pk=experiment_id)
    form = SubjectDataForm(request.POST, experiment=experiment)

    if form.is_valid():
        provider = get_captcha_provider()
        if not provider.verify(request.POST):
            logger.warning(
                "CAPTCHA verification failed for experiment %s", experiment_id
            )
            return _render_tpl(
                request,
                experiment.demographic_data_page_tpl,
                {
                    "subject_data_form": form,
                    "experiment": experiment,
                    "error_message": "Security check failed. Please try again.",
                    **captcha_context(),
                },
            )
        response = form.save()

        if experiment.instrument:  # administer CDI if instrument is defined
            return HttpResponseRedirect(
                reverse("experiments:vocabChecklist", args=(str(response.id),))
            )
        else:
            return proceed_to_experiment(experiment, str(response.id))

    return _render_tpl(
        request,
        experiment.demographic_data_page_tpl,
        {
            "subject_data_form": form,
            "experiment": experiment,
            **captcha_context(),
        },
    )


def _trial_sequence(subject_data):
    """Yield (TrialItem, BlockItem, trial_number) in the subject's presentation order.

    Shuffles are seeded by the subject UUID, so the order is the same on every call
    and trial_number is stable. Blocks are queried lazily as the caller iterates.
    Attention getters are never part of the sequence.
    """
    rng = _random.Random(uuid.UUID(str(subject_data.id)).int)
    outer_block_items = subject_data.listitem.outerblockitem_set.all().order_by(
        "position"
    )

    trial_number = 1
    for ob in outer_block_items:
        inner_blocks = list(ob.blockitem_set.all().order_by("position"))
        if ob.randomise_inner_blocks:
            rng.shuffle(inner_blocks)
        for block in inner_blocks:
            trial_items = list(
                block.trialitem_set.exclude(
                    trial_type=TrialItem.ATTENTION_GETTER
                ).order_by("position")
            )
            if block.randomise_trials:
                rng.shuffle(trial_items)
            for trial in trial_items:
                yield trial, block, trial_number
                trial_number += 1


def _pending_trials(subject_data):
    """Yield the subject's trials that have no (non-PAUSE) result yet, in order."""
    completed_trial_ids = set(
        TrialResult.objects.filter(subject=subject_data)
        .exclude(key_pressed="PAUSE")
        .values_list("trialitem_id", flat=True)
    )
    for trial, block, trial_number in _trial_sequence(subject_data):
        if trial.id not in completed_trial_ids:
            yield trial, block, trial_number


_EYE_TRACKING_OPTIONS = ("EYE", "ALL")


def _attention_getter_dict(subject_data):
    """Return the attention getter trial dict if the last trial failed its dwell check.

    Only the latest non-PAUSE result is checked, so once the attention getter's
    own result is stored the sequence simply continues. It keeps the triggering
    trial's number so report rows pair up.
    """
    last = (
        TrialResult.objects.filter(subject=subject_data)
        .exclude(key_pressed="PAUSE")
        .select_related("trialitem__attention_getter__blockitem")
        .order_by("-pk")
        .first()
    )
    if last is None:
        return None
    trial = last.trialitem
    if (
        trial.attention_getter is None
        or trial.is_calibration
        or not trial.record_gaze
        or subject_data.experiment.recording_option not in _EYE_TRACKING_OPTIONS
    ):
        return None
    dwell = dwell_time(
        parse_samples(last.webgazer_data),
        last.resolution_w,
        last.resolution_h,
        trial.grid_row,
        trial.grid_col,
        trial.dwell_target,
    )
    if dwell >= trial.min_dwell_time:
        return None
    ag = trial.attention_getter
    return create_trial_dict(ag, ag.blockitem, last.trial_number)


def _recalibration_dict(subject_data, trial_number):
    """Return the most recently completed calibration trial dict, or None.

    A reloaded run page starts WebGazer without calibration data, so the
    calibration is repeated. It takes the number of the trial it precedes, so
    report rows pair up and its recording doesn't overwrite the original's.
    """
    if subject_data.experiment.recording_option not in _EYE_TRACKING_OPTIONS:
        return None
    last = (
        TrialResult.objects.filter(
            subject=subject_data, trialitem__trial_type=TrialItem.CALIBRATION
        )
        .exclude(key_pressed="PAUSE")
        .select_related("trialitem__blockitem")
        .order_by("-pk")
        .first()
    )
    if last is None:
        return None
    return create_trial_dict(last.trialitem, last.trialitem.blockitem, trial_number)


def _next_trials(subject_data, resuming=False):
    """Return the next trial dict and the one after it, either may be None.

    The next trial is the last trial's attention getter if its dwell check
    failed and trials remain, otherwise the next pending trial. When resuming
    (the run page is reloaded), the attention getter is skipped and the most
    recent completed calibration is repeated first. The second one lets the
    frontend preload its video during the current trial.
    """
    pending = _pending_trials(subject_data)
    first, second = (
        create_trial_dict(*t) if t else None
        for t in (next(pending, None), next(pending, None))
    )
    if not first:
        return [None, None]
    lead = (
        _recalibration_dict(subject_data, first["trial_number"])
        if resuming
        else _attention_getter_dict(subject_data)
    )
    if lead:
        return [lead, first]
    return [first, second]


def create_trial_dict(trial, block, trial_number):
    """Return a dictionary containing the details of a trial."""
    stimulus_type = ""

    if trial.visual_file:
        visual_file = trial.visual_file.url
        stimulus_type = "video" if trial.has_video else "image"
    else:
        visual_file = ""

    audio_file = trial.audio_file.url if trial.audio_file else ""

    if not trial.response_keys:
        trial.response_keys = ""

    trial_dict = {
        "trial_id": trial.id,
        "trial_number": trial_number,
        "background_colour": block.background_colour,
        "label": trial.label,
        "visual_onset": trial.visual_onset,
        "audio_onset": trial.audio_onset,
        "audio_file": audio_file,
        "visual_file": visual_file,
        "max_duration": trial.max_duration,
        "response_keys": trial.response_keys.lower().replace(" ", "").split(","),
        "require_user_input": trial.user_input,  #'NO', 'YES'
        "stimulus_type": stimulus_type,
        "record_media": trial.record_media,
        "record_gaze": trial.record_gaze,
        "is_calibration": trial.is_calibration,
        "calibration_points": trial.calibration_points if trial.is_calibration else [],
        "is_attention_getter": trial.is_attention_getter,
    }
    return trial_dict


@ensure_csrf_cookie
def experiment_run(request, run_uuid):
    """Render the experiment page with the first pending trial.

    Subsequent trials are fetched one at a time via the nexttrial endpoint
    after each result is stored.
    """
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    experiment = subject_data.experiment
    loading_image = experiment.loading_image if experiment.loading_image else ""

    # A previous visit may have left finished trials' recordings unmerged
    recover_recordings(subject_data)

    try:
        if subject_data.listitem is None:
            subject_data.listitem = experiment.get_list_item()
            subject_data.save()

        first, upcoming = _next_trials(subject_data, resuming=True)
        # Every pending video trial plus every attention getter video, so the page
        # can create and unlock (iOS) a video element for each before the
        # participant's fullscreen tap
        attention_getters = TrialItem.objects.filter(
            blockitem__outerblockitem__listitem=subject_data.listitem,
            trial_type=TrialItem.ATTENTION_GETTER,
        ).select_related("blockitem")
        videos = [
            {"trial_id": d["trial_id"], "visual_file": d["visual_file"]}
            for d in chain(
                (create_trial_dict(*t) for t in _pending_trials(subject_data)),
                (create_trial_dict(ag, ag.blockitem, 0) for ag in attention_getters),
            )
            if d["stimulus_type"] == "video"
        ]

    except (
        KeyError,
        AttributeError,
        OuterBlockItem.DoesNotExist,
        BlockItem.DoesNotExist,
        TrialItem.DoesNotExist,
    ) as e:
        logger.exception("Failed to run experiment: " + str(e))
        return HttpResponseRedirect(
            reverse("experiments:experimentError", args=(run_uuid,))
        )
    else:
        list_item = subject_data.listitem
        return _render_tpl(
            request,
            experiment.experiment_page_tpl,
            {
                "subject_data": subject_data,
                "loading_image": loading_image,
                "general_onset": experiment.general_onset,
                "global_timeout": list_item.global_timeout,
                "include_pause_page": experiment.include_pause_page,
                "recording_option": experiment.recording_option,
                "show_gaze_estimations": experiment.show_gaze_estimations,
                "trials": json.dumps(
                    {"trial": first, "upcoming": upcoming, "videos": videos}
                ),
            },
        )


@require_POST
def next_trial(request, run_uuid):
    """Return the next pending trial for a subject as JSON.

    Called by the frontend after each trial result is stored. Returns
    {"done": true} when no trials remain, or {"done": false, "trial": {...},
    "upcoming": {...} | null} with the next trial dict and the one after it.
    """
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    try:
        trial, upcoming = _next_trials(subject_data)
    except (
        KeyError,
        AttributeError,
        OuterBlockItem.DoesNotExist,
        BlockItem.DoesNotExist,
        TrialItem.DoesNotExist,
    ) as e:
        logger.exception("Failed to fetch next trial: " + str(e))
        return JsonResponse({"error": str(e)}, status=500)

    if not trial:
        return JsonResponse({"done": True})

    return JsonResponse({"done": False, "trial": trial, "upcoming": upcoming})


@require_POST
def store_result(request, run_uuid):
    """Store the results of a trial to a TrialResult object."""
    trialresult = TrialResult.objects.create(
        subject=get_object_or_404(SubjectData, pk=run_uuid),
        trialitem=get_object_or_404(TrialItem, pk=int(request.POST.get("trialitem"))),
        start_time=request.POST.get("start_time"),
        end_time=request.POST.get("end_time"),
        key_pressed=request.POST.get("key_pressed"),
        trial_number=int(request.POST.get("trial_number")),
        resolution_w=int(request.POST.get("resolution_w")),
        resolution_h=int(request.POST.get("resolution_h")),
        webgazer_data=json.loads(request.POST.get("webgazer_data")),
    )
    return JsonResponse({"resultId": trialresult.pk})


def _positive_int(value):
    """Return ``value`` as a positive int, or None if it is not one."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    # upper bound: Postgres integer max
    return number if 0 < number <= 2_147_483_647 else None


def experiment_pause(request, run_uuid):
    """Generate the pause page of an experiment."""
    trial_id = None
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    experiment = subject_data.experiment

    if request.method == "POST":
        trial_id = int(request.POST.get("trialitem"))

    if subject_data.listitem is not None:  # no list, no trials to record
        # The trial on screen comes from untrusted client input: accept it only if it
        # belongs to the subject's list, else fall back to the first pending trial.
        trial_item = TrialItem.objects.filter(
            pk=_positive_int(request.GET.get("trialitem")),
            blockitem__outerblockitem__listitem=subject_data.listitem,
        ).first()
        trial_number = _positive_int(request.GET.get("trial_number"))
        if trial_item is None or trial_number is None:
            # First pending trial, or (None, None, None) if all trials are done
            trial_item, _, trial_number = next(
                _pending_trials(subject_data), (None,) * 3
            )
        if trial_item is not None:
            TrialResult.objects.create(
                subject=subject_data,
                trialitem=trial_item,
                key_pressed="PAUSE",
                trial_number=trial_number,
            )

    return _render_tpl(
        request,
        experiment.pause_page_tpl,
        {"subject_id": run_uuid, "trial_id": trial_id, "experiment": experiment},
    )


def experiment_error(request, run_uuid):
    """Generate the error page of an experiment."""
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    experiment = subject_data.experiment
    return _render_tpl(request, experiment.error_page_tpl)


def experiment_end(request, run_uuid):
    """Generate the thank you/end page of an experiment."""
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    experiment = subject_data.experiment
    tpl = experiment.thank_you_page_tpl

    if subject_data.listitem:
        tr_count = (
            TrialItem.objects.filter(
                blockitem__outerblockitem__listitem=subject_data.listitem,
            )
            .exclude(trial_type=TrialItem.ATTENTION_GETTER)
            .count()
        )
        completed_count = (
            TrialResult.objects.filter(subject=run_uuid)
            .exclude(trialitem__trial_type=TrialItem.ATTENTION_GETTER)
            .exclude(key_pressed="PAUSE")
            .values("trialitem")
            .distinct()
            .count()
        )
        if completed_count < tr_count:
            tpl = experiment.thank_you_abort_page_tpl

    return _render_tpl(request, tpl, {"experiment": experiment, "subject_id": run_uuid})


@require_POST
def delete_subject(request, run_uuid):
    """Delete a participant's results at the end of the experiment."""
    subject_data = get_object_or_404(SubjectData, pk=run_uuid)
    subject_data.delete()
    logger.info(f"Successfully deleted participant {run_uuid}.")
    return HttpResponse(status=204)


def index(request):
    """Generate the homepage."""
    return render(request, "experiments/index.html")
