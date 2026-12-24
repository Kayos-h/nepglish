"""Tests for nepglish_norm.normalize (pipeline orchestrator)."""

from __future__ import annotations

import time

import pytest

from nepglish_norm.normalize import (
    CONFIDENCE_THRESHOLD,
    NormalizationResult,
    Replacement,
    normalize,
)
from nepglish_norm.tokenizer import tokenize
from nepglish_norm.variant_dictionary import VariantDictionary
from tests.helpers import MIXED_SENTENCES_50, find_replacement

MIXED_SENTENCES_30 = MIXED_SENTENCES_50[:30]

ENGLISH_30_WORDS = [
    "the", "and", "you", "that", "have", "for", "not", "with", "this", "from",
    "they", "will", "would", "there", "their", "what", "about", "which", "when", "make",
    "like", "time", "just", "know", "take", "people", "into", "year", "your", "good",
]

FLAGSHIP_INPUT = (
    "mero account ko balance kati cha? aaja 5000 pathako, "
    "bhayena ki bhayena bhanne confirm gardin na"
)
FLAGSHIP_EXPECTED = (
    "मेरो account को balance कति छ? आज 5000 पठाएको, "
    "भएन कि भएन भन्ने confirm गर्दिन न"
)


def test_confidence_threshold_constant() -> None:
    assert CONFIDENCE_THRESHOLD == pytest.approx(0.70)


# --------------------------------------------------------------------- 30 mixed sentences
@pytest.mark.parametrize(
    "sentence",
    MIXED_SENTENCES_30,
    ids=[f"mixed-{i + 1:02d}" for i in range(len(MIXED_SENTENCES_30))],
)
def test_mixed_sentence_invariants_and_idempotence(sentence: str) -> None:
    result = normalize(sentence)
    assert isinstance(result, NormalizationResult)
    assert isinstance(result.text, str)
    assert set(result.stats) == {"tokens", "replaced", "unresolved"}
    assert result.stats["tokens"] == len(tokenize(sentence))
    assert result.stats["replaced"] == sum(1 for r in result.replacements if r.chosen is not None)
    unresolved_records = [
        r for r in result.replacements if r.chosen is None and r.rule != "english_wordlist"
    ]
    assert result.stats["unresolved"] == len(result.unresolved) == len(unresolved_records)
    for replacement in result.replacements:
        assert isinstance(replacement, Replacement)
        assert replacement.original
        assert 0.0 <= replacement.confidence <= 1.0
        if replacement.chosen is not None:
            assert replacement.rule == "pvd"
            assert replacement.candidates
            assert replacement.candidates[0][0] == replacement.chosen
            assert replacement.confidence == replacement.candidates[0][1]
            assert replacement.confidence >= CONFIDENCE_THRESHOLD
        elif replacement.rule == "english_wordlist":
            assert replacement.candidates == []
            assert replacement.confidence == 0.0
        elif replacement.rule == "below_threshold":
            assert replacement.candidates
            assert replacement.confidence < CONFIDENCE_THRESHOLD
        else:
            assert replacement.rule == "pvd_miss"
            assert replacement.candidates == []
            assert replacement.confidence == 0.0
    assert normalize(result.text).text == result.text


def test_a3_exact_output() -> None:
    assert normalize("mero account ko balance kati cha").text == "मेरो account को balance कति छ"


def test_flagship_sentence_exact_output() -> None:
    result = normalize(FLAGSHIP_INPUT)
    assert result.text == FLAGSHIP_EXPECTED
    assert result.unresolved == []


# --------------------------------------------------------------------- English guard + corrections
def test_thirty_common_english_words_are_preserved() -> None:
    sentence = " ".join(ENGLISH_30_WORDS)
    result = normalize(sentence)
    assert result.text == sentence
    assert result.unresolved == []
    assert len(result.replacements) == 30
    assert all(r.rule == "english_wordlist" for r in result.replacements)
    assert all(r.chosen is None for r in result.replacements)


