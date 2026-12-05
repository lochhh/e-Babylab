"""Integration tests for estimate_cdi with the Norwegian WS fixture package.

The fixture instrument is calibrated for 5-10 items (``cdi_instrument``), so experiments
here use 10 items. Reference runs come from
``tests/data/norwegian-ws-production-package/reference_runs.json``.
"""

import json
import pathlib

import pytest

from experiments.cdi import cat
from experiments.cdi import package as cdi_package
from experiments.cdi.calibration import calibrate_instrument
from experiments.cdi.run import estimate_cdi
from experiments.models import CdiResult, InstrumentCalibration

LENGTH = 10
_REFERENCE_RUNS = json.loads(
    (
        pathlib.Path(__file__).parents[1]
        / "data"
        / "norwegian-ws-production-package"
        / "reference_runs.json"
    ).read_text()
)["cases"]


def _reference_answers(instrument, case):
    """The reference child's first LENGTH items, real answers, age and sex."""
    package = cdi_package.load(instrument)
    i = list(package.cohort.data_id).index(case["data_id"])
    answers = package.cohort.answers[i]
    items = case["items"][:LENGTH]
    return (
        [(k, bool(answers[k])) for k in items],
        int(package.cohort.age[i]),
        str(package.cohort.sex[i]).lower(),
    )


@pytest.mark.django_db
@pytest.mark.parametrize("case", _REFERENCE_RUNS, ids=lambda case: str(case["data_id"]))
def test_reference_runs_estimate(cdi_subject_factory, cdi_instrument, case):
    """Reference runs get the recorded mode and the calibrated estimate."""
    answers, age, sex = _reference_answers(cdi_instrument, case)
    subject = cdi_subject_factory(answers, age=age, sex=sex)
    line = InstrumentCalibration.objects.get(
        instrument=cdi_instrument, length=LENGTH, sex=sex.title(), age=age
    )

    estimate = estimate_cdi(subject.pk)

    subject.refresh_from_db()
    assert estimate == pytest.approx(
        cat.calibrated_estimate(
            case["modes"]["10"], line.alpha, line.beta, cdi_instrument.n_words
        )
    )
    assert subject.cdi_estimate == pytest.approx(estimate)
    assert "pending_calibration" not in subject.cdi_flags


@pytest.mark.django_db
@pytest.mark.parametrize(
    "case", _REFERENCE_RUNS[:3], ids=lambda case: str(case["data_id"])
)
def test_theta_is_the_ability_over_the_items_in_the_order_asked(
    cdi_subject_factory, cdi_instrument, case
):
    """The stored theta replays the answers in the order the words were asked."""
    answers, age, sex = _reference_answers(cdi_instrument, case)
    subject = cdi_subject_factory(answers, age=age, sex=sex)
    bank = cat.make_item_bank(*cdi_package.load(cdi_instrument).irt("all"))

    estimate_cdi(subject.pk)

    subject.refresh_from_db()
    items = [item for item, _ in answers]
    responses = [int(response) for _, response in answers]
    assert subject.cdi_irt_theta == pytest.approx(cat.ability(bank, items, responses))
    a, b = cdi_package.load(cdi_instrument).irt("all")
    assert subject.cdi_theta_estimate == pytest.approx(
        cat.expected_total(a, b, subject.cdi_irt_theta)
    )


@pytest.mark.django_db
@pytest.mark.parametrize("response", [False, True], ids=["all-no", "all-yes"])
def test_uniform_answers_stay_within_zero_and_n(
    cdi_subject_factory, cdi_instrument, response
):
    """All-no and all-yes answers give estimates within 0..max_total."""
    answers = [(k, response) for k in range(LENGTH)]
    subject = cdi_subject_factory(answers)

    estimate = estimate_cdi(subject.pk)

    assert 0 <= estimate <= cdi_instrument.n_words


