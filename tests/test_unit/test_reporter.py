"""Unit tests that cover reporter.py behaviour."""

import importlib
import pathlib
from datetime import timedelta
from types import SimpleNamespace
from zipfile import ZipFile as _RealZipFile

import pytest

# module under test
rpt = importlib.import_module("experiments.reporter")

# ---------------------------------------------------------------------------
# Sample data derived from the reference participant xlsx
# ---------------------------------------------------------------------------

_SAMPLE_XLSX = (
    pathlib.Path(__file__).parent.parent
    / "data"
    / "13_eye-tracking_test_20231006_4806daaa62534cab8d58fc441e442471.xlsx"
)

# Minimal calibration webgazer_data in the sample xlsx's format:
#   [0]  - validation summary dict (includes "trial_type" dropped by the reporter)
#   [1:] - individual gaze samples {t, x, y}
_CALIBRATION_WEBGAZER_DATA = [
    # webgazer_data[0]: validation summary in dict-of-arrays format (one entry per
    # gaze sample collected at the calibration target).  The reporter reads this with
    # pd.read_json and then drops "trial_type".
    {
        "trial_type": [
            "webgazer_calibrate",
            "webgazer_calibrate",
            "webgazer_calibrate",
        ],
        "x": [995.0225736782604, 991.6243043637024, 993.645883309357],
        "y": [601.6824880372583, 573.7935240063534, 576.4765554663201],
        "accuracy": [123.8960048500634, 123.8960048500634, 123.8960048500634],
        "target_x": [864, 864, 864],
        "target_y": [540, 540, 540],
        "precision_rms": [46.32411013388716, 46.32411013388716, 46.32411013388716],
        "precision_perc": [77, 77, 77],
        "precision_sd_x": [52.7248043692667, 52.7248043692667, 52.7248043692667],
        "precision_sd_y": [57.78888731895658, 57.78888731895658, 57.78888731895658],
    },
    # webgazer_data[1:]: individual gaze samples
    {"t": 32.6, "x": 511, "y": 504},
    {"t": 74.3, "x": 739, "y": 586},
    {"t": 107.9, "x": 872, "y": 630},
]