def test_english_contractions_are_protected_and_preserved() -> None:
    for sentence in (
        "I don't know, it's fine and we can't wait",
        "I don\u2019t know, it\u2019s fine and we can\u2019t wait",
        "Don't block my account, please verify it",
    ):
        result = normalize(sentence)
        assert result.text == sentence
        assert result.unresolved == []
        assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_expanded_domain_english_terms_are_protected() -> None:
    sentence = (
        "please verify the refund statement and transaction confirmation "
        "before the premium insurance policy is available"
    )
    result = normalize(sentence)
    assert result.text == sentence
    assert result.unresolved == []
    assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_english_homographs_man_sun_stay_english_and_are_documented() -> None:
    from pathlib import Path

    result = normalize("man sun")
    assert result.text == "man sun"
    assert all(r.rule == "english_wordlist" for r in result.replacements)
    limitations = (Path(__file__).resolve().parent.parent / "LIMITATIONS.md").read_text(
        encoding="utf-8"
    )
    assert "`man`" in limitations
    assert "`sun`" in limitations
    assert "homograph" in limitations.lower()


def test_very_good_value_preserved_even_though_v_merges_with_b() -> None:
    result = normalize("very good value")
    assert result.text == "very good value"
    assert result.unresolved == []
    assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_box_tax_preserved_even_though_x_maps_to_chh() -> None:
    result = normalize("box tax")
    assert result.text == "box tax"
    assert result.unresolved == []
    assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_english_wordlist_guard_has_priority_over_pvd() -> None:
    pvd = VariantDictionary()
    pvd.add("BRY", "भेरी", 100.0)  # code of "very"
    pvd.add("BC", "बक्स", 100.0)  # code of "box"
    assert normalize("very", pvd=pvd).text == "very"
    assert normalize("box", pvd=pvd).text == "box"
    assert normalize("very box", pvd=pvd).replacements[0].rule == "english_wordlist"


def test_pani_ko_bottle_context_ambiguity() -> None:
    result = normalize("pani ko bottle")
    assert result.text == "pani को bottle"
    pani = find_replacement(result, "pani")
    assert pani.chosen is None
    assert pani.rule == "below_threshold"
    assert len(pani.candidates) >= 2
    assert pani.confidence < CONFIDENCE_THRESHOLD
    assert {"पनि", "पानी"} <= {word for word, _ in pani.candidates}
    assert "pani" in result.unresolved
    assert result.unresolved == ["pani"]
    ko = find_replacement(result, "ko")
    assert ko.chosen == "को"
    bottle = find_replacement(result, "bottle")
    assert bottle.rule == "english_wordlist"
    assert bottle.chosen is None


def test_low_confidence_keeps_original_and_exposes_candidates() -> None:
    result = normalize("pani")
    assert result.text == "pani"
    assert result.unresolved == ["pani"]
    replacement = result.replacements[0]
    assert replacement.original == "pani"
    assert replacement.chosen is None
    assert len(replacement.candidates) >= 2
    assert replacement.confidence < CONFIDENCE_THRESHOLD
    assert result.stats["replaced"] == 0
    assert result.stats["unresolved"] == 1


def test_pvd_miss_keeps_original() -> None:
    result = normalize("zxqw")
    assert result.text == "zxqw"
    assert result.unresolved == ["zxqw"]
    replacement = result.replacements[0]
    assert replacement.rule == "pvd_miss"
    assert replacement.chosen is None
    assert replacement.candidates == []
    assert replacement.confidence == 0.0


# --------------------------------------------------------------------- edge cases / error matrix
def test_mixed_digits_split_and_normalize() -> None:
    assert normalize("5000ko").text == "5000को"
    assert normalize("bhaneko5").text == "भनेको5"
    assert normalize("mero account 5000ko balance").text == "मेरो account 5000को balance"


def test_broken_devanagari_repaired_and_not_retransliterated() -> None:
    result = normalize("यो काम गर्न\u200cको छ")
    assert result.text == "यो काम गर्नको छ"
    assert result.replacements == []
    assert result.unresolved == []
    assert result.stats["replaced"] == 0


