"""Tests for nepglish_norm.preeti_convert."""

from __future__ import annotations

import sys

import pytest

from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.unicode_repair import repair_unicode
from tests.helpers import (
    CLEAN_DEVANAGARI_50,
    ENGLISH_SENTENCES_10,
    PREETI_CASES,
    PUBLIC_PREETI_SAMPLES,
    ROMANIZED_SENTENCES_10,
)


@pytest.mark.parametrize(
    ("preeti", "expected"),
    [(preeti, expected) for preeti, expected, _ in PREETI_CASES],
    ids=[f"preeti-{i + 1:02d}" for i in range(len(PREETI_CASES))],
)
def test_preeti_sentence_converts_to_expected_unicode(preeti: str, expected: str) -> None:
    assert is_preeti(preeti) is True
    assert preeti_to_unicode(preeti) == expected


@pytest.mark.parametrize(("preeti", "expected"), PUBLIC_PREETI_SAMPLES)
def test_public_shuddha_preeti_samples(preeti: str, expected: str) -> None:
    assert is_preeti(preeti) is True
    assert preeti_to_unicode(preeti) == expected


def test_there_are_ten_preeti_cases_and_ten_negatives_of_each_kind() -> None:
    assert len(PREETI_CASES) == 10
    assert len(ENGLISH_SENTENCES_10) == 10
    assert len(ROMANIZED_SENTENCES_10) == 10


@pytest.mark.parametrize("text", ENGLISH_SENTENCES_10)
def test_english_sentences_are_not_preeti(text: str) -> None:
    assert is_preeti(text) is False


@pytest.mark.parametrize("text", ROMANIZED_SENTENCES_10)
def test_romanized_nepali_sentences_are_not_preeti(text: str) -> None:
    assert is_preeti(text) is False


@pytest.mark.parametrize("text", CLEAN_DEVANAGARI_50[:10])
def test_clean_devanagari_is_not_preeti(text: str) -> None:
    assert is_preeti(text) is False


@pytest.mark.parametrize(
    "text",
    ["", "mero", "bhayena", "account balance", "a", "12345", "hello world", "kasto cha?"],
)
def test_short_non_preeti_strings(text: str) -> None:
    assert is_preeti(text) is False


def test_preeti_output_is_repair_clean_and_idempotent() -> None:
    for preeti, expected, _ in PREETI_CASES:
        out = preeti_to_unicode(preeti)
        assert out == expected
        assert repair_unicode(out)[0] == out
        assert preeti_to_unicode(preeti) == out
        assert is_preeti(out) is False


def test_unicode_round_trip_needs_no_preeti_conversion() -> None:
    for text in CLEAN_DEVANAGARI_50[:10]:
        repaired, events = repair_unicode(text)
        assert repaired == text
        assert events == []
        assert is_preeti(repaired) is False
        # The pipeline skips conversion, so Unicode text stays unchanged.
        assert (preeti_to_unicode(repaired) if is_preeti(repaired) else repaired) == text


def test_empty_input() -> None:
    assert is_preeti("") is False
    assert preeti_to_unicode("") == ""


def test_missing_shuddha_raises_clear_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "shuddha", None)
    with pytest.raises(ImportError, match="shuddha"):
        preeti_to_unicode("g]kfn")
