"""Unit tests for reading and validating CDI instrument packages."""

import io
import json
import zipfile

import numpy as np
import pytest

from experiments.cdi.package import (
    PackageError,
    decode_answers,
    encode_answers,
    read_package,
)


def _rewrite(data: bytes, member: str, transform) -> bytes:
    """Return a copy of the package zip with one member transformed (None drops it)."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            text = src.read(name).decode("utf-8")
            if name == member:
                if transform is None:
                    continue
                text = transform(text)
            dst.writestr(name, text)
    return buf.getvalue()


def _edit_meta(**changes):
    def transform(text):
        meta = json.loads(text)
        meta.update(changes)
        return json.dumps(meta)

    return "instrument.json", transform


def _drop_meta_key(key):
    def transform(text):
        meta = json.loads(text)
        del meta[key]
        return json.dumps(meta)

    return transform


def _drop_line(member, index=1):
    def transform(text):
        lines = text.splitlines(keepends=True)
        return "".join(lines[:index] + lines[index + 1 :])

    return member, transform


def _edit_line(member, edit, index=1):
    def transform(text):
        lines = text.splitlines(keepends=True)
        lines[index] = edit(lines[index])
        return "".join(lines)

    return member, transform


def _set_column(line, column, value):
    cells = line.rstrip("\n").split(",")
    cells[column] = value
    return ",".join(cells) + "\n"


def _duplicate_first_word_id(text):
    lines = text.splitlines(keepends=True)
    first_id = lines[1].split(",", 1)[0]
    lines[2] = first_id + "," + lines[2].split(",", 1)[1]
    return "".join(lines)


def _fixture_words(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("words.csv").decode("utf-8").splitlines()


def test_read_package_fixture(fixture_package_bytes):
    """The fixture package parses into words, children, norms and IRT in word order."""
    package = read_package(fixture_package_bytes)

    n_words = len(_fixture_words(fixture_package_bytes)) - 1
    assert package.n_words == n_words
    assert len(package.words) == len(package.word_ids) == n_words
    assert package.ages == (22, 23, 24)
    assert package.max_total == 731
    # repeated words are separate items, told apart by their category
    assert "få (action_words)" in package.words
    assert "få (helping_verbs)" in package.words
    assert package.cohort.answers.shape == (240, n_words)
    assert set(package.cohort.split) == {"train", "test"}
    norms = package.norms("all", "Female", 23)
    assert norms.yes_mean.shape == norms.no_sd.shape == (n_words,)
    a, b = package.irt("train")
    assert a.shape == b.shape == (n_words,)
    assert package.identity == (
        "Norwegian",
        "WS",
        "production",
        package.meta["data_hash"],
        "1",
    )


@pytest.mark.parametrize("n_words", [1, 4, 5, 731])
def test_encode_decode_round_trip(n_words):
    """Packing answers to hex and back returns the same bits."""
    bits = np.random.default_rng(n_words).integers(0, 2, n_words).astype(np.uint8)

    hex_str = encode_answers(bits)

    assert len(hex_str) == -(-n_words // 4)
    np.testing.assert_array_equal(decode_answers(hex_str, n_words), bits)


def test_decode_puts_first_word_in_the_highest_bit():
    """The first word is the most significant bit of the first hex digit."""
    np.testing.assert_array_equal(decode_answers("8", 4), [1, 0, 0, 0])
    np.testing.assert_array_equal(decode_answers("a1", 6), [1, 0, 1, 0, 0, 0])


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (("norms.csv", None), "norms.csv"),
        (_drop_line("irt.csv"), "IRT"),
        (_drop_line("norms.csv"), "norms"),
        (_edit_meta(ages=[24, 23, 22]), "sorted"),
        (_edit_line("children.csv", lambda line: line.rstrip("\n") + "0\n"), "answers"),
        (("children.csv", lambda text: text.replace(",test,", ",train,")), "split"),
        (_edit_meta(data_hash="0" * 64), "data_hash"),
        (("words.csv", _duplicate_first_word_id), "duplicate"),
        (_edit_meta(max_total=700), "max_total"),
        (
            _edit_line("children.csv", lambda line: _set_column(line, 3, "800")),
            "max_total",
        ),
        (_edit_meta(measure="comprehension"), "comprehension"),
        (_edit_meta(n_words=4), "at least 5"),
        (_edit_line("norms.csv", lambda line: _set_column(line, 6, "0")), "sd"),
        (_edit_line("norms.csv", lambda line: _set_column(line, 6, "NaN")), "sd"),
        (("instrument.json", lambda text: "{"), "valid JSON"),
        (_edit_meta(form="CDI"), "WS or WG"),
        (_edit_meta(measure="gestures"), "production or comprehension"),
        (("instrument.json", _drop_meta_key("split_seed")), "missing split_seed"),
        (_edit_meta(n_children=1), "children"),
        (
            ("children.csv", lambda text: text.replace(",Female,", ",female,")),
            "Female or Male",
        ),
        (_edit_line("children.csv", lambda line: _set_column(line, 1, "30")), "ages"),
        (_edit_line("irt.csv", lambda line: _set_column(line, 2, "x")), "IRT"),
        (_edit_line("norms.csv", lambda line: _set_column(line, 5, "x")), "mean"),
        (_edit_line("words.csv", lambda line: "word_id,label\n", 0), "column 'word'"),
        (_edit_line("words.csv", lambda line: _set_column(line, 0, "abc")), "word_id"),
        (_edit_meta(n_words="731"), "n_words must be a whole number"),
        (_edit_meta(ages=22), "ages must be a list"),
        (_edit_meta(language=5), "language must be text"),
        (_edit_meta(wordbank_retrieved="27/11/2026"), "YYYY-MM-DD"),
        (
            _edit_line("irt.csv", lambda line: '"' + line),
            "can't be read",
        ),
        (
            _edit_line("children.csv", lambda line: _set_column(line, 1, "abc")),
            "can't be read",
        ),
    ],
    ids=[
        "missing-member",
        "word-without-irt",
        "missing-norm-cell",
        "unsorted-ages",
        "answers-wrong-length",
        "empty-test-split",
        "data-hash-mismatch",
        "duplicate-word-id",
        "max-total-below-n-words",
        "total-above-max-total",
        "ws-comprehension",
        "too-few-words",
        "zero-sd",
        "nan-sd",
        "malformed-json",
        "unknown-form",
        "unknown-measure",
        "missing-meta-key",
        "child-count-mismatch",
        "unknown-sex",
        "child-age-outside",
        "non-numeric-irt",
        "non-numeric-mean",
        "missing-column",
        "non-integer-word-id",
        "n-words-as-text",
        "ages-not-a-list",
        "language-not-text",
        "bad-retrieved-date",
        "unparseable-csv",
        "non-numeric-age",
    ],
)
def test_read_package_rejects(fixture_package_bytes, edit, message):
    """Each kind of broken package is rejected with a message naming the problem."""
    member, transform = edit
    data = _rewrite(fixture_package_bytes, member, transform)

    with pytest.raises(PackageError, match=message):
        read_package(data)


def test_read_package_rejects_non_zip():
    """Bytes that aren't a zip file are rejected."""
    with pytest.raises(PackageError, match="zip"):
        read_package(b"not a zip file")


def test_package_error_lists_every_problem(fixture_package_bytes):
    """Validation reports all problems at once, not just the first."""
    data = _rewrite(fixture_package_bytes, *_edit_meta(data_hash="0" * 64, ages=[3, 1]))

    with pytest.raises(PackageError) as excinfo:
        read_package(data)

    assert len(excinfo.value.problems) >= 2
    assert "data_hash" in str(excinfo.value)
    assert "sorted" in str(excinfo.value)


def test_read_package_accepts_a_gap_in_ages(gapped_package_bytes):
    """Ages can skip a month that had too few children to fit."""
    package = read_package(gapped_package_bytes)

    assert package.ages == (22, 24)
    assert set(package.cohort.age) == {22, 24}
    assert package.norms("all", "Male", 24).yes_mean.shape == (package.n_words,)