@pytest.mark.django_db
def test_age_outside_the_norms_uses_the_nearest_age(
    cdi_subject_factory, cdi_instrument
):
    """Ages outside the norms use the nearest age and are flagged."""
    answers = [(k, True) for k in range(LENGTH)]
    oldest = cdi_subject_factory(answers, age=24)
    too_old = cdi_subject_factory(answers, age=30)

    estimate_cdi(oldest.pk)
    estimate_cdi(too_old.pk)

    oldest.refresh_from_db()
    too_old.refresh_from_db()
    assert too_old.cdi_flags.split(",")[0] == "nearest_age"
    assert "nearest_age" not in oldest.cdi_flags
    assert too_old.cdi_estimate == pytest.approx(oldest.cdi_estimate)


@pytest.mark.django_db
@pytest.mark.parametrize("sex", [" FEMALE ", "Female", "female"])
def test_sex_matches_the_first_choice_ignoring_case_and_spaces(
    cdi_subject_factory, cdi_instrument, sex
):
    """The first sex choice means female, ignoring case and spaces."""
    answers = [(k, True) for k in range(LENGTH)]
    reference = cdi_subject_factory(answers, sex="female")
    subject = cdi_subject_factory(answers, sex=sex)
    male = cdi_subject_factory(answers, sex="male")

    assert estimate_cdi(subject.pk) == pytest.approx(estimate_cdi(reference.pk))
    male_line = InstrumentCalibration.objects.get(
        instrument=cdi_instrument, length=LENGTH, sex="Male", age=23
    )
    package = cdi_package.load(cdi_instrument)
    male_mode = cat.mode(
        package.norms("all", "Male", 23),
        list(range(LENGTH)),
        [1] * LENGTH,
        package.max_total,
    )
    assert estimate_cdi(male.pk) == pytest.approx(
        cat.calibrated_estimate(
            male_mode, male_line.alpha, male_line.beta, cdi_instrument.n_words
        )
    )


@pytest.mark.django_db
def test_unknown_words_are_skipped(cdi_subject_factory, cdi_instrument):
    """Answers to words not in the package are ignored."""
    answers = [(k, True) for k in range(LENGTH)]
    reference = cdi_subject_factory(answers)
    subject = cdi_subject_factory(answers)
    CdiResult.objects.create(
        subject=subject, given_label="not-a-word", word_id=-1, response=True
    )

    assert estimate_cdi(subject.pk) == pytest.approx(estimate_cdi(reference.pk))


@pytest.mark.django_db
def test_latest_answer_per_word_counts(cdi_subject_factory, cdi_instrument):
    """Only the latest answer to a word counts."""
    answers = [(k, True) for k in range(LENGTH)]
    reference = cdi_subject_factory(answers)
    changed = cdi_subject_factory([(0, False), *answers])

    assert estimate_cdi(changed.pk) == pytest.approx(estimate_cdi(reference.pk))


@pytest.mark.django_db
def test_estimate_waits_for_calibration_then_is_filled_in(
    cdi_subject_factory, cdi_instrument
):
    """Without a current calibration the estimate waits and is filled in later."""
    answers = [(k, True) for k in range(LENGTH)]
    subject = cdi_subject_factory(answers)
    cdi_instrument.method_revision = cat.METHOD_REVISION - 1
    cdi_instrument.save()
    try:
        assert estimate_cdi(subject.pk) is None
        subject.refresh_from_db()
        assert subject.cdi_estimate is None
        assert subject.cdi_irt_theta is not None
        assert subject.cdi_theta_estimate is not None
        assert "pending_calibration" in subject.cdi_flags

        calibrate_instrument.call(cdi_instrument.pk)

        subject.refresh_from_db()
        assert subject.cdi_estimate is not None
        assert "pending_calibration" not in subject.cdi_flags
    finally:
        cdi_instrument.refresh_from_db()
        cdi_instrument.method_revision = cat.METHOD_REVISION
        cdi_instrument.save()


def _drop_answer(subject, question_type):
    from experiments.models import AnswerRadio, AnswerText

    model = AnswerText if question_type == "age" else AnswerRadio
    model.objects.filter(
        subject_data=subject, question__question_type=question_type
    ).delete()