def _xlsx_sheet_columns(sheet_index):
    """Return header row column names from the given 1-based sheet.

    Reads the xlsx as a zip of XML to avoid an openpyxl dependency.
    """
    import xml.etree.ElementTree as ET

    ns = {"ss": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with _RealZipFile(_SAMPLE_XLSX) as zf:
        shared = []
        with zf.open("xl/sharedStrings.xml") as f:
            for si in ET.parse(f).getroot().findall("ss:si", ns):
                t = si.find(".//ss:t", ns)
                shared.append(t.text if t is not None else "")
        with zf.open(f"xl/worksheets/sheet{sheet_index}.xml") as f:
            first_row = ET.parse(f).getroot().findall(".//ss:row", ns)[0]
            return [
                shared[int(c.find("ss:v", ns).text)]
                for c in first_row.findall("ss:c", ns)
            ]


class DummyZipFile:
    """Stub for zipfile.ZipFile that records written entries without filesystem IO."""

    def __init__(self, *_, **__):
        """Initialise with an empty list to track written entries."""
        self.written = []

    def write(self, *args, **kwargs):
        """Record the write call arguments."""
        self.written.append((args, kwargs))

    def close(self):
        """No-op close."""
        pass


class DummyDF:
    """Stub for pd.DataFrame that records to_excel calls without writing files."""

    def __init__(self, data=None, columns=None):
        """Track to_excel calls with optional data and columns."""
        # store so tests can inspect
        self.data = data
        self.columns = columns
        self.saved = {"to_excel": False}

    def to_excel(self, *_, **__):
        """Record that to_excel was called."""
        self.saved["to_excel"] = True

    @staticmethod
    def from_dict(d, **__):
        """Return a DummyDF wrapping the given dict."""
        return DummyDF(data=d)


class DummyExcelWriter:
    """Stub for pd.ExcelWriter that discards all operations."""

    def __init__(self, *_, **__):
        """Initialise with no state."""
        pass

    def close(self):
        """No-op close."""
        pass


def make_reporter(monkeypatch, tmp_path, experiment):
    """Construct a Reporter instance with heavy IO monkeypatched away."""
    monkeypatch.setattr(
        rpt, "settings", SimpleNamespace(REPORTS_ROOT=str(tmp_path)), raising=False
    )
    monkeypatch.setattr(
        "experiments.reporter.zipfile.ZipFile", DummyZipFile, raising=True
    )
    monkeypatch.setattr("experiments.reporter.pd.DataFrame", DummyDF, raising=True)
    return rpt.Reporter(experiment)


@pytest.fixture
def reporter(monkeypatch, tmp_path, experiment_factory):
    """Return a Reporter with IO patched away, backed by a real DB experiment."""
    exp = experiment_factory(exp_name="rpt-test")
    return make_reporter(monkeypatch, tmp_path, exp)


# ---------------------------------------------------------------------------
# __init__
# ---------------------------------------------------------------------------


def test_reporter_init(monkeypatch, tmp_path, experiment_factory):
    """__init__ sets output paths correctly and wraps a zipfile."""
    exp = experiment_factory(exp_name="myexp")
    rep = make_reporter(monkeypatch, tmp_path, exp)

    assert rep.output_folder == str(tmp_path)
    assert rep.output_file == "results_myexp.zip"
    assert isinstance(rep.zip_file, DummyZipFile)


# ---------------------------------------------------------------------------
# calc_trial_duration
# ---------------------------------------------------------------------------


def test_calc_trial_duration_numeric(reporter):
    """Returns the string difference for valid float start/end times."""
    assert reporter.calc_trial_duration(1.5, 4.0) == str(4.0 - 1.5)


def test_calc_trial_duration_missing(reporter):
    """Returns an empty string when either time is None."""
    assert reporter.calc_trial_duration(None, None) == ""


# ---------------------------------------------------------------------------
# calc_roi_response
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "result_coords,expected",
    [
        ([10, 10], "(1,1)"),  # top-left quadrant
        ([99, 99], "(2,2)"),  # bottom-right quadrant
        ([50, 50], "(1,1)"),  # on boundary; x=50 satisfies c >= 50 at index 1 -> col 1
        ([0, 0], "(0,0)"),  # origin
        ([200, 200], "(0,0)"),  # beyond screen edge → off-screen
        ([-10, -10], "(0,0)"),  # out of negative bounds
        ([100, 50], "(1,0)"),  # right edge (WebGazer clamp) → off-screen column
        ([], ""),  # required length 2 but empty
        ([10], ""),  # required length 2 but only one coordinate
    ],
)
def test_calc_roi_response(reporter, result_coords, expected):
    """Tests calc_roi_response with various coordinate inputs."""
    trial_result = SimpleNamespace(
        resolution_w=100,
        resolution_h=100,
        trialitem=SimpleNamespace(grid_row=2, grid_col=2),
    )
    assert reporter.calc_roi_response(trial_result, result_coords) == expected


# ---------------------------------------------------------------------------
# create_subject_worksheet
# ---------------------------------------------------------------------------


def test_create_subject_worksheet(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
    consent_question_factory,
    question_factory,
):
    """create_subject_worksheet returns a DummyDF whose data contains expected keys,
    including consent-question and age-question entries.
    """
    exp = experiment_factory(exp_name="ws-test")
    subject = subjectdata_factory(experiment=exp)
    consent_question_factory(text="Agree?", experiment=exp, position=0)
    age_q = question_factory(
        text="DOB",
        question_type=rpt.Question.AGE,
        experiment=exp,
        position=0,
    )
    from experiments.models import AnswerText

    AnswerText.objects.create(question=age_q, subject_data=subject, body="2020-01-01")

    rep = make_reporter(monkeypatch, tmp_path, exp)
    df = rep.create_subject_worksheet(subject)

    assert isinstance(df, DummyDF)
    assert "Report Date" in df.data
    assert "Experiment Name" in df.data
    assert "Participant UUID" in df.data
    # CDI keys are always present even when no CdiResult objects exist
    assert "Babylex CDI estimate" in df.data
    # consent question key uses 1-based position prefix
    assert "1. Agree?" in df.data
    # age answer key uses 1-based position prefix
    assert "1. DOB" in df.data


