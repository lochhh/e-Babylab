"""Unit tests for experiments/views.py."""

import json
import uuid

import pytest
from django.test import override_settings
from django.urls import reverse

from experiments import models as exp_models
from experiments.views import create_trial_dict, proceed_to_experiment

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SIMPLE_TPL = "OK"


def _simple_experiment(experiment_factory, **kwargs):
    """Create an experiment with all template fields set to a trivial string."""
    exp = experiment_factory(**kwargs)
    for field in [
        "information_page_tpl",
        "browser_check_page_tpl",
        "introduction_page_tpl",
        "consent_fail_page_tpl",
        "demographic_data_page_tpl",
        "cdi_page_tpl",
        "webcam_check_page_tpl",
        "microphone_check_page_tpl",
        "experiment_page_tpl",
        "pause_page_tpl",
        "thank_you_page_tpl",
        "thank_you_abort_page_tpl",
        "error_page_tpl",
    ]:
        setattr(exp, field, SIMPLE_TPL)
    exp.save()
    return exp


def _mock_trial(
    visual_file=None,
    audio_file=None,
    response_keys="a,b",
    user_input="NO",
    record_media=True,
    record_gaze=True,
    is_calibration=False,
    calibration_points=None,
    label="T1",
    visual_onset=0,
    audio_onset=0,
    max_duration=1000,
    tid=1,
    is_attention_getter=False,
):
    from unittest.mock import MagicMock

    trial = MagicMock()
    trial.id = tid
    trial.visual_file = visual_file
    trial.has_video = bool(visual_file) and visual_file.original_filename.endswith(
        ".mp4"
    )
    trial.audio_file = audio_file
    trial.response_keys = response_keys
    trial.user_input = user_input
    trial.record_media = record_media
    trial.record_gaze = record_gaze
    trial.is_calibration = is_calibration
    trial.calibration_points = calibration_points or []
    trial.label = label
    trial.visual_onset = visual_onset
    trial.audio_onset = audio_onset
    trial.max_duration = max_duration
    trial.is_attention_getter = is_attention_getter
    return trial


def _mock_block(background_colour="#FFFFFF"):
    from unittest.mock import MagicMock

    block = MagicMock()
    block.background_colour = background_colour
    return block


# ---------------------------------------------------------------------------
# proceed_to_experiment
# ---------------------------------------------------------------------------


class TestProceedToExperiment:
    """Tests for the proceed_to_experiment helper function."""

    @pytest.mark.parametrize("recording_option", ["NON", "EYE"])
    def test_non_or_eye_redirects_to_experiment_run(self, recording_option):
        """Verify NON and EYE recording options redirect to experimentRun."""
        from unittest.mock import MagicMock

        experiment = MagicMock(recording_option=recording_option)
        run_uuid = str(uuid.uuid4())
        response = proceed_to_experiment(experiment, run_uuid)
        assert response.status_code == 302
        assert response["Location"] == reverse(
            "experiments:experimentRun", args=(run_uuid,)
        )

    @pytest.mark.parametrize("recording_option", ["AUD", "VID", "ALL"])
    def test_audio_video_all_redirects_to_webcam_test(self, recording_option):
        """Verify AUD, VID, and ALL recording options redirect to webcamTest."""
        from unittest.mock import MagicMock

        experiment = MagicMock(recording_option=recording_option)
        run_uuid = str(uuid.uuid4())
        response = proceed_to_experiment(experiment, run_uuid)
        assert response.status_code == 302
        assert response["Location"] == reverse(
            "experiments:webcamTest", args=(run_uuid,)
        )


# ---------------------------------------------------------------------------
# create_trial_dict
# ---------------------------------------------------------------------------


