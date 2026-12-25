"""Tests for v0.4.0 default normalization behavior (surface lexicon + pvd_v4 + guard)."""

from __future__ import annotations

import json

import pytest

from nepglish_norm import normalize
from nepglish_norm.cli import main
from nepglish_norm.normalize import CONFIDENCE_THRESHOLD
from nepglish_norm.variant_dictionary import VariantDictionary
from tests.helpers import find_replacement


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("k", "के"),
        ("j", "जे"),
        ("kp", "केपी"),
        ("bhai", "भाइ"),
        ("bhane", "भने"),
        ("bhanne", "भन्ने"),
        ("chai", "चाहिँ"),
        ("xai", "चाहिँ"),
        ("vako", "भएको"),
        ("thik", "ठीक"),
        ("thikai", "ठीकै"),
        ("dai", "दाइ"),
        ("tara", "तर"),
        ("thyo", "थियो"),
        ("tyo", "त्यो"),
        ("geet", "गीत"),
        ("git", "गीत"),
        ("lai", "लाई"),
        ("le", "ले"),
        ("ta", "त"),
        ("jay", "जय"),
        ("thau", "ठाउँ"),
        ("huni", "हुनी"),
        ("raixa", "रैछ"),
        ("hoina", "होइन"),
        ("haina", "होइन"),
        ("chaina", "छैन"),
        ("xa", "छ"),
        ("yauta", "यौटा"),
        ("garna", "गर्न"),
        ("maile", "मैले"),
        ("malai", "मलाई"),
        ("gareko", "गरेको"),
    ],
)
def test_v4_default_fixes_lexical_edges_and_spelling_collisions(text: str, expected: str) -> None:
    result = normalize(text)
    assert result.text == expected
    assert result.unresolved == []
    replacement = find_replacement(result, text)
    assert replacement.chosen == expected
    assert replacement.rule == "pvd"
    assert replacement.confidence >= CONFIDENCE_THRESHOLD
    assert replacement.candidates[0][0] == expected


def test_v4_default_sentence_examples() -> None:
    assert normalize("bhai k bhane chai").text == "भाइ के भने चाहिँ"
    assert (
        normalize("thik thikai dai geet lai le ta tara thyo tyo").text
        == "ठीक ठीकै दाइ गीत लाई ले त तर थियो त्यो"
    )
    assert normalize("hoina sabai thikai cha").text == "होइन सबै ठीकै छ"
    assert normalize("haina hoina").text == "होइन होइन"
    assert normalize("mero account ko balance kati cha").text == "मेरो account को balance कति छ"
    assert normalize("pani ko bottle").text == "pani को bottle"  # ambiguous by design
    assert normalize("ma bholi bank aauchu").text == "ma भोलि bank आउँछु"  # ambiguous by design


def test_v4_default_still_keeps_ambiguous_seed_collisions_unresolved() -> None:
    for text, allowed in (("pani", {"पनि", "पानी"}), ("ma", {"म", "मा"})):
        result = normalize(text)
        assert result.text == text
        assert result.unresolved == [text]
        replacement = find_replacement(result, text)
        assert replacement.chosen is None
        assert replacement.rule == "below_threshold"
        assert replacement.confidence < CONFIDENCE_THRESHOLD
        assert {word for word, _ in replacement.candidates} == allowed


def test_v4_default_context_flags_still_work_with_surface_candidates() -> None:
    assert normalize("pani ko bottle", context_disambiguate=True).text == "पानी को bottle"
    assert normalize("pani ko bottle", corpus_context=True).text == "पानी को bottle"
    result = normalize("pani ko bottle", context_disambiguate=True)
    assert find_replacement(result, "pani").rule == "context"
    result = normalize("pani ko bottle", corpus_context=True)
    assert find_replacement(result, "pani").rule == "corpus_context"


def test_v4_uppercase_single_letter_suffixes_are_preserved() -> None:
    result = normalize("137K Views thyo 1M")
    assert result.text == "137K Views थियो 1M"
    assert result.unresolved == []
    assert find_replacement(result, "K").rule == "english_wordlist"
    assert find_replacement(result, "M").rule == "english_wordlist"
    # lowercase k is still the Nepali shorthand के.
    assert normalize("mero k ho").text == "मेरो के हो"


def test_v4_expanded_english_guard_protects_observed_english_tokens() -> None:
    sentence = (
        "plz artist kitchen skip songs uploaded playlist pranks tiktok trending insta "
        "facebook positive language western musician natural vocalist style youtuber "
        "boxoffice album steel wheels vlog comedy singer acting lyrics awesome comments "
        "male female dont thats"
    )
    result = normalize(sentence)
    assert result.text == sentence
    assert result.unresolved == []
    assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_v4_does_not_block_core_nepali_tokens() -> None:
    # Regression: expanded guard must not swallow Nepali Romanized words.
    result = normalize("mero naam ram ho, pani ko bottle, ma bholi aauchu")
    assert result.text == "मेरो नाम राम हो, pani को bottle, ma भोलि आउँछु"
    assert set(result.unresolved) == {"pani", "ma"}


def test_explicit_pvd_disables_surface_unless_requested() -> None:
    empty = VariantDictionary()
    result = normalize("lai bhai thik", pvd=empty)
    assert result.text == "lai bhai thik"
    assert result.unresolved == ["lai", "bhai", "thik"]
    asserted = normalize("lai bhai thik", pvd=empty, use_surface_lexicon=True)
    assert asserted.text == "लाई भाइ ठीक"
    assert all(r.rule == "pvd" for r in asserted.replacements)
    disabled = normalize("lai", use_surface_lexicon=False)
    assert disabled.text == "lai"  # calibrated PVD leaves LE ambiguous (ले .588 < .70)


def test_v4_default_english_fn_rate_zero_on_gold_mixed_rows() -> None:
    from pathlib import Path

    from scripts import benchmark_v2 as v2

    gold_path = Path(__file__).resolve().parent / "fixtures" / "gold_eval_v2.jsonl"
    rows = [
        json.loads(line)
        for line in gold_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    wordlist = v2.load_wordlist(
        Path(__file__).resolve().parent.parent
        / "nepglish_norm"
        / "data"
        / "english_wordlist.txt"
    )
    for row in rows:
        if row["category"] != "mixed_chat":
            continue
        result = normalize(row["input"])
        actual_latin = {
            token.lower() for token in v2.eval_tokens(result.text) if token.isascii()
        }
        for token in v2.eval_tokens(row["expected"]):
            if token.isascii() and token.isalpha() and token.lower() in wordlist:
                assert token.lower() in actual_latin, (row["input"], token, result.text)


def test_v4_default_is_idempotent_on_real_labeled_rows() -> None:
    from pathlib import Path

    fixture = Path(__file__).resolve().parent / "fixtures" / "heldout_real_v3.jsonl"
    rows = [
        json.loads(line)
        for line in fixture.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for row in rows:
        if row["category"] not in {"real_latin", "real_mixed"}:
            continue
        once = normalize(row["input"]).text
        twice = normalize(once).text
        assert once == twice, row["row_id"]


def test_cli_uses_v4_default(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--json", "thik thikai dai k chai"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["text"] == "ठीक ठीकै दाइ के चाहिँ"
    assert payload["unresolved"] == []
    assert all(r["rule"] == "pvd" for r in payload["replacements"])