@pytest.mark.parametrize(
    "width,height,expected",
    [
        pytest.param(1920, 1080, "16:9", id="landscape"),
        pytest.param(1080, 1920, "9:16", id="portrait"),
        pytest.param(1728, 1117, "1728:1117", id="coprime"),
        pytest.param(0, 0, "0:0", id="unknown"),
    ],
)
def test_create_subject_worksheet_aspect_ratio(
    monkeypatch, tmp_path, subjectdata_factory, width, height, expected
):
    """Aspect Ratio reads width:height, reduced."""
    subject = subjectdata_factory()
    subject.resolution_w, subject.resolution_h = width, height
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    assert rep.create_subject_worksheet(subject).data["Aspect Ratio"] == expected


def test_create_subject_worksheet_propagates_missing_answer(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
    question_factory,
):
    """ObjectDoesNotExist from a missing answer subclass row is logged and re-raised."""
    from django.core.exceptions import ObjectDoesNotExist

    from experiments.models import AnswerText

    exp = experiment_factory(exp_name="err-test")
    subject = subjectdata_factory(experiment=exp)
    question_factory(
        text="Q", question_type=rpt.Question.TEXT, experiment=exp, position=0
    )
    AnswerText.objects.create(
        question=rpt.Question.objects.get(experiment=exp),
        subject_data=subject,
        body="x",
    )
    monkeypatch.setattr(
        rpt.AnswerText.objects,
        "get",
        lambda **_: (_ for _ in ()).throw(ObjectDoesNotExist()),
    )

    rep = make_reporter(monkeypatch, tmp_path, exp)
    with pytest.raises(ObjectDoesNotExist):
        rep.create_subject_worksheet(subject)


# ---------------------------------------------------------------------------
# create_trial_worksheet / create_webgazer_worksheet  (empty datasets)
# ---------------------------------------------------------------------------


def test_create_trial_worksheet_empty(monkeypatch, tmp_path, subjectdata_factory):
    """create_trial_worksheet returns a DummyDF when there are no TrialResult rows."""
    subject = subjectdata_factory()
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    df = rep.create_trial_worksheet(subject)
    assert isinstance(df, DummyDF)


def test_create_webgazer_worksheet_empty(monkeypatch, tmp_path, subjectdata_factory):
    """create_webgazer_worksheet returns a (webgazer, validation) pair of DummyDFs
    when there are no gaze results.
    """
    subject = subjectdata_factory()
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    webgazer, validation = rep.create_webgazer_worksheet(subject)
    assert isinstance(webgazer, DummyDF)
    assert isinstance(validation, DummyDF)


# ---------------------------------------------------------------------------
# create_report
# ---------------------------------------------------------------------------


def _patch_create_report(monkeypatch, rep, subject):
    """Monkeypatch the heavy parts of create_report for a single subject."""
    monkeypatch.setattr(rep, "create_subject_worksheet", lambda _: DummyDF({"k": "v"}))
    monkeypatch.setattr(
        rep, "create_trial_worksheet", lambda _: DummyDF([], columns=rep.trial_columns)
    )
    monkeypatch.setattr(
        rep,
        "create_webgazer_worksheet",
        lambda _: rpt.WebgazerSheets(DummyDF([]), DummyDF([])),
    )
    monkeypatch.setattr(rpt.pd, "ExcelWriter", DummyExcelWriter, raising=False)
    monkeypatch.setattr(
        "experiments.reporter.SubjectData",
        SimpleNamespace(objects=SimpleNamespace(filter=lambda **_: [subject])),
        raising=False,
    )


def test_create_report_returns_path_in_reports_root(
    monkeypatch, tmp_path, subjectdata_factory
):
    """create_report returns a path string located inside REPORTS_ROOT."""
    subject = subjectdata_factory()
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    _patch_create_report(monkeypatch, rep, subject)

    out = rep.create_report()
    assert isinstance(out, str)
    assert str(tmp_path) in out


def test_create_report_recovers_leftover_recordings_first(
    monkeypatch, tmp_path, subjectdata_factory
):
    """Chunks left by participants who never resumed are attached before reporting.

    Only chunks untouched for 10 minutes are recovered, so a participant who is
    still uploading keeps their merge request.
    """
    subject = subjectdata_factory()
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    _patch_create_report(monkeypatch, rep, subject)
    calls = []
    monkeypatch.setattr(
        rpt,
        "recover_recordings",
        lambda s, **kwargs: calls.append((s.pk, kwargs)),
    )
    monkeypatch.setattr(
        rep, "create_trial_worksheet", lambda _: calls.append("trials") or DummyDF([])
    )

    rep.create_report()

    assert calls == [(subject.pk, {"min_age": timedelta(minutes=10)}), "trials"]


