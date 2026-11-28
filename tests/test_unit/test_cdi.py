"""Tests for the participant-facing CDI views (experiments.cdi.run)."""

import pytest
from django.urls import reverse

from experiments.cdi import cat
from experiments.cdi import package as cdi_package
from experiments.models import CdiResult


def _bank(instrument):
    package = cdi_package.load(instrument)
    return package, cat.make_item_bank(*package.irt("all"))


def _start(client, subject):
    return client.get(reverse("experiments:vocabChecklist", args=(subject.pk,)))


def _answer(client, subject, response):
    word = client.session["words"][-1]
    data = {f"word_{word}": "on"} if response else {}
    return client.post(
        reverse("experiments:vocabChecklistSubmit", args=(subject.pk,)), data
    )


@pytest.mark.django_db
def test_cdi_run_shows_the_most_informative_word_first(
    client, cdi_subject_factory, cdi_instrument
):
    """The first word is the one with the highest peak information."""
    subject = cdi_subject_factory()
    package, bank = _bank(cdi_instrument)
    first = cat.first_item(bank)

    response = _start(client, subject)

    assert response.status_code == 200
    assert package.words[first] in response.content.decode()
    assert client.session["administered_items"] == [first]
    assert client.session["est_theta"] == cat.START_THETA
    assert client.session["responses"] == []


@pytest.mark.django_db
def test_each_answer_picks_the_next_item_like_the_simulation(
    client, cdi_subject_factory, cdi_instrument
):
    """The live test asks the same items as cat.simulate_test for the same answers."""
    subject = cdi_subject_factory(num_words=6)
    package, bank = _bank(cdi_instrument)
    answers = package.cohort.answers[0]
    expected, _ = cat.simulate_test(bank, answers, 6)

    _start(client, subject)
    for k in range(5):
        item = client.session["administered_items"][-1]
        response = _answer(client, subject, bool(answers[item]))
        assert response.status_code == 200
        assert client.session["irt_run"] == k + 1

    assert client.session["administered_items"] == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("with_list", "route"),
    [(False, "experiments:experimentEnd"), (True, "experiments:experimentRun")],
    ids=["no-task-ends", "task-continues"],
)
def test_last_answer_scores_and_moves_on(client, cdi_subject_factory, with_list, route):
    """After num_words answers, the CDI is scored and the participant moves on."""
    subject = cdi_subject_factory(num_words=5, with_list=with_list)

    _start(client, subject)
    for k in range(5):
        response = _answer(client, subject, k % 2 == 0)

    assert response.status_code == 302
    assert response.url == reverse(route, args=(subject.pk,))
    assert CdiResult.objects.filter(subject=subject).count() == 5
    subject.refresh_from_db()
    assert subject.cdi_mode is not None
    assert subject.cdi_estimate is not None


@pytest.mark.django_db
def test_invalid_submission_shows_the_word_again(
    client, cdi_subject_factory, monkeypatch
):
    """An invalid form re-renders the current word without storing a result."""
    from experiments.cdi import run

    subject = cdi_subject_factory()
    _start(client, subject)
    word = client.session["words"][-1]
    monkeypatch.setattr(run.VocabularyChecklistForm, "is_valid", lambda self: False)

    response = _answer(client, subject, True)

    assert response.status_code == 200
    assert word in response.content.decode()
    assert not CdiResult.objects.filter(subject=subject).exists()


@pytest.mark.django_db
def test_missing_sex_answer_shows_the_error_page(client, cdi_subject_factory, caplog):
    """If no sex answer was recorded, the participant sees the error page."""
    from experiments.models import AnswerRadio

    subject = cdi_subject_factory(num_words=5)
    AnswerRadio.objects.filter(subject_data=subject).delete()

    _start(client, subject)
    for _ in range(5):
        response = _answer(client, subject, True)

    assert response.status_code == 302
    assert response.url == reverse("experiments:experimentError", args=(subject.pk,))
    assert "no answer to the sex question" in caplog.text