def test_preeti_sentence_through_normalize() -> None:
    preeti = "d]/f] vftfsf] Aofn]G; slt 5<"
    result = normalize(preeti)
    assert result.text == "मेरो खाताको ब्यालेन्स कति छ?"
    assert result.replacements == []
    assert result.unresolved == []


def test_empty_and_whitespace_inputs() -> None:
    empty = normalize("")
    assert empty.text == ""
    assert empty.replacements == []
    assert empty.unresolved == []
    assert empty.stats == {"tokens": 0, "replaced": 0, "unresolved": 0}
    whitespace = normalize("   \t\n ")
    assert whitespace.text == "   \t\n "
    assert whitespace.replacements == []
    assert whitespace.unresolved == []
    assert whitespace.stats == {"tokens": 0, "replaced": 0, "unresolved": 0}


def test_non_nepali_non_english_script_is_kept_and_not_sent_to_pvd() -> None:
    result = normalize("你好 世界")
    assert result.text == "你好 世界"
    assert result.replacements == []
    assert result.unresolved == []
    assert result.stats["tokens"] == 2
    arabic = normalize("مرحبا 123")
    assert arabic.text == "مرحبا 123"
    assert arabic.replacements == []


def test_spacing_and_punctuation_are_preserved() -> None:
    assert normalize("  mero   ko?  ").text == "  मेरो   को?  "
    assert normalize("\tmero\nko!").text == "\tमेरो\nको!"


def test_uppercase_latin_token() -> None:
    result = normalize("MERO account KO")
    assert result.text == "मेरो account को"
    assert find_replacement(result, "MERO").chosen == "मेरो"


def test_devanagari_token_is_never_retransliterated() -> None:
    result = normalize("Bhayo भयो")
    assert result.text == "भयो भयो"
    assert len(result.replacements) == 1
    assert result.replacements[0].original == "Bhayo"


def test_custom_pvd_injection_and_threshold_parameter() -> None:
    pvd = VariantDictionary()
    pvd.add("CYJ", "क", 80.0)  # code of "xyz"
    pvd.add("CYJ", "ख", 20.0)
    default_result = normalize("xyz", pvd=pvd)
    assert default_result.text == "क"
    replacement = default_result.replacements[0]
    assert replacement.confidence == pytest.approx(0.8)
    assert [w for w, _ in replacement.candidates] == ["क", "ख"]
    strict_result = normalize("xyz", pvd=pvd, confidence_threshold=0.9)
    assert strict_result.text == "xyz"
    assert strict_result.unresolved == ["xyz"]
    assert strict_result.replacements[0].rule == "below_threshold"
    assert strict_result.replacements[0].confidence == pytest.approx(0.8)


def test_preeti_and_broken_input_idempotence() -> None:
    inputs = [
        "d]/f] vftfsf] Aofn]G; slt 5<",
        "\ufeffmero account ko balance kati cha?",
        "mero गर्न\u200cको kaam",
    ]
    for text in inputs:
        first = normalize(text)
        second = normalize(first.text)
        assert second.text == first.text


def test_long_input_over_100k_chars_is_chunked_without_changing_output() -> None:
    unit = "mero account ko balance kati cha. "
    unit_out = normalize(unit).text
    long_input = unit * 4000
    assert len(long_input) > 100_000
    result = normalize(long_input)
    assert result.text == unit_out * 4000
    assert result.stats == {"tokens": 7 * 4000, "replaced": 4 * 4000, "unresolved": 0}


def test_long_input_has_no_superlinear_overhead_beyond_200ms() -> None:
    unit = "mero account ko balance kati cha. "
    normalize(unit * 20)  # warm-up

    def best_time(text: str) -> float:
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            normalize(text)
            timings.append(time.perf_counter() - start)
        return min(timings)

    short_time = best_time(unit * 1000)
    long_time = best_time(unit * 4000)
    assert long_time <= 4.0 * short_time + 0.2