def test_create_report_zip_contains_xlsx(monkeypatch, tmp_path, subjectdata_factory):
    """create_report writes at least one .xlsx workbook into the zip archive."""
    subject = subjectdata_factory()
    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    _patch_create_report(monkeypatch, rep, subject)

    rep.create_report()

    arcnames = [entry[0][1] for entry in rep.zip_file.written]
    assert any(name.endswith(".xlsx") for name in arcnames)


def test_create_report_includes_eye_tracking_worksheets(
    monkeypatch, tmp_path, subjectdata_factory
):
    """create_report calls create_webgazer_worksheet when recording_option is 'EYE'."""
    subject = subjectdata_factory()
    subject.experiment.recording_option = "EYE"
    subject.experiment.save()

    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    webgazer_called = []

    def fake_webgazer(s):
        webgazer_called.append(s)
        return rpt.WebgazerSheets(DummyDF([]), DummyDF([]))

    monkeypatch.setattr(rep, "create_subject_worksheet", lambda _: DummyDF({"k": "v"}))
    monkeypatch.setattr(
        rep, "create_trial_worksheet", lambda _: DummyDF([], columns=rep.trial_columns)
    )
    monkeypatch.setattr(rep, "create_webgazer_worksheet", fake_webgazer)
    monkeypatch.setattr(rpt.pd, "ExcelWriter", DummyExcelWriter, raising=False)
    monkeypatch.setattr(
        "experiments.reporter.SubjectData",
        SimpleNamespace(objects=SimpleNamespace(filter=lambda **_: [subject])),
        raising=False,
    )

    rep.create_report()
    assert len(webgazer_called) == 1


# ---------------------------------------------------------------------------
# __init__ -- webcam directory creation (line 87)
# ---------------------------------------------------------------------------


def test_reporter_init_creates_webcam_dir(monkeypatch, tmp_path, experiment_factory):
    """__init__ calls os.makedirs('webcam') when the webcam directory does not exist."""
    makedirs_calls = []
    orig_makedirs = rpt.os.makedirs

    def tracking_makedirs(path, *args, **kwargs):
        makedirs_calls.append(path)
        if path != "webcam":
            orig_makedirs(path, *args, **kwargs)

    monkeypatch.setattr(rpt.os.path, "exists", lambda p: p != "webcam")
    monkeypatch.setattr(rpt.os, "makedirs", tracking_makedirs)
    monkeypatch.setattr(
        rpt, "settings", SimpleNamespace(REPORTS_ROOT=str(tmp_path)), raising=False
    )
    monkeypatch.setattr(
        "experiments.reporter.zipfile.ZipFile", DummyZipFile, raising=True
    )
    monkeypatch.setattr("experiments.reporter.pd.DataFrame", DummyDF, raising=True)

    rpt.Reporter(experiment_factory(exp_name="webcam-test"))
    assert "webcam" in makedirs_calls


# ---------------------------------------------------------------------------
# create_subject_worksheet -- question type branches (lines 158-194)
# ---------------------------------------------------------------------------


def test_create_subject_worksheet_question_types(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
    question_factory,
):
    """create_subject_worksheet includes string values for TEXT, INTEGER, RADIO,
    SELECT, and SELECT_MULTIPLE question types.
    """
    from experiments.models import (
        AnswerInteger,
        AnswerRadio,
        AnswerSelect,
        AnswerSelectMultiple,
        AnswerText,
    )

    exp = experiment_factory(exp_name="qtypes-test")
    subject = subjectdata_factory(experiment=exp)

    q_text = question_factory(
        text="Name", question_type=rpt.Question.TEXT, experiment=exp, position=0
    )
    AnswerText.objects.create(question=q_text, subject_data=subject, body="Alice")

    q_int = question_factory(
        text="Count", question_type=rpt.Question.INTEGER, experiment=exp, position=1
    )
    AnswerInteger.objects.create(question=q_int, subject_data=subject, body=5)

    q_radio = question_factory(
        text="Choice", question_type=rpt.Question.RADIO, experiment=exp, position=2
    )
    AnswerRadio.objects.create(question=q_radio, subject_data=subject, body="Option A")

    q_select = question_factory(
        text="City", question_type=rpt.Question.SELECT, experiment=exp, position=3
    )
    AnswerSelect.objects.create(question=q_select, subject_data=subject, body="London")

    q_multi = question_factory(
        text="Tags",
        question_type=rpt.Question.SELECT_MULTIPLE,
        experiment=exp,
        position=4,
    )
    AnswerSelectMultiple.objects.create(
        question=q_multi, subject_data=subject, body="a,b"
    )

    rep = make_reporter(monkeypatch, tmp_path, exp)
    df = rep.create_subject_worksheet(subject)

    assert df.data["1. Name"] == "Alice"
    assert df.data["2. Count"] == "5"
    assert df.data["3. Choice"] == "Option A"
    assert df.data["4. City"] == "London"
    assert df.data["5. Tags"] == "a,b"


