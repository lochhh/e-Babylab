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
    assert subject.cdi_irt_theta is not None
    assert subject.cdi_theta_estimate is not None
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


def _answer_page(client, subject, position, response):
    """Submit the page shown for the word at ``position``, as a browser would."""
    package = cdi_package.load(subject.experiment.instrument)
    item = client.session["administered_items"][position]
    data = {"cdi_word_id": package.word_ids[item]}
    if response:
        data[f"word_{package.words[item]}"] = "on"
    return client.post(
        reverse("experiments:vocabChecklistSubmit", args=(subject.pk,)), data
    )


def _latest(subject, word):
    return CdiResult.objects.filter(subject=subject, given_label=word).last()


@pytest.mark.django_db
def test_each_page_names_its_word(client, cdi_subject_factory, cdi_instrument):
    """The page carries the word id, so the server knows which word was answered."""
    subject = cdi_subject_factory()
    package, bank = _bank(cdi_instrument)

    content = _start(client, subject).content.decode()

    word_id = package.word_ids[cat.first_item(bank)]
    assert f'name="cdi_word_id" value="{word_id}"' in content


@pytest.mark.django_db
@pytest.mark.parametrize("corrected", [True, False], ids=["checked", "unchecked"])
def test_going_back_corrects_the_earlier_word(
    client, cdi_subject_factory, cdi_instrument, corrected
):
    """Resubmitting an earlier page (browser Back) changes that word's answer.

    The answer is changed in place rather than stored twice, and the word after it
    is chosen again from the corrected answer, as if it had been given first time.
    """
    subject = cdi_subject_factory(num_words=6)
    package, bank = _bank(cdi_instrument)
    _start(client, subject)
    _answer_page(client, subject, 0, not corrected)
    first = client.session["words"][0]
    first_item = client.session["administered_items"][0]

    response = _answer_page(client, subject, 0, corrected)

    expected, _ = cat.next_item(bank, [first_item], [int(corrected)], cat.START_THETA)
    assert response.status_code == 200
    assert client.session["administered_items"] == [first_item, expected]
    assert client.session["words"] == [first, package.words[expected]]
    assert f"word_{package.words[expected]}" in response.content.decode()
    rows = CdiResult.objects.filter(subject=subject)
    assert [(r.given_label, r.response) for r in rows] == [(first, corrected)]
    assert client.session["responses"] == [int(corrected)]
    assert client.session["irt_run"] == 1


@pytest.mark.django_db
def test_correcting_after_the_end_rescores(client, cdi_subject_factory):
    """Going back after the last word and changing an answer re-scores the CDI."""
    subject = cdi_subject_factory(num_words=5)
    _start(client, subject)
    for k in range(5):
        _answer_page(client, subject, k, False)
    first = client.session["words"][0]
    subject.refresh_from_db()
    mode_before = subject.cdi_mode

    response = _answer_page(client, subject, 0, True)

    assert response.status_code == 302
    assert response.url == reverse("experiments:experimentEnd", args=(subject.pk,))
    assert _latest(subject, first).response is True
    subject.refresh_from_db()
    assert subject.cdi_mode != mode_before
