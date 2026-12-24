"""Tests for the v0.3.0 speech/voice normalization bridge (D29)."""

from __future__ import annotations

import json
from typing import cast

import pytest

from nepglish_norm import (
    NormalizationResult,
    normalize,
    normalize_for_speech,
    post_asr_normalize,
    pre_tts_normalize,
)
from nepglish_norm.cli import main
from nepglish_norm.speech_norm import SpeechMode


def test_pre_tts_code_mixed_romanized_and_english() -> None:
    result = pre_tts_normalize("mero account ko balance kati cha?")
    assert isinstance(result, NormalizationResult)
    assert result.text == "मेरो account को balance कति छ?"
    assert result.unresolved == []
    assert result.stats["tokens"] == 7


def test_pre_tts_preserves_english_contractions() -> None:
    assert pre_tts_normalize("I don't know mero naam").text == "I don't know मेरो नाम"
    assert pre_tts_normalize("I don\u2019t know mero naam").text == "I don\u2019t know मेरो नाम"


def test_pre_tts_preeti_unicode_and_mojibake_inputs() -> None:
    assert pre_tts_normalize("d]/f] gfd ;Ltf xf]").text == "मेरो नाम सीता हो"
    assert pre_tts_normalize("गर्\u200dयो").text == "गर्यो"
    mojibake = "\xe0\xa4\u2022\xe0\xa4\xbe\xe0\xa4\xae"
    assert pre_tts_normalize(mojibake).text == "काम"


def test_pre_tts_times_whole_and_minutes() -> None:
    assert pre_tts_normalize("10:00").text == "१० बजे"
    assert pre_tts_normalize("10:00 baje").text == "१० बजे"
    assert pre_tts_normalize("10:30").text == "१० बजे ३० मिनेट"
    assert pre_tts_normalize("10:05").text == "१० बजे ०५ मिनेट"
    assert pre_tts_normalize("10:30 baje").text == "१० बजे ३० मिनेट"
    assert pre_tts_normalize("10:30 बजे").text == "१० बजे ३० मिनेट"
    assert pre_tts_normalize("aaja 10:30 baje aauchu").text == "आज १० बजे ३० मिनेट आउँछु"
    assert pre_tts_normalize("meeting 10:30").text == "meeting १० बजे ३० मिनेट"


def test_pre_tts_non_time_colon_sequences_are_not_times() -> None:
    assert pre_tts_normalize("10:30:45").text == "१०:३०:४५"
    assert pre_tts_normalize("123:45").text == "१२३:४५"
    assert pre_tts_normalize("10:3").text == "१०:३"
    assert pre_tts_normalize("mero naam , ram ho .").text == "मेरो नाम , राम हो ."


def test_pre_tts_digits_rupees_and_symbols() -> None:
    assert pre_tts_normalize("mero phone 5000 ho").text == "मेरो phone ५००० हो"
    assert pre_tts_normalize("mero balance ₹5000 cha").text == "मेरो balance रुपैयाँ ५००० छ"
    assert pre_tts_normalize("₹").text == "रुपैयाँ"
    assert pre_tts_normalize("mero naam 😀👍🏽 ramro cha").text == "मेरो नाम राम्रो छ"
    assert pre_tts_normalize("mero naam ❤️+ ramro cha").text == "मेरो नाम राम्रो छ"


def test_pre_tts_symbol_stripping_uses_documented_unicode_categories() -> None:
    from nepglish_norm.speech_norm import SPEECH_SYMBOL_CATEGORIES

    assert SPEECH_SYMBOL_CATEGORIES == frozenset({"So", "Sk", "Sm", "Sc"})
    # Category-based policy: math/currency/modifier symbols are blanked, while
    # punctuation such as % (Po) is retained.
    assert pre_tts_normalize("mero phone $500 + ₹200 = 700").text == (
        "मेरो phone ५०० रुपैयाँ २०० ७००"
    )
    assert pre_tts_normalize("mero rate 10% cha").text == "मेरो rate १०% छ"


def test_pre_tts_collapses_whitespace_and_keeps_danda() -> None:
    assert pre_tts_normalize("  mero \t naam \n ho  ").text == "मेरो नाम हो"
    assert pre_tts_normalize("mero naam ।").text == "मेरो नाम ।"
    assert pre_tts_normalize("0\r\n1").text == "० १"


def test_pre_tts_is_idempotent() -> None:
    inputs = [
        "mero account ko balance kati cha?",
        "aaja 10:30 baje aauchu",
        "mero balance ₹5000 cha",
        "mero naam 😀👍🏽 ramro cha",
        "d]/f] gfd ;Ltf xf]",
        "I don't know mero naam",
        "  mero \t naam \n ho  ",
        "10:00 baje",
    ]
    for text in inputs:
        once = pre_tts_normalize(text).text
        twice = pre_tts_normalize(once).text
        assert once == twice, text