@pytest.mark.parametrize("body", [None, ""])
def test_create_subject_worksheet_age_blank_body(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
    question_factory,
    body,
):
    """AGE question with an AnswerText row whose body is None or empty string
    leaves the reported value as an empty string rather than crashing.
    """
    from experiments.models import AnswerText

    exp = experiment_factory(exp_name="age-blank-test")
    subject = subjectdata_factory(experiment=exp)
    q_age = question_factory(
        text="DOB",
        question_type=rpt.Question.AGE,
        experiment=exp,
        position=0,
    )
    AnswerText.objects.create(question=q_age, subject_data=subject, body=body)

    rep = make_reporter(monkeypatch, tmp_path, exp)
    df = rep.create_subject_worksheet(subject)

    assert df.data["1. DOB"] == ""


def test_create_subject_worksheet_age_integer_fallback(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
    question_factory,
):
    """When an AGE question has no AnswerText,
    falls back to reading AnswerInteger. Older versions
    used to store age questions as AnswerInteger, with
    the age in months as an integer.
    """
    from experiments.models import AnswerInteger

    exp = experiment_factory(exp_name="age-int-test")
    subject = subjectdata_factory(experiment=exp)
    q_age = question_factory(
        text="Age months",
        question_type=rpt.Question.AGE,
        experiment=exp,
        position=0,
    )
    AnswerInteger.objects.create(question=q_age, subject_data=subject, body=24)

    rep = make_reporter(monkeypatch, tmp_path, exp)
    df = rep.create_subject_worksheet(subject)
    assert df.data["1. Age months"] == "24"


# ---------------------------------------------------------------------------
# create_subject_worksheet -- CdiResult loop (lines 203-204)
# ---------------------------------------------------------------------------


def test_create_subject_worksheet_cdi_results(
    monkeypatch,
    tmp_path,
    experiment_factory,
    subjectdata_factory,
):
    """CdiResult entries appear as individual keys in the subject worksheet data."""
    from experiments.models import CdiResult

    exp = experiment_factory(exp_name="cdi-test")
    subject = subjectdata_factory(experiment=exp)
    CdiResult.objects.create(subject=subject, given_label="dog", response=True)

    rep = make_reporter(monkeypatch, tmp_path, exp)
    df = rep.create_subject_worksheet(subject)
    assert "dog" in df.data
    assert df.data["dog"] is True


# ---------------------------------------------------------------------------
# create_trial_worksheet -- loop body (lines 232-283)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "webcam_file,expected_writes",
    [
        pytest.param("rec.webm", [(("webcam/rec.webm", "rec.webm"), {})], id="file"),
        pytest.param(None, [], id="none"),
        pytest.param("", [], id="empty"),
    ],
)
def test_create_trial_worksheet_with_one_result(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    outerblock_factory,
    blockitem_factory,
    trialitem_factory,
    webcam_file,
    expected_writes,
):
    """create_trial_worksheet processes a TrialResult row and adds its recording,
    if it has one, to the zip archive.
    """
    from django.core.files.base import ContentFile
    from filer.models.filemodels import File as FilerFile

    from experiments.models import TrialResult

    def _make_filer_file(filename):
        f = FilerFile(original_filename=filename)
        f.file.save(filename, ContentFile(b""), save=True)
        return f

    subject = subjectdata_factory()
    outerblock = outerblock_factory(listitem=subject.listitem)
    blockitem = blockitem_factory(outerblock=outerblock)
    trialitem = trialitem_factory(blockitem=blockitem)
    trialitem.visual_file = _make_filer_file("test-image.png")
    trialitem.save()
    TrialResult.objects.create(
        subject=subject, trialitem=trialitem, key_pressed="", webcam_file=webcam_file
    )

    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    df = rep.create_trial_worksheet(subject)

    assert isinstance(df, DummyDF)
    assert rep.zip_file.written == expected_writes