class TestCreateTrialDict:
    """Tests for the create_trial_dict helper function."""

    def test_no_media_files_returns_empty_strings_and_blank_type(self):
        """Verify empty strings and blank stimulus_type when no media files are set."""
        result = create_trial_dict(
            _mock_trial(visual_file=None, audio_file=None), _mock_block(), 1
        )
        assert result["visual_file"] == ""
        assert result["audio_file"] == ""
        assert result["stimulus_type"] == ""

    def test_video_visual_file_sets_type_and_url(self):
        """Verify .mp4 visual file sets stimulus_type to video and includes the URL."""
        from unittest.mock import MagicMock

        vf = MagicMock(url="/media/clip.mp4", original_filename="clip.mp4")
        result = create_trial_dict(_mock_trial(visual_file=vf), _mock_block(), 1)
        assert result["visual_file"] == "/media/clip.mp4"
        assert result["stimulus_type"] == "video"

    def test_image_visual_file_sets_type_and_url(self):
        """Verify .png visual file sets stimulus_type to image and includes the URL."""
        from unittest.mock import MagicMock

        vf = MagicMock(url="/media/img.png", original_filename="img.png")
        result = create_trial_dict(_mock_trial(visual_file=vf), _mock_block(), 1)
        assert result["visual_file"] == "/media/img.png"
        assert result["stimulus_type"] == "image"

    def test_audio_file_sets_url(self):
        """Verify an audio file URL is included in the trial dict."""
        from unittest.mock import MagicMock

        af = MagicMock(url="/media/sound.mp3")
        result = create_trial_dict(_mock_trial(audio_file=af), _mock_block(), 1)
        assert result["audio_file"] == "/media/sound.mp3"

    def test_response_keys_parsed_to_lowercase_stripped_list(self):
        """Verify response_keys are lowercased and stripped into a list."""
        result = create_trial_dict(
            _mock_trial(response_keys="Left, Right"), _mock_block(), 1
        )
        assert result["response_keys"] == ["left", "right"]

    def test_null_response_keys_defaults_to_list_with_empty_string(self):
        """Verify null response_keys produces a list with a single empty string."""
        result = create_trial_dict(_mock_trial(response_keys=None), _mock_block(), 1)
        assert result["response_keys"] == [""]

    def test_calibration_points_included_when_is_calibration(self):
        """Verify calibration_points are included when is_calibration is True."""
        result = create_trial_dict(
            _mock_trial(is_calibration=True, calibration_points=[[50, 50]]),
            _mock_block(),
            1,
        )
        assert result["is_calibration"] is True
        assert result["calibration_points"] == [[50, 50]]

    def test_calibration_points_empty_when_not_calibration(self):
        """Verify calibration_points is empty when is_calibration is False."""
        result = create_trial_dict(
            _mock_trial(is_calibration=False, calibration_points=[[50, 50]]),
            _mock_block(),
            1,
        )
        assert result["is_calibration"] is False
        assert result["calibration_points"] == []

    def test_trial_id_and_number_set_correctly(self):
        """Verify trial_id and trial_number are set from the trial and its position."""
        result = create_trial_dict(_mock_trial(tid=42), _mock_block(), 7)
        assert result["trial_id"] == 42
        assert result["trial_number"] == 7

    def test_background_colour_comes_from_block(self):
        """Verify background_colour is taken from the block, not the trial."""
        result = create_trial_dict(
            _mock_trial(), _mock_block(background_colour="#123456"), 1
        )
        assert result["background_colour"] == "#123456"

    def test_all_expected_keys_present(self):
        """Verify all expected keys are present in the returned trial dict."""
        result = create_trial_dict(_mock_trial(), _mock_block(), 1)
        expected_keys = {
            "trial_id",
            "trial_number",
            "background_colour",
            "label",
            "visual_onset",
            "audio_onset",
            "audio_file",
            "visual_file",
            "max_duration",
            "response_keys",
            "require_user_input",
            "stimulus_type",
            "record_media",
            "record_gaze",
            "is_calibration",
            "calibration_points",
            "is_attention_getter",
        }
        assert expected_keys == set(result.keys())