def test_pre_tts_preserves_core_records_and_stats() -> None:
    text = "mero account ko balance kati cha"
    base = normalize(text)
    result = pre_tts_normalize(text)
    assert [(r.original, r.chosen, r.rule) for r in result.replacements] == [
        (r.original, r.chosen, r.rule) for r in base.replacements
    ]
    assert result.unresolved == base.unresolved
    assert result.stats == base.stats
    assert result.text == base.text  # no speech-specific rewrite needed here


def test_pre_tts_passes_context_and_threshold_options() -> None:
    assert pre_tts_normalize("pani ko bottle").text == "pani को bottle"
    assert pre_tts_normalize("pani ko bottle", context_disambiguate=True).text == "पानी को bottle"
    assert pre_tts_normalize("pani ko bottle", corpus_context=True).text == "पानी को bottle"
    assert pre_tts_normalize("mero naam", confidence_threshold=0.5).text == "मेरो नाम"


def test_post_asr_cleans_spacing_and_punctuation() -> None:
    assert post_asr_normalize("  mero   naam \t ram\n ho  ").text == "मेरो नाम राम हो"
    assert post_asr_normalize("mero naam , ram ho .").text == "मेरो नाम, राम हो."
    assert post_asr_normalize("I don't know , mero naam").text == "I don't know, मेरो नाम"
    assert post_asr_normalize("mero naam ; ramro cha !").text == "मेरो नाम; राम्रो छ!"
    assert post_asr_normalize("0\r\n1").text == "0 1"


def test_post_asr_leaves_danda_spacing_intact() -> None:
    assert post_asr_normalize("mero naam ।").text == "मेरो नाम ।"
    assert post_asr_normalize("mero naam । ram ho").text == "मेरो नाम । राम हो"


def test_post_asr_normalizes_fullwidth_punctuation() -> None:
    assert post_asr_normalize("मेरो नाम，राम हो？").text == "मेरो नाम,राम हो?"
    assert post_asr_normalize("mero naam 。 ram ho ！").text == "मेरो नाम । राम हो!"


def test_post_asr_repairs_unicode_preeti_and_mixed_input() -> None:
    assert post_asr_normalize("गर्\u200dयो").text == "गर्यो"
    assert post_asr_normalize("d]/f] gfd ;Ltf xf]").text == "मेरो नाम सीता हो"
    assert post_asr_normalize("mero account ko balance kati cha").text == (
        "मेरो account को balance कति छ"
    )
    assert post_asr_normalize("pani ko bottle").text == "pani को bottle"
    assert post_asr_normalize("pani ko bottle", context_disambiguate=True).text == (
        "पानी को bottle"
    )
    assert post_asr_normalize("pani ko bottle", corpus_context=True).text == "पानी को bottle"
    assert post_asr_normalize("mero naam", confidence_threshold=0.5).text == "मेरो नाम"


def test_post_asr_is_idempotent() -> None:
    inputs = [
        "  mero   naam \t ram\n ho  ",
        "mero naam , ram ho .",
        "mero naam ।",
        "मेरो नाम，राम हो？",
        "mero account ko balance kati cha",
        "I don't know , mero naam",
        "गर्\u200dयो",
        "d]/f] gfd ;Ltf xf]",
    ]
    for text in inputs:
        once = post_asr_normalize(text).text
        twice = post_asr_normalize(once).text
        assert once == twice, text


def test_normalize_for_speech_dispatches_modes() -> None:
    assert normalize_for_speech("mero phone 5000 ho", mode="pre_tts").text == (
        "मेरो phone ५००० हो"
    )
    assert normalize_for_speech("mero naam , ram ho .", mode="post_asr").text == (
        "मेरो नाम, राम हो."
    )
    assert normalize_for_speech(
        "pani ko bottle", mode="pre_tts", context_disambiguate=True
    ).text == "पानी को bottle"
    assert normalize_for_speech(
        "pani ko bottle", mode="post_asr", corpus_context=True
    ).text == "पानी को bottle"


def test_normalize_for_speech_rejects_unknown_mode() -> None:
    bad_mode = cast(SpeechMode, "bogus")
    with pytest.raises(ValueError, match="unsupported speech mode"):
        normalize_for_speech("mero naam", mode=bad_mode)


def test_cli_speech_mode_pre_tts(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--speech-mode", "pre_tts", "mero phone 5000 ho"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "मेरो phone ५००० हो"
    assert captured.err == ""


def test_cli_speech_mode_post_asr(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--speech-mode", "post_asr", "mero naam , ram ho ."])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "मेरो नाम, राम हो."


def test_cli_speech_mode_json_and_context_options(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--json", "--speech-mode", "pre_tts", "mero phone 5000 ho"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["text"] == "मेरो phone ५००० हो"
    assert payload["replacements"]

    rc = main(["normalize", "--speech-mode", "pre_tts", "--context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "पानी को bottle"

    rc = main(["normalize", "--speech-mode", "post_asr", "--corpus-context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "पानी को bottle"


def test_cli_speech_mode_invalid_choice_is_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--speech-mode", "bogus", "mero naam"])
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    assert "invalid choice" in captured.err
