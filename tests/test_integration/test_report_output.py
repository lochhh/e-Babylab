"""The report a participant downloads matches the sample participant xlsx.

The sample's Participant and Trials sheets are the expected output for participant
13, rebuilt here with the fixture CDI instrument and the gaze data in the sample's
eye-tracking sheets. Regenerate those sheets when the report changes.
"""

import collections
import datetime
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from experiments import models as exp_models
from experiments.cdi import package as cdi_package
from experiments.cdi.run import estimate_cdi
from experiments.reporter import Reporter

SAMPLE_XLSX = (
    pathlib.Path(__file__).parents[1]
    / "data"
    / "13_eye-tracking_test_20231006_4806daaa62534cab8d58fc441e442471.xlsx"
)
NS = {"ss": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MOUSE = "mouseX: 864 - mouseY: 670"
# Outer block "Stimuli"; per trial: block, label, code, trial type, visual and audio
# files, max duration, user input, key pressed, grid rows and columns, response time
TRIALS = [
    ("Calibration", "Calibration", "calibration1", "CAL", "rilakuma.gif", "ding.mp3",
     36000, "NO", "-", 3, 3, 49415.6),
    ("Intro", "Training-Video", "Training-Video", "REG", "tele_xvid-854x480.mp4",
     None, 100000, "YES", MOUSE, 1, 1, 3278.6),
    ("Intro", "Training-Video2", "Training-Video2", "REG", "papagei_854x480.mp4",
     None, 100000, "YES", MOUSE, 1, 1, 10306.7),
    ("Training", "Fam-Test1", "Fam-Test1", "REG",
     "stapler_009_blue_bottle_opener.jpeg", "toma-training.mp3",
     10000, "YES", MOUSE, 1, 2, 7280.6),
    ("Training", "Fam-Test2", "Fam-Test2", "REG",
     "coffee_009_ocean-can_opener.jpeg", "schufi-training.mp3",
     10000, "YES", "-", 1, 2, 10052.3),
    ("Recalibration", "recalibrate", "recalibrate", "CAL", "rilakuma.gif", "ding.mp3",
     5000, "NO", "-", 3, 3, 10148.9),
    ("Test", "Test-1", "Test-1", "REG", "can_opener-coffee_009_ocean.jpeg",
     "toma_test.mp3", 10000, "YES", MOUSE, 1, 2, 9780.9),
]  # fmt: skip


def _sheet_rows(xlsx, sheet_index):
    """Return the cell values of a 1-based sheet as lists of strings, row by row.

    Blank cells read as "", so every value stays in its own column.
    """
    with zipfile.ZipFile(xlsx) as zf:
        with zf.open("xl/sharedStrings.xml") as f:
            shared = [
                "".join(t.text or "" for t in si.iterfind(".//ss:t", NS))
                for si in ET.parse(f).getroot().iterfind("ss:si", NS)
            ]
        with zf.open(f"xl/worksheets/sheet{sheet_index}.xml") as f:
            rows = ET.parse(f).getroot().iterfind(".//ss:row", NS)
            return [_row_values(row, shared) for row in rows]


def _row_values(row, shared):
    values = {}
    for c in row.iterfind("ss:c", NS):
        column = re.match("[A-Z]+", c.get("r")).group()
        index = sum((ord(ch) - 64) * 26**i for i, ch in enumerate(column[::-1])) - 1
        v = c.find("ss:v", NS)
        values[index] = (
            "" if v is None else shared[int(v.text)] if c.get("t") == "s" else v.text
        )
    return [values.get(i, "") for i in range(max(values) + 1)]


def _gaze_by_trial():
    """Return the sample's gaze samples and calibration summaries by trial number."""
    samples = collections.defaultdict(list)
    for number, *_, t, x, y in (r[:6] for r in _sheet_rows(SAMPLE_XLSX, 3)[1:]):
        samples[int(number)].append({"t": float(t), "x": int(x), "y": int(y)})
    header, *rows = _sheet_rows(SAMPLE_XLSX, 4)
    validation = collections.defaultdict(
        lambda: {"trial_type": [], **{k: [] for k in header[3:]}}
    )
    for number, _, _, *values in rows:
        summary = validation[int(number)]
        summary["trial_type"].append("webgazer_calibrate")
        for key, value in zip(header[3:], values, strict=True):
            summary[key].append(float(value))
    return samples, validation


def _parse(value, approx=False):
    """Return a numeric cell as a float (or approx), and any other cell as is."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return pytest.approx(number) if approx else number


@pytest.fixture
def sample_participant(user, cdi_instrument, filer_file_factory):
    """Participant 13 of the sample xlsx, with their CDI answers scored."""
    experiment = exp_models.Experiment.objects.create(
        user=user,
        exp_name="eye-tracking test",
        instrument=cdi_instrument,
        num_words=5,
        recording_option="EYE",
    )
    listitem = experiment.listitem_set.create(list_name="IPL", global_timeout=300000)
    subject = exp_models.SubjectData.objects.create(
        id="4806daaa62534cab8d58fc441e442471",
        experiment=experiment,
        listitem=listitem,
        participant_id=13,
        resolution_w=1728,
        resolution_h=1117,
    )
    exp_models.SubjectData.objects.filter(pk=subject.pk).update(
        created=datetime.datetime(2023, 10, 6, 20, 9, 3, tzinfo=datetime.UTC)
    )
    exp_models.ConsentQuestion.objects.create(
        experiment=experiment,
        position=0,
        text="Do you agree to participate in this study?/Sind Sie mit der "
        "Teilnahme an dieser Studie einverstanden?",
    )
    for position, (question_type, text, choices, answer_model, body) in enumerate(
        [
            (
                exp_models.Question.AGE,
                "Date of birth (16-30 mo. only)",
                "",
                exp_models.AnswerText,
                "2022-01-06",
            ),
            (
                exp_models.Question.SEX,
                "Sex",
                "Female, Male",
                exp_models.AnswerRadio,
                "Female",
            ),
        ]
    ):
        question = exp_models.Question.objects.create(
            experiment=experiment,
            text=text,
            question_type=question_type,
            choices=choices,
            required=True,
            position=position,
        )
        answer_model.objects.create(question=question, subject_data=subject, body=body)
    package = cdi_package.load(cdi_instrument)
    for word, response in [
        ("skap", False),
        ("nei", True),
        ("seng", False),
        ("bok", True),
        ("mage", False),
    ]:
        exp_models.CdiResult.objects.create(
            subject=subject,
            given_label=word,
            word_id=package.word_ids[list(package.words).index(word)],
            response=response,
        )
    estimate_cdi(subject.pk)

    samples, validation = _gaze_by_trial()
    outer = listitem.outerblockitem_set.create(outer_block_name="Stimuli", position=1)
    blocks = {}
    for number, trial_row in enumerate(TRIALS, 1):
        (block, label, code, trial_type, visual, audio, max_duration,
         user_input, key, rows, cols, response_time) = trial_row  # fmt: skip
        if block not in blocks:
            blocks[block] = outer.blockitem_set.create(
                label=block, position=len(blocks) + 1
            )
        trial = blocks[block].trialitem_set.create(
            label=label,
            code=code,
            trial_type=trial_type,
            visual_file=filer_file_factory(visual),
            audio_file=filer_file_factory(audio) if audio else None,
            max_duration=max_duration,
            user_input=user_input,
            grid_row=rows,
            grid_col=cols,
            record_gaze=True,
            position=number,
        )
        exp_models.TrialResult.objects.create(
            subject=subject,
            trialitem=trial,
            trial_number=number,
            start_time=1000.0,  # performance.now() at trial start, never 0
            end_time=1000.0 + response_time,
            key_pressed=key,
            webcam_file="",
            resolution_w=1728,
            resolution_h=1117,
            webgazer_data=(
                [validation[number], *samples[number]]
                if trial_type == "CAL"
                else samples[number]
            ),
        )
    return subject


@pytest.fixture
def report_xlsx(settings, tmp_path, sample_participant):
    """The participant's workbook from a freshly created report."""
    settings.REPORTS_ROOT = str(tmp_path)
    report = Reporter(sample_participant.experiment).create_report()
    with zipfile.ZipFile(report) as zf:
        assert SAMPLE_XLSX.name in zf.namelist()
        return zf.extract(SAMPLE_XLSX.name, tmp_path / "out")


def _assert_rows_match(rows, expected):
    assert len(rows) == len(expected)
    for row, sample_row in zip(rows, expected, strict=True):
        assert [_parse(v) for v in row] == [_parse(v, approx=True) for v in sample_row]


@pytest.mark.django_db
def test_participant_sheet_matches_sample(report_xlsx):
    """Every row of the Participant sheet but the report date matches the sample."""
    rows, expected = _sheet_rows(report_xlsx, 1), _sheet_rows(SAMPLE_XLSX, 1)

    assert rows[0][0] == expected[0][0] == "Report Date"
    _assert_rows_match(rows[1:], expected[1:])


@pytest.mark.django_db
def test_trials_sheet_matches_sample(report_xlsx):
    """The Trials sheet matches the sample, header and every trial."""
    _assert_rows_match(_sheet_rows(report_xlsx, 2), _sheet_rows(SAMPLE_XLSX, 2))
