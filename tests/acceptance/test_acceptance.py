"""Acceptance tests A1-A8: the definition of done for nepglish_norm."""

from __future__ import annotations

from nepglish_norm.normalize import normalize
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.unicode_repair import repair_unicode
from tests.helpers import (
    BROKEN_UNICODE_CASES,
    CLEAN_DEVANAGARI_50,
    ENGLISH_SENTENCES_10,
    MIXED_SENTENCES_50,
    PREETI_CASES,
    ROMANIZED_SENTENCES_10,
    edit_distance,
    find_replacement,
    most_common_code_count,
)


def test_a1_bhayena_family() -> None:
    variants = ["bhayena", "vayena", "vaena", "bhayana", "vayna", "vhayena", "bhaena"]
    codes = [phonetic_code(word) for word in variants]
    assert most_common_code_count(codes) >= 5
    for i, first in enumerate(codes):
        for second in codes[i + 1 :]:
            assert edit_distance(first, second) <= 2
    for word in variants:
        result = normalize(f"yo kaam {word} bhayo")
        replacement = find_replacement(result, word)
        candidate_words = [candidate[0] for candidate in replacement.candidates]
        assert "भएन" in result.text or "भएन" in candidate_words
        assert "भएन" in result.text


def test_a2_huncha_family() -> None:
    variants = ["huncha", "hunchha", "hunxa", "hunachha", "hunchaa"]
    codes = [phonetic_code(word) for word in variants]
    assert most_common_code_count(codes) >= 5
    for i, first in enumerate(codes):
        for second in codes[i + 1 :]:
            assert edit_distance(first, second) <= 2
    for word in variants:
        result = normalize(f"yo kaam {word}")
        replacement = find_replacement(result, word)
        candidate_words = [candidate[0] for candidate in replacement.candidates]
        assert "हुन्छ" in result.text or "हुन्छ" in candidate_words
        assert "हुन्छ" in result.text


def test_a3_mixed_sentence() -> None:
    result = normalize("mero account ko balance kati cha")
    assert result.text == "मेरो account को balance कति छ"


def test_a4_low_confidence_returns_candidates() -> None:
    result = normalize("pani")
    assert "pani" in result.text
    assert "pani" in result.unresolved
    replacement = find_replacement(result, "pani")
    assert len(replacement.candidates) >= 2
    assert replacement.confidence < 0.70


def test_a5_idempotence() -> None:
    assert len(MIXED_SENTENCES_50) == 50
    for sentence in MIXED_SENTENCES_50:
        first = normalize(sentence)
        second = normalize(first.text)
        assert first.text == second.text, sentence


def test_a6_unicode_idempotence() -> None:
    assert len(BROKEN_UNICODE_CASES) == 25
    for broken, _, _ in BROKEN_UNICODE_CASES:
        once, _ = repair_unicode(broken)
        twice, _ = repair_unicode(once)
        assert once == twice, broken


def test_a7_no_regression_on_clean_devanagari() -> None:
    assert len(CLEAN_DEVANAGARI_50) == 50
    for sentence in CLEAN_DEVANAGARI_50:
        assert normalize(sentence).text == sentence, sentence


def test_a8_preeti_roundtrip() -> None:
    assert len(PREETI_CASES) == 10
    for preeti, expected, _ in PREETI_CASES:
        assert preeti_to_unicode(preeti) == expected
        assert is_preeti(preeti) is True
    assert len(ENGLISH_SENTENCES_10) == 10
    for sentence in ENGLISH_SENTENCES_10:
        assert is_preeti(sentence) is False
    assert len(ROMANIZED_SENTENCES_10) == 10
    for sentence in ROMANIZED_SENTENCES_10:
        assert is_preeti(sentence) is False