@pytest.mark.parametrize(
    "trial_type,expected",
    [
        pytest.param("REG", "Regular", id="regular"),
        pytest.param("CAL", "Eye-tracking calibration", id="calibration"),
        pytest.param("AG", "Attention getter", id="attention-getter"),
    ],
)
def test_create_trial_worksheet_trial_type_column(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    outerblock_factory,
    blockitem_factory,
    trialitem_factory,
    trial_type,
    expected,
):
    """The Trial Type column holds the trial type's display name."""
    from experiments.models import TrialResult

    subject = subjectdata_factory()
    outerblock = outerblock_factory(listitem=subject.listitem)
    trialitem = trialitem_factory(blockitem=blockitem_factory(outerblock=outerblock))
    trialitem.trial_type = trial_type
    trialitem.save()
    TrialResult.objects.create(subject=subject, trialitem=trialitem, key_pressed="")

    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    df = rep.create_trial_worksheet(subject)

    assert df.data[0][rep.trial_columns.index("Trial Type")] == expected


# ---------------------------------------------------------------------------
# create_webgazer_worksheet -- skip branch and loop body (lines 313-350)
# ---------------------------------------------------------------------------


def test_create_webgazer_worksheet_skips_gaze_disabled(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    outerblock_factory,
    blockitem_factory,
    trialitem_factory,
):
    """TrialResult rows with record_gaze=False are skipped; returns empty DFs."""
    from experiments.models import TrialResult

    subject = subjectdata_factory()
    outerblock = outerblock_factory(listitem=subject.listitem)
    blockitem = blockitem_factory(outerblock=outerblock)
    trialitem = trialitem_factory(blockitem=blockitem)
    trialitem.record_gaze = False
    trialitem.save()
    TrialResult.objects.create(subject=subject, trialitem=trialitem, key_pressed="")

    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    webgazer, validation = rep.create_webgazer_worksheet(subject)
    assert isinstance(webgazer, DummyDF)
    assert isinstance(validation, DummyDF)


def test_create_webgazer_worksheet_non_calibration_trial(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    outerblock_factory,
    blockitem_factory,
    trialitem_factory,
):
    """create_webgazer_worksheet populates webgazer_data for a non-calibration trial.
    Expected columns are verified against the EyeTrackingData sheet of the sample xlsx.
    """
    import pandas as pd

    from experiments.models import TrialResult

    subject = subjectdata_factory()
    outerblock = outerblock_factory(listitem=subject.listitem)
    blockitem = blockitem_factory(outerblock=outerblock)
    trialitem = trialitem_factory(blockitem=blockitem)
    trialitem.record_gaze = True
    trialitem.trial_type = "REG"
    trialitem.save()
    TrialResult.objects.create(
        subject=subject,
        trialitem=trialitem,
        key_pressed="",
        webgazer_data=[{"x": 10, "y": 20, "t": 100}],
    )

    monkeypatch.setattr(
        rpt, "settings", SimpleNamespace(REPORTS_ROOT=str(tmp_path)), raising=False
    )
    monkeypatch.setattr(
        "experiments.reporter.zipfile.ZipFile", DummyZipFile, raising=True
    )
    rep = rpt.Reporter(subject.experiment)

    webgazer, validation = rep.create_webgazer_worksheet(subject)
    assert isinstance(webgazer, pd.DataFrame)
    assert list(webgazer.columns) == _xlsx_sheet_columns(3)  # EyeTrackingData
    assert isinstance(validation, pd.DataFrame)