@pytest.mark.django_db
@pytest.mark.parametrize("question_type", ["age", "sex"])
def test_missing_age_or_sex_answer_is_reported(cdi_subject_factory, question_type):
    """Scoring without the participant's age or sex fails with a clear reason."""
    from experiments.cdi.run import MissingDemographicsError

    subject = cdi_subject_factory([(k, True) for k in range(LENGTH)])
    _drop_answer(subject, question_type)

    with pytest.raises(MissingDemographicsError, match=question_type):
        estimate_cdi(subject.pk)


@pytest.mark.django_db
def test_rescoring_skips_participants_without_age(cdi_subject_factory, cdi_instrument):
    """A pending participant who can't be scored doesn't stop the others."""
    answers = [(k, True) for k in range(LENGTH)]
    unscorable = cdi_subject_factory(answers)
    scorable = cdi_subject_factory(answers)
    for subject in (unscorable, scorable):
        subject.cdi_flags = "pending_calibration"
        subject.save()
    _drop_answer(unscorable, "age")

    calibrate_instrument.call(cdi_instrument.pk)

    scorable.refresh_from_db()
    unscorable.refresh_from_db()
    assert scorable.cdi_estimate is not None
    assert unscorable.cdi_flags == "pending_calibration"


@pytest.mark.django_db
def test_estimate_rechecks_when_calibration_finishes_meanwhile(
    cdi_subject_factory, monkeypatch
):
    """If calibration lands while a participant is scored, they aren't left pending."""
    from experiments.cdi import run

    subject = cdi_subject_factory([(k, True) for k in range(LENGTH)])
    real_lookup = run._calibration_line
    calls = []

    def not_ready_yet(*args):
        calls.append(args)
        return None if len(calls) == 1 else real_lookup(*args)

    monkeypatch.setattr(run, "_calibration_line", not_ready_yet)

    estimate = estimate_cdi(subject.pk)

    subject.refresh_from_db()
    assert estimate is not None
    assert "pending_calibration" not in subject.cdi_flags
    assert len(calls) == 2


@pytest.mark.django_db
def test_rescoring_continues_after_an_unexpected_error(
    cdi_subject_factory, cdi_instrument, monkeypatch
):
    """One participant failing to score doesn't leave the others pending."""
    from experiments.cdi import run

    answers = [(k, True) for k in range(LENGTH)]
    broken, fine = cdi_subject_factory(answers), cdi_subject_factory(answers)
    for subject in (broken, fine):
        subject.cdi_flags = "pending_calibration"
        subject.save()
    real_estimate = run.estimate_cdi

    def flaky(run_uuid):
        if run_uuid == broken.pk:
            raise RuntimeError("unreadable date of birth")
        return real_estimate(run_uuid)

    monkeypatch.setattr(run, "estimate_cdi", flaky)

    calibrate_instrument.call(cdi_instrument.pk)

    fine.refresh_from_db()
    assert fine.cdi_estimate is not None


@pytest.mark.django_db
def test_age_in_a_gap_uses_the_nearest_age(cdi_subject_factory, gapped_package_bytes):
    """A child whose month has no norms gets the nearest one (younger on a tie)."""
    instrument = cdi_package.register(gapped_package_bytes, "gap.cdi.zip", 5)
    answers = [(k, True) for k in range(5)]
    in_gap = cdi_subject_factory(answers, age=23, num_words=5, instrument=instrument)
    younger = cdi_subject_factory(answers, age=22, num_words=5, instrument=instrument)

    estimate_cdi(in_gap.pk)
    estimate_cdi(younger.pk)

    in_gap.refresh_from_db()
    younger.refresh_from_db()
    assert in_gap.cdi_flags.split(",")[0] == "nearest_age"
    assert "nearest_age" not in younger.cdi_flags
    assert in_gap.cdi_estimate == pytest.approx(younger.cdi_estimate)
