"""The report a participant downloads matches the sample participant xlsx.

The sample's Participant sheet is the expected output for participant 13, rebuilt
here with the fixture CDI instrument. Regenerate that sheet when the report changes.
"""

import datetime
import pathlib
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


def _sheet_rows(xlsx, sheet_index):
    """Return the cell values of a 1-based sheet as lists of strings, row by row."""
    with zipfile.ZipFile(xlsx) as zf:
        with zf.open("xl/sharedStrings.xml") as f:
            shared = [
                "".join(t.text or "" for t in si.iterfind(".//ss:t", NS))
                for si in ET.parse(f).getroot().iterfind("ss:si", NS)
            ]
        with zf.open(f"xl/worksheets/sheet{sheet_index}.xml") as f:
            rows = ET.parse(f).getroot().iterfind(".//ss:row", NS)
            return [
                [
                    shared[int(v.text)] if c.get("t") == "s" else v.text
                    for c in row.iterfind("ss:c", NS)
                    if (v := c.find("ss:v", NS)) is not None
                ]
                for row in rows
            ]


def _parse(value, approx=False):
    """Return a numeric cell as a float (or approx), and any other cell as is."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return pytest.approx(number) if approx else number


@pytest.fixture
def sample_participant(user, cdi_instrument):
    """Participant 13 of the sample xlsx, with their CDI answers scored."""
    experiment = exp_models.Experiment.objects.create(
        user=user,
        exp_name="eye-tracking test",
        instrument=cdi_instrument,
        num_words=5,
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
    return subject


@pytest.mark.django_db
def test_participant_sheet_matches_sample(settings, tmp_path, sample_participant):
    """Every row of the Participant sheet but the report date matches the sample."""
    settings.REPORTS_ROOT = str(tmp_path)
    report = Reporter(sample_participant.experiment).create_report()
    with zipfile.ZipFile(report) as zf:
        (name,) = zf.namelist()
        assert name == SAMPLE_XLSX.name
        xlsx = zf.extract(name, tmp_path / "out")

    rows, expected = _sheet_rows(xlsx, 1), _sheet_rows(SAMPLE_XLSX, 1)

    assert [r[0] for r in rows] == [r[0] for r in expected]
    assert rows[0][0] == "Report Date"
    for row, sample_row in zip(rows[1:], expected[1:], strict=True):
        assert [_parse(v) for v in row] == [_parse(v, approx=True) for v in sample_row]