def test_create_webgazer_worksheet_calibration_trial(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    outerblock_factory,
    blockitem_factory,
    trialitem_factory,
):
    """create_webgazer_worksheet splits calibration webgazer_data into a validation
    summary and gaze samples, and computes Gaze Area for a multi-cell grid.
    Output columns are verified against the sample xlsx.
    """
    import pandas as pd

    from experiments.models import TrialResult

    subject = subjectdata_factory()
    outerblock = outerblock_factory(listitem=subject.listitem)
    blockitem = blockitem_factory(outerblock=outerblock)
    trialitem = trialitem_factory(blockitem=blockitem)
    trialitem.record_gaze = True
    trialitem.trial_type = "CAL"
    trialitem.grid_row = 3
    trialitem.grid_col = 3
    trialitem.save()
    TrialResult.objects.create(
        subject=subject,
        trialitem=trialitem,
        key_pressed="",
        webgazer_data=_CALIBRATION_WEBGAZER_DATA,
        resolution_w=1728,
        resolution_h=1117,
    )

    monkeypatch.setattr(
        rpt, "settings", SimpleNamespace(REPORTS_ROOT=str(tmp_path)), raising=False
    )
    monkeypatch.setattr(
        "experiments.reporter.zipfile.ZipFile", DummyZipFile, raising=True
    )
    rep = rpt.Reporter(subject.experiment)

    webgazer, validation = rep.create_webgazer_worksheet(subject)
    assert isinstance(webgazer, pd.DataFrame)
    assert list(webgazer.columns) == _xlsx_sheet_columns(3)  # EyeTrackingData
    assert isinstance(validation, pd.DataFrame)
    assert list(validation.columns) == _xlsx_sheet_columns(4)  # EyeTrackingValidation


# ---------------------------------------------------------------------------
# calc_dwell / attention getter numbering
# ---------------------------------------------------------------------------


def _dwell_result(recording="EYE", record_gaze=True, is_calibration=False, key=""):
    samples = [{"x": 10, "y": 10, "t": t} for t in (0, 34, 68)]
    return SimpleNamespace(
        key_pressed=key,
        resolution_w=100,
        resolution_h=100,
        webgazer_data=samples,
        trialitem=SimpleNamespace(
            record_gaze=record_gaze,
            is_calibration=is_calibration,
            grid_row=1,
            grid_col=1,
            dwell_target=None,
            blockitem=SimpleNamespace(
                outerblockitem=SimpleNamespace(
                    listitem=SimpleNamespace(
                        experiment=SimpleNamespace(recording_option=recording)
                    )
                )
            ),
        ),
    )


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        pytest.param({}, 68, id="eye"),
        pytest.param({"recording": "ALL"}, 68, id="all"),
        pytest.param({"recording": "VID"}, "", id="video-only"),
        pytest.param({"record_gaze": False}, "", id="record-gaze-off"),
        pytest.param({"is_calibration": True}, "", id="calibration"),
        pytest.param({"key": "PAUSE"}, "", id="pause"),
    ],
)
def test_calc_dwell(reporter, kwargs, expected):
    """Dwell is reported for gaze-recorded, non-calibration, non-pause rows only."""
    assert reporter.calc_dwell(_dwell_result(**kwargs)) == expected


def test_trial_columns(reporter):
    """Trial columns are exactly these, in order (new columns go last)."""
    assert reporter.trial_columns == [
        "Outer Block",
        "Inner Block",
        "Randomized",
        "Trial Number",
        "Trial Label",
        "Trial Code",
        "Trial Type",
        "Visual Onset (ms)",
        "Audio Onset (ms)",
        "Visual Presented",
        "Audio Presented",
        "Max Duration (ms)",
        "User Input",
        "Response Keys",
        "Nrows",
        "Ncols",
        "Area Clicked (row,col)",
        "Response Time (ms)",
        "Record Media",
        "Webcam File",
        "Screen Width",
        "Screen Height",
        "Record Gaze",
        "Dwell (ms)",
    ]


@pytest.mark.django_db
def test_attention_getter_rows_keep_trial_numbers_unique(
    monkeypatch,
    tmp_path,
    subjectdata_factory,
    trialitem_factory,
    attention_getter_factory,
):
    """An AG row is kept and its shared trial number doesn't force ordinal numbering."""
    trial = trialitem_factory(label="T1")
    ag = attention_getter_factory(trial)
    listitem = trial.blockitem.outerblockitem.listitem
    sd = subjectdata_factory(experiment=listitem.experiment, listitem=listitem)
    for t in (trial, ag):
        rpt.TrialResult.objects.create(subject=sd, trialitem=t, trial_number=1)

    rep = make_reporter(monkeypatch, tmp_path, listitem.experiment)
    qs, unique = rep._get_trial_results(sd)
    assert unique is True
    assert list(qs.values_list("trialitem", flat=True)) == [trial.pk, ag.pk]