# ---------------------------------------------------------------------------
# experimentReport
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentReport:
    """Tests for the experimentReport view."""

    def test_unauthenticated_redirects_to_login(self, client, experiment_factory):
        """Verify unauthenticated experimentReport requests are redirected to login."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:experimentReport", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 302
        assert (
            "login" in response["Location"].lower()
            or "accounts" in response["Location"].lower()
        )

    def test_authenticated_creates_report_and_redirects(
        self, client, user, experiment_factory, mocker
    ):
        """Verify an authenticated request triggers report creation and redirects."""
        exp = _simple_experiment(experiment_factory)
        client.force_login(user)
        mock_reporter = mocker.patch("experiments.views.Reporter")
        mock_reporter.return_value.create_report.return_value = "/reports/report.zip"
        mock_fs = mocker.patch("experiments.views.FileSystemStorage")
        mock_fs.return_value.url.return_value = "/reports/report.zip"
        url = reverse("experiments:experimentReport", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 302
        mock_reporter.return_value.create_report.assert_called_once()

    def test_returns_404_for_nonexistent_experiment(self, client, user):
        """Verify a 404 is returned for a report request on a nonexistent experiment."""
        client.force_login(user)
        url = reverse("experiments:experimentReport", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# experimentExport
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentExport:
    """Tests for the experimentExport view."""

    def test_returns_zip_response(self, client, experiment_factory):
        """Verify the export view returns a ZIP response with status 200."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:experimentExport", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 200
        assert response["Content-Type"] == "application/zip"

    def test_content_disposition_contains_experiment_name(
        self, client, experiment_factory
    ):
        """Verify the Content-Disposition header includes the experiment name."""
        exp = _simple_experiment(experiment_factory, exp_name="MyExperiment")
        url = reverse("experiments:experimentExport", args=(str(exp.pk),))
        response = client.get(url)
        assert "MyExperiment" in response["Content-Disposition"]
        assert "attachment" in response["Content-Disposition"]

    def test_exported_zip_contains_experiment_key(self, client, experiment_factory):
        """Verify exported ZIP's experiment.json has experiment and lists keys."""
        import io
        import zipfile

        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:experimentExport", args=(str(exp.pk),))
        response = client.get(url)
        with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
            data = json.loads(zf.read("experiment.json"))
        assert "experiment" in data
        assert "lists" in data

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an export of a nonexistent experiment."""
        url = reverse("experiments:experimentExport", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# experimentImport
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentImport:
    """Tests for the experimentImport view."""

    def test_get_renders_import_form(self, client):
        """Verify a GET to the import view returns status 200."""
        url = reverse("experiments:experimentImport")
        response = client.get(url)
        assert response.status_code == 200

    def test_post_with_invalid_form_rerenders_page(self, client):
        """Verify a POST with no file re-renders the import page with status 200."""
        url = reverse("experiments:experimentImport")
        response = client.post(url, {})
        assert response.status_code == 200

    def test_post_with_valid_file_calls_import_and_redirects(
        self, client, user, experiment_factory, mocker
    ):
        """Verify a POST with a valid ZIP file calls import_from_zip and redirects."""
        _simple_experiment(experiment_factory)
        mock_import = mocker.patch("experiments.views.import_from_zip")
        url = reverse("experiments:experimentImport")
        from django.core.files.uploadedfile import SimpleUploadedFile

        zip_content = b"PK\x05\x06" + b"\x00" * 18  # minimal ZIP end-of-central-dir
        file_obj = SimpleUploadedFile(
            "exp.zip", zip_content, content_type="application/zip"
        )
        response = client.post(url, {"import_file": file_obj})
        assert response.status_code == 302
        assert "/admin/experiments/experiment" in response["Location"]
        mock_import.assert_called_once()

    def test_import_warnings_are_shown(self, client, mocker):
        """Warnings returned by the import are shown as messages."""
        from django.contrib.messages import get_messages
        from django.core.files.uploadedfile import SimpleUploadedFile

        mocker.patch(
            "experiments.views.import_from_zip", return_value=["Choose an instrument."]
        )
        file_obj = SimpleUploadedFile("exp.zip", b"PK", content_type="application/zip")

        response = client.post(
            reverse("experiments:experimentImport"), {"import_file": file_obj}
        )

        assert [str(m) for m in get_messages(response.wsgi_request)] == [
            "Choose an instrument."
        ]


# ---------------------------------------------------------------------------
# informationPage
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestInformationPage:
    """Tests for the informationPage view."""

    def test_returns_200_for_valid_experiment(self, client, experiment_factory):
        """Verify the information page returns 200 for a valid experiment."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:informationPage", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 200
        assert b"OK" in response.content

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:informationPage", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# browserCheck
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestBrowserCheck:
    """Tests for the browserCheck view."""

    def test_returns_200_for_valid_experiment(self, client, experiment_factory):
        """Verify the browser check page returns 200 for a valid experiment."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:browserCheck", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 200

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:browserCheck", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# consentForm
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestConsentForm:
    """Tests for the consentForm view."""

    def test_returns_200_for_valid_experiment(self, client, experiment_factory):
        """Verify the consent form returns 200 for a valid experiment."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:consentForm", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 200

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:consentForm", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# consentFormSubmit
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestConsentFormSubmit:
    """Tests for the consentFormSubmit view."""

    def test_all_yes_answers_redirect_to_subject_form(
        self, client, experiment_factory, consent_question_factory
    ):
        """Verify answering all questions yes redirects to the subject form."""
        exp = _simple_experiment(experiment_factory)
        cq = consent_question_factory(experiment=exp)
        url = reverse("experiments:consentFormSubmit", args=(str(exp.pk),))
        response = client.post(url, {f"question_{cq.pk}": "yes"})
        assert response.status_code == 302
        assert (
            reverse("experiments:subjectForm", args=(str(exp.pk),))
            in response["Location"]
        )

    def test_no_answer_renders_consent_fail_page(
        self, client, experiment_factory, consent_question_factory
    ):
        """Verify answering any question no renders the consent fail template."""
        exp = _simple_experiment(experiment_factory)
        exp.consent_fail_page_tpl = "CONSENT_FAIL"
        exp.save()
        cq = consent_question_factory(experiment=exp)
        url = reverse("experiments:consentFormSubmit", args=(str(exp.pk),))
        response = client.post(url, {f"question_{cq.pk}": "no"})
        assert response.status_code == 200
        assert b"CONSENT_FAIL" in response.content

    def test_no_consent_questions_redirects_to_subject_form(
        self, client, experiment_factory
    ):
        """Verify submitting with no consent questions redirects to the subject form."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:consentFormSubmit", args=(str(exp.pk),))
        response = client.post(url, {})
        assert response.status_code == 302
        assert (
            reverse("experiments:subjectForm", args=(str(exp.pk),))
            in response["Location"]
        )

    def test_invalid_form_missing_required_answer_rerenders_intro_page(
        self, client, experiment_factory, consent_question_factory
    ):
        """Verify a missing required answer re-renders the intro page."""
        exp = _simple_experiment(experiment_factory)
        exp.introduction_page_tpl = "INTRO_PAGE"
        exp.save()
        # Create a consent question (ChoiceField is required by default)
        consent_question_factory(experiment=exp)
        url = reverse("experiments:consentFormSubmit", args=(str(exp.pk),))
        # POST without any answer → form is invalid
        response = client.post(url, {})
        assert response.status_code == 200
        assert b"INTRO_PAGE" in response.content

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:consentFormSubmit", args=(str(uuid.uuid4()),))
        response = client.post(url, {})
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# subjectForm
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestSubjectForm:
    """Tests for the subjectForm view."""

    def test_returns_200_for_valid_experiment(self, client, experiment_factory):
        """Verify the subject form returns 200 for a valid experiment."""
        exp = _simple_experiment(experiment_factory)
        url = reverse("experiments:subjectForm", args=(str(exp.pk),))
        response = client.get(url)
        assert response.status_code == 200

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:subjectForm", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# subjectFormSubmit
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestSubjectFormSubmit:
    """Tests for the subjectFormSubmit view."""

    def _url(self, exp):
        """Return the subjectFormSubmit URL for the given experiment."""
        return reverse("experiments:subjectFormSubmit", args=(str(exp.pk),))

    def _base_post_data(self, extra=None):
        """Return a base POST dict with resolution and CAPTCHA fields."""
        data = {
            "resolution_w": "1920",
            "resolution_h": "1080",
            "cf-turnstile-response": "test-token",
        }
        if extra:
            data.update(extra)
        return data

    def test_valid_form_captcha_success_no_instrument_redirects(
        self, client, experiment_factory, mocker
    ):
        """Verify a valid CAPTCHA submission redirects to the experiment run."""
        exp = _simple_experiment(experiment_factory)
        mock_post = mocker.patch("experiments.captcha.requests.post")
        mock_post.return_value.json.return_value = {"success": True}
        response = client.post(self._url(exp), self._base_post_data())
        assert response.status_code == 302
        location = response["Location"]
        # recording_option is NON by default → experimentRun
        assert "run" in location

    def test_valid_form_captcha_success_with_instrument_redirects_to_cdi(
        self, client, experiment_factory, instrument_row_factory, mocker
    ):
        """Verify a valid submission with an instrument redirects to the CDI page."""
        exp = _simple_experiment(experiment_factory)
        exp.instrument = instrument_row_factory()
        exp.save()
        mock_post = mocker.patch("experiments.captcha.requests.post")
        mock_post.return_value.json.return_value = {"success": True}
        response = client.post(self._url(exp), self._base_post_data())
        assert response.status_code == 302
        assert "vocab" in response["Location"]

    @override_settings(CAPTCHA_PROVIDER="none")
    def test_captcha_bypassed_when_provider_is_none(self, client, experiment_factory):
        """Verify CAPTCHA is skipped entirely when provider is none."""
        exp = _simple_experiment(experiment_factory)
        response = client.post(self._url(exp), self._base_post_data())
        assert response.status_code == 302

    @override_settings(
        CAPTCHA_PROVIDER="turnstile",
        CLOUDFLARE_TURNSTILE_SITE_KEY="test-site",
        CLOUDFLARE_TURNSTILE_SECRET_KEY="test-secret",
    )
    def test_captcha_failure_renders_demographic_page(
        self, client, experiment_factory, mocker
    ):
        """Verify a CAPTCHA failure re-renders the demographic page."""
        exp = _simple_experiment(experiment_factory)
        exp.demographic_data_page_tpl = "DEMOG_PAGE"
        exp.save()
        mock_post = mocker.patch("experiments.captcha.requests.post")
        mock_post.return_value.json.return_value = {"success": False}
        response = client.post(self._url(exp), self._base_post_data())
        assert response.status_code == 200
        assert b"DEMOG_PAGE" in response.content

    def test_invalid_form_rerenders_demographic_page(
        self, client, experiment_factory, question_factory
    ):
        """Verify a missing required field re-renders the demographic page."""
        exp = _simple_experiment(experiment_factory)
        exp.demographic_data_page_tpl = "DEMOG_FORM"
        exp.save()
        question_factory(
            experiment=exp,
            question_type=exp_models.Question.TEXT,
            required=True,
        )
        # POST without the required question answer → form invalid
        response = client.post(
            self._url(exp),
            {"resolution_w": "0", "resolution_h": "0"},
        )
        assert response.status_code == 200
        assert b"DEMOG_FORM" in response.content

    def test_returns_404_for_nonexistent_experiment(self, client):
        """Verify a 404 is returned for an unknown experiment UUID."""
        url = reverse("experiments:subjectFormSubmit", args=(str(uuid.uuid4()),))
        response = client.post(url, {"resolution_w": "0", "resolution_h": "0"})
        assert response.status_code == 404

    def test_valid_form_creates_subject_data_record(
        self, client, experiment_factory, mocker
    ):
        """Verify a valid submission creates a SubjectData record in the database."""
        exp = _simple_experiment(experiment_factory)
        mock_post = mocker.patch("experiments.captcha.requests.post")
        mock_post.return_value.json.return_value = {"success": True}
        assert exp_models.SubjectData.objects.filter(experiment=exp).count() == 0
        client.post(self._url(exp), self._base_post_data())
        assert exp_models.SubjectData.objects.filter(experiment=exp).count() == 1


# ---------------------------------------------------------------------------
# experimentRun
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentRun:
    """Tests for the experimentRun view."""

    def _setup(
        self,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Build a minimal experiment+subject fixture and return (exp, listitem, sd)."""
        exp = _simple_experiment(experiment_factory)
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        trialitem_factory(blockitem=bi)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        return exp, li, sd

    def test_returns_200_for_valid_subject(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Verify the experiment run page returns 200 for a valid subject."""
        _, _, sd = self._setup(
            experiment_factory,
            listitem_factory,
            outerblock_factory,
            blockitem_factory,
            trialitem_factory,
            subjectdata_factory,
        )
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200

    def test_response_contains_trials_json(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Verify the response includes serialised trial JSON in the page content."""
        exp = _simple_experiment(experiment_factory)
        # Use a template that renders the trials context variable
        exp.experiment_page_tpl = "{{ trials }}"
        exp.save()
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        trialitem_factory(blockitem=bi)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200
        # The view serialises trials to JSON and injects it into the template context
        assert b"trial_id" in response.content

    def test_recovers_leftover_recordings_on_resume(
        self,
        client,
        monkeypatch,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Loading the run page recovers chunks the previous visit left unmerged."""
        _, _, sd = self._setup(
            experiment_factory,
            listitem_factory,
            outerblock_factory,
            blockitem_factory,
            trialitem_factory,
            subjectdata_factory,
        )
        calls = []
        monkeypatch.setattr(
            "experiments.views.recover_recordings",
            lambda subject, **kwargs: calls.append((subject.pk, kwargs)),
        )
        client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert calls == [(sd.pk, {})]

    def test_returns_404_for_nonexistent_subject(self, client):
        """Verify a 404 is returned for an unknown run UUID."""
        url = reverse("experiments:experimentRun", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404

    def test_assigns_list_item_when_subject_has_none(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
    ):
        """Verify a list item is assigned on first run when the subject has none."""
        exp = _simple_experiment(experiment_factory)
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        trialitem_factory(blockitem=bi)
        # Create SubjectData with no listitem directly
        sd = exp_models.SubjectData.objects.create(
            id=str(uuid.uuid4()), experiment=exp, participant_id=1
        )
        assert sd.listitem is None
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200
        sd.refresh_from_db()
        assert sd.listitem is not None

    def test_redirects_to_error_when_experiment_has_no_lists(
        self, client, experiment_factory
    ):
        """Verify a redirect to experimentError when no list items exist."""
        exp = _simple_experiment(experiment_factory)
        # Subject with no listitem and experiment has no list items
        sd = exp_models.SubjectData.objects.create(
            id=str(uuid.uuid4()), experiment=exp, participant_id=1
        )
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 302
        assert (
            reverse("experiments:experimentError", args=(sd.pk,))
            in response["Location"]
        )

    def test_skips_completed_trials(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
        trialresult_factory,
    ):
        """Verify already-completed trials are excluded from the run response."""
        exp = _simple_experiment(experiment_factory)
        exp.experiment_page_tpl = "{% autoescape off %}{{ trials }}{% endautoescape %}"
        exp.save()
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        ti = trialitem_factory(blockitem=bi)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        # Mark trial as already completed
        trialresult_factory(subject=sd, trialitem=ti)
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200
        # The only trial is completed, so there is nothing left to present
        assert json.loads(response.content.decode())["trial"] is None

    def test_randomised_inner_blocks_does_not_crash(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Verify randomised inner blocks do not cause an error during run."""
        exp = _simple_experiment(experiment_factory)
        li = listitem_factory(experiment=exp)
        ob = exp_models.OuterBlockItem.objects.create(
            listitem=li, outer_block_name="OB", position=1, randomise_inner_blocks=True
        )
        bi = blockitem_factory(outerblock=ob)
        trialitem_factory(blockitem=bi)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200

    def test_randomised_trials_within_block_does_not_crash(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        subjectdata_factory,
        trialitem_factory,
    ):
        """Verify randomised trials within a block do not cause an error during run."""
        exp = _simple_experiment(experiment_factory)
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = exp_models.BlockItem.objects.create(
            outerblockitem=ob, label="RandomBlock", position=1, randomise_trials=True
        )
        trialitem_factory(blockitem=bi, position=1)
        trialitem_factory(blockitem=bi, label="Trial2", code="C2", position=2)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        response = client.get(reverse("experiments:experimentRun", args=(sd.pk,)))
        assert response.status_code == 200


# ---------------------------------------------------------------------------
# storeResult
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestStoreResult:
    """Tests for the storeResult view."""

    def _post_data(self, trial_item):
        """Return a valid POST payload for storeResult with the given trial item."""
        return {
            "trialitem": str(trial_item.pk),
            "start_time": "0.0",
            "end_time": "1.5",
            "key_pressed": "a",
            "trial_number": "1",
            "resolution_w": "1920",
            "resolution_h": "1080",
            "webgazer_data": "[]",
        }

    def test_post_creates_trial_result_and_returns_json(
        self, client, subjectdata_factory, trialitem_factory
    ):
        """Verify a valid POST creates a TrialResult and returns a JSON resultId."""
        sd = subjectdata_factory()
        ti = trialitem_factory()
        url = reverse("experiments:storeResult", args=(sd.pk,))
        response = client.post(url, self._post_data(ti))
        assert response.status_code == 200
        data = json.loads(response.content)
        assert "resultId" in data
        assert exp_models.TrialResult.objects.filter(subject=sd).count() == 1

    def test_post_stores_correct_fields(
        self, client, subjectdata_factory, trialitem_factory
    ):
        """Verify the stored TrialResult has the correct field values from the POST."""
        sd = subjectdata_factory()
        ti = trialitem_factory()
        url = reverse("experiments:storeResult", args=(sd.pk,))
        client.post(url, self._post_data(ti))
        tr = exp_models.TrialResult.objects.get(subject=sd)
        assert tr.trialitem == ti
        assert tr.key_pressed == "a"
        assert tr.trial_number == 1
        assert tr.resolution_w == 1920
        assert tr.resolution_h == 1080

    def test_get_returns_405(self, client, subjectdata_factory):
        """Verify a GET to storeResult returns 405 Method Not Allowed."""
        sd = subjectdata_factory()
        url = reverse("experiments:storeResult", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 405

    def test_nonexistent_subject_returns_404(self, client, trialitem_factory):
        """Verify a POST with an unknown run UUID returns 404."""
        run_uuid = str(uuid.uuid4())
        ti = trialitem_factory()
        url = reverse("experiments:storeResult", args=(run_uuid,))
        response = client.post(url, self._post_data(ti))
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# experimentPause
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentPause:
    """Tests for the experimentPause view."""

    def test_get_renders_pause_page(
        self, client, subjectdata_factory, experiment_factory, listitem_factory
    ):
        """Verify the pause page renders the pause template content."""
        exp = _simple_experiment(experiment_factory)
        exp.pause_page_tpl = "PAUSE_CONTENT"
        exp.save()
        li = listitem_factory(experiment=exp)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        url = reverse("experiments:experimentPause", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 200
        assert b"PAUSE_CONTENT" in response.content

    @pytest.mark.parametrize(
        ("target", "number", "done", "expected", "expected_number"),
        [
            pytest.param("t1", "7", (), "t1", 7, id="first-trial-no-prior-results"),
            pytest.param("t2", "7", ("t1",), "t2", 7, id="regular-trial"),
            pytest.param("ag", "1", ("t1",), "ag", 1, id="attention-getter"),
            pytest.param("foreign", "7", (), "t1", 1, id="other-list-falls-back"),
            pytest.param("abc", "7", (), "t1", 1, id="non-int-trialitem-falls-back"),
            pytest.param("t2", "abc", (), "t1", 1, id="non-int-number-falls-back"),
            pytest.param("t2", "0", (), "t1", 1, id="non-positive-number-falls-back"),
            pytest.param(
                "t2", "2147483648", (), "t1", 1, id="overflowing-number-falls-back"
            ),
            pytest.param(None, None, (), "t1", 1, id="missing-params-fall-back"),
            pytest.param(None, None, ("t1",), "t2", 2, id="fallback-skips-completed"),
            pytest.param(None, None, ("t1", "t2"), None, None, id="nothing-pending"),
            pytest.param("t1", "7", "no-list", None, None, id="no-list"),
            pytest.param(None, None, "no-list", None, None, id="no-list-no-params"),
        ],
    )
    def test_pause_records_trial_on_screen(
        self,
        client,
        trialitem_factory,
        attention_getter_factory,
        subjectdata_factory,
        trialresult_factory,
        target,
        number,
        done,
        expected,
        expected_number,
    ):
        """Verify the PAUSE row points at the (validated) trial on screen."""
        t1 = trialitem_factory(label="T1", code="C1", position=1)
        t2 = trialitem_factory(
            blockitem=t1.blockitem, label="T2", code="C2", position=2
        )
        items = {"t1": t1, "t2": t2, "ag": attention_getter_factory(t1)}
        items["foreign"] = trialitem_factory()
        listitem = t1.blockitem.outerblockitem.listitem
        sd = subjectdata_factory(experiment=listitem.experiment, listitem=listitem)
        if done == "no-list":
            sd.listitem = None
            sd.save()
            done = ()
        for name in done:
            trialresult_factory(subject=sd, trialitem=items[name])
        params = {}
        if target is not None:
            params["trialitem"] = items[target].pk if target in items else target
        if number is not None:
            params["trial_number"] = number

        client.get(reverse("experiments:experimentPause", args=(sd.pk,)), params)

        rows = exp_models.TrialResult.objects.filter(subject=sd, key_pressed="PAUSE")
        if expected is None:
            assert not rows.exists()
        else:
            (row,) = rows
            assert (row.trialitem, row.trial_number) == (
                items[expected],
                expected_number,
            )

    def test_post_passes_trial_id_to_context(
        self,
        client,
        experiment_factory,
        listitem_factory,
        subjectdata_factory,
        trialitem_factory,
        trialresult_factory,
    ):
        """Verify the trial_id context variable is rendered in the pause page."""
        exp = _simple_experiment(experiment_factory)
        exp.pause_page_tpl = "{{ trial_id }}"
        exp.save()
        li = listitem_factory(experiment=exp)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        ti = trialitem_factory()
        trialresult_factory(subject=sd, trialitem=ti)
        url = reverse("experiments:experimentPause", args=(sd.pk,))
        response = client.post(url, {"trialitem": str(ti.pk)})
        assert str(ti.pk).encode() in response.content

    def test_returns_404_for_nonexistent_subject(self, client):
        """Verify a 404 is returned for an unknown run UUID on the pause page."""
        url = reverse("experiments:experimentPause", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# experimentError
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentError:
    """Tests for the experimentError view."""

    def test_returns_200_and_renders_error_template(
        self, client, experiment_factory, subjectdata_factory, listitem_factory
    ):
        """Verify the error page returns 200 and renders the error template."""
        exp = _simple_experiment(experiment_factory)
        exp.error_page_tpl = "ERROR_CONTENT"
        exp.save()
        li = listitem_factory(experiment=exp)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        url = reverse("experiments:experimentError", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 200
        assert b"ERROR_CONTENT" in response.content

    def test_returns_404_for_nonexistent_subject(self, client):
        """Verify a 404 is returned for an unknown run UUID on the error page."""
        url = reverse("experiments:experimentError", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# experimentEnd
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExperimentEnd:
    """Tests for the experimentEnd (thank-you) view."""

    def test_renders_thank_you_page_when_subject_has_no_listitem(
        self, client, experiment_factory
    ):
        """Verify the thank-you page is shown when the subject has no list item."""
        exp = _simple_experiment(experiment_factory)
        exp.thank_you_page_tpl = "THANK_YOU"
        exp.save()
        sd = exp_models.SubjectData.objects.create(
            id=str(uuid.uuid4()), experiment=exp, participant_id=1
        )
        url = reverse("experiments:experimentEnd", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 200
        assert b"THANK_YOU" in response.content

    def test_renders_thank_you_page_when_all_trials_completed(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
        trialresult_factory,
    ):
        """Verify the thank-you template is rendered when all trials are complete."""
        exp = _simple_experiment(experiment_factory)
        exp.thank_you_page_tpl = "THANK_YOU_COMPLETE"
        exp.thank_you_abort_page_tpl = "THANK_YOU_ABORT"
        exp.save()
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        ti = trialitem_factory(blockitem=bi)
        sd = subjectdata_factory(experiment=exp, listitem=li)
        trialresult_factory(subject=sd, trialitem=ti)
        url = reverse("experiments:experimentEnd", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 200
        assert b"THANK_YOU_COMPLETE" in response.content
        assert b"THANK_YOU_ABORT" not in response.content

    def test_renders_abort_page_when_trials_incomplete(
        self,
        client,
        experiment_factory,
        listitem_factory,
        outerblock_factory,
        blockitem_factory,
        trialitem_factory,
        subjectdata_factory,
    ):
        """Verify the abort template is rendered when not all trials are completed."""
        exp = _simple_experiment(experiment_factory)
        exp.thank_you_abort_page_tpl = "THANK_YOU_ABORT"
        exp.save()
        li = listitem_factory(experiment=exp)
        ob = outerblock_factory(listitem=li)
        bi = blockitem_factory(outerblock=ob)
        trialitem_factory(blockitem=bi)  # 1 trial, 0 completed
        sd = subjectdata_factory(experiment=exp, listitem=li)
        url = reverse("experiments:experimentEnd", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 200
        assert b"THANK_YOU_ABORT" in response.content

    def test_returns_404_for_nonexistent_subject(self, client):
        """Verify a 404 is returned for an unknown run UUID on the end page."""
        url = reverse("experiments:experimentEnd", args=(str(uuid.uuid4()),))
        response = client.get(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# deleteSubject
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestDeleteSubject:
    """Tests for the deleteSubject view."""

    def test_post_deletes_subject_and_returns_204(self, client, subjectdata_factory):
        """Verify a POST to deleteSubject removes the subject and returns 204."""
        sd = subjectdata_factory()
        run_uuid = sd.pk
        url = reverse("experiments:deleteSubject", args=(run_uuid,))
        response = client.post(url)
        assert response.status_code == 204
        assert not exp_models.SubjectData.objects.filter(pk=run_uuid).exists()

    def test_get_returns_405(self, client, subjectdata_factory):
        """Verify a GET to deleteSubject returns 405 Method Not Allowed."""
        sd = subjectdata_factory()
        url = reverse("experiments:deleteSubject", args=(sd.pk,))
        response = client.get(url)
        assert response.status_code == 405

    def test_returns_404_for_nonexistent_subject(self, client):
        """Verify a POST with an unknown run UUID returns 404."""
        url = reverse("experiments:deleteSubject", args=(str(uuid.uuid4()),))
        response = client.post(url)
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestIndex:
    """Tests for the index view."""

    def test_index_renders(self, client):
        """Verify the index page returns 200 and uses the expected template."""
        response = client.get(reverse("experiments:index"))
        assert response.status_code == 200
        assert "experiments/index.html" in [t.name for t in response.templates]
