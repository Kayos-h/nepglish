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


# Messy real-world Preeti regression cases, each generated with shuddha 0.1.1
# unicode_to_preeti from the documented Unicode sentence (same provenance as
# PREETI_CASES): conjuncts, reph, short-i, ru/ri signs, digits, danda, and the
# special Preeti glyphs k|, ¿, {, |, F.
MESSY_PREETI_CASES: list[tuple[str, str]] = [
    ("d]/f] gfd s[i0f xf]", "मेरो नाम कृष्ण हो"),
    ("pgsf] efp slt xf]<", "उनको भाउ कति हो?"),
    (";+:yf btf{ ug'{xf]:.", "संस्था दर्ता गर्नुहोस्।"),
    ("?k}ofF @%) hDdf ug'{xf]:.", "रुपैयाँ २५० जम्मा गर्नुहोस्।"),
    (">LdtL ;Ltf kf}8]n", "श्रीमती सीता पौडेल"),
    ("O{d]n k7fpg'xf]:.", "ईमेल पठाउनुहोस्।"),
    ("pxfF cfpg'x'G5.", "उहाँ आउनुहुन्छ।"),
    ("6|flkms lgod kfngf ug'{xf]:.", "ट्राफिक नियम पालना गर्नुहोस्।"),
    ("s[kof k|ltlqmof lbg'xf]:.", "कृपया प्रतिक्रिया दिनुहोस्।"),
    ("¿k}ofF art ug'{xf]:.", "रूपैयाँ बचत गर्नुहोस्।"),
]


@pytest.mark.parametrize(("preeti", "expected"), MESSY_PREETI_CASES)
def test_messy_real_world_preeti_regressions(preeti: str, expected: str) -> None:
    assert is_preeti(preeti) is True
    assert preeti_to_unicode(preeti) == expected
    assert is_preeti(expected) is False


def test_preeti_signature_set_covers_special_glyphs() -> None:
    from nepglish_norm.preeti_convert import PREETI_SIGNATURES

    assert len(PREETI_SIGNATURES) == 24
    corpus = " ".join(
        [preeti for preeti, _, _ in PREETI_CASES]
        + [preeti for preeti, _ in PUBLIC_PREETI_SAMPLES]
        + [preeti for preeti, _ in MESSY_PREETI_CASES]
    )
    for signature in ("k|", "\u00bf", "|", "{", "}", "]", "\\"):
        assert signature in PREETI_SIGNATURES
    for signature in ("k|", "\u00bf", "|", "{", "}", "]"):
        assert signature in corpus


def test_messy_preeti_false_positive_guard_on_english_with_ef() -> None:
    # "before", "left" and "self" contain the 'ef' signature substring; the
    # English-word-ratio guard must keep them classified as English.
    for sentence in (
        "Please check the invoice before Friday.",
        "The left side has a self service counter.",
        "Kindly share the refund statement before noon.",
    ):
        assert is_preeti(sentence) is False


def test_repeated_single_signature_in_chat_is_not_preeti() -> None:
    # Real-corpus regression: repeated "plz" contains only the weak "lz"
    # signature (one distinct signature type); it must not be treated as Preeti
    # even though the English-word ratio is lowered by slang tokens.
    text = (
        "Korean home room tour plz plz plz plz plz plz plz plz plz plz plz plz "
        "plz plz plz plz plz plz plz plz plz plz lots of love from nepal, chitwan"
    )
    assert is_preeti(text) is False
    assert is_preeti("plz plz plz plz plz help me with my account balance") is False


def test_preeti_weak_signature_guard_constants() -> None:
    from nepglish_norm.preeti_convert import WEAK_SIGNATURES

    assert {"lz", "ef", "sf", "df", "zf", "vf", "xf"} <= set(WEAK_SIGNATURES)
    # Non-weak signatures such as "cf" and structural marks still count alone.
    for text in ("cfh ahf/ hfG5'", "wGojfb tkfO{+nfO{", "gd:t], s:tf] 5<"):
        assert is_preeti(text) is True


def test_preeti_signature_marks_without_latin_words() -> None:
    # Structural marks alone reach the density threshold; with no Latin words the
    # English-word ratio is 0.0, so the text is classified as Preeti.
    assert is_preeti("]]]]") is True


def test_preeti_low_signature_density_is_rejected() -> None:
    # One signature hit across a long text falls below 2.0 hits per 100 chars.
    assert is_preeti("]" + " " * 200) is False


def test_preeti_conversion_failure_wraps_shuddha_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import shuddha

    def raise_conversion_error(_text: str) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr(shuddha, "preeti_to_unicode", raise_conversion_error)
    with pytest.raises(ValueError, match="shuddha failed to convert Preeti text"):
        preeti_to_unicode("g]")