@pytest.mark.django_db
def test_repeated_calibration_keeps_trial_numbers_unique(
    monkeypatch, tmp_path, subjectdata_factory, trialitem_factory
):
    """A calibration repeated on resume shares the next trial's number; rows kept."""
    cal = trialitem_factory(label="Cal")
    cal.trial_type = "CAL"
    cal.save()
    first = trialitem_factory(blockitem=cal.blockitem, label="T1", position=2)
    second = trialitem_factory(blockitem=cal.blockitem, label="T2", position=3)
    listitem = cal.blockitem.outerblockitem.listitem
    sd = subjectdata_factory(experiment=listitem.experiment, listitem=listitem)
    rows = ((cal, 1), (first, 2), (cal, 3), (second, 3))
    for t, number in rows:
        rpt.TrialResult.objects.create(subject=sd, trialitem=t, trial_number=number)

    rep = make_reporter(monkeypatch, tmp_path, listitem.experiment)
    qs, unique = rep._get_trial_results(sd)
    assert unique is True
    assert list(qs.values_list("trialitem", "trial_number")) == [
        (t.pk, number) for t, number in rows
    ]


@pytest.mark.django_db
def test_different_trials_sharing_a_number_are_not_unique(
    monkeypatch, tmp_path, subjectdata_factory, trialitem_factory
):
    """Legacy results where two trials share a number fall back to ordinal numbering."""
    first = trialitem_factory(label="T1")
    second = trialitem_factory(blockitem=first.blockitem, label="T2", position=2)
    listitem = first.blockitem.outerblockitem.listitem
    sd = subjectdata_factory(experiment=listitem.experiment, listitem=listitem)
    for t in (first, second):
        rpt.TrialResult.objects.create(subject=sd, trialitem=t, trial_number=1)

    rep = make_reporter(monkeypatch, tmp_path, listitem.experiment)
    _, unique = rep._get_trial_results(sd)
    assert unique is False


@pytest.mark.django_db
def test_pause_row_sharing_trial_number_keeps_unique(
    monkeypatch, tmp_path, subjectdata_factory, trialitem_factory
):
    """A PAUSE row shares the interrupted trial's number but stays in the export."""
    trial = trialitem_factory(label="T1")
    listitem = trial.blockitem.outerblockitem.listitem
    sd = subjectdata_factory(experiment=listitem.experiment, listitem=listitem)
    rpt.TrialResult.objects.create(subject=sd, trialitem=trial, trial_number=1)
    pause = rpt.TrialResult.objects.create(
        subject=sd, trialitem=trial, trial_number=1, key_pressed="PAUSE"
    )

    rep = make_reporter(monkeypatch, tmp_path, listitem.experiment)
    qs, unique = rep._get_trial_results(sd)
    assert unique is True
    assert pause in qs


@pytest.mark.django_db
def test_subject_worksheet_reports_the_cdi_scoring(
    monkeypatch, tmp_path, cdi_subject_factory
):
    """The participant sheet names the instrument and lists scores, flags and answers.

    Answer columns read "word [item id]", so items that share a word stay apart;
    answers recorded without an item id keep the word alone.
    """
    from experiments.models import CdiResult

    subject = cdi_subject_factory(answers=[(0, True), (1, False)])
    subject.cdi_estimate = 120.5
    subject.cdi_irt_theta, subject.cdi_theta_estimate = -0.25, 131.2
    subject.cdi_flags = "nearest_age"
    subject.save()
    CdiResult.objects.create(
        subject=subject, given_label="mamma", word_id=11, response=True
    )
    CdiResult.objects.create(
        subject=subject, given_label="mamma", word_id=12, response=False
    )
    CdiResult.objects.create(subject=subject, given_label="old", response=True)

    rep = make_reporter(monkeypatch, tmp_path, subject.experiment)
    data = rep.create_subject_worksheet(subject).data

    assert data["CDI instrument"] == str(subject.experiment.instrument)
    assert data["Babylex CDI estimate"] == 120.5
    assert "CDI mode" not in data
    assert data["Theta-based CDI estimate"] == 131.2
    assert data["CDI IRT theta"] == -0.25
    assert data["CDI flags"] == "nearest_age"
    assert data["mamma [11]"] is True
    assert data["mamma [12]"] is False
    assert data["old"] is True
    assert "mamma" not in data
    keys = list(data)
    babylex = keys.index("Babylex CDI estimate")
    assert keys.index("Theta-based CDI estimate") == babylex + 1
    assert keys.index("CDI IRT theta") == keys.index("Theta-based CDI estimate") + 1
