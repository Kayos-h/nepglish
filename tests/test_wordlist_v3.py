"""Tests for the v0.3.0 English guard expansion and possessive protection."""

from __future__ import annotations

from pathlib import Path

from nepglish_norm.normalize import normalize
from nepglish_norm.tokenizer import tokenize

ROOT = Path(__file__).resolve().parent.parent
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
ADDITIONS = ROOT / "data" / "wordlist_additions_v3.tsv"


def _parse_additions() -> list[list[str]]:
    rows: list[list[str]] = []
    for line in ADDITIONS.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        rows.append(line.split("\t"))
    return rows


def test_v3_additions_file_has_provenance_rows() -> None:
    text = ADDITIONS.read_text(encoding="utf-8")
    assert "Boredoom17/Nepali-Corpus" in text
    assert "FrequencyWords en_50k" in text
    assert "CC-BY-SA-4.0" in text
    rows = _parse_additions()
    assert len(rows) == 48
    for row in rows:
        assert len(row) == 6
        token, observed, total, rank, devanagari, rules = row
        assert token.isascii() and token.isalpha() and token.islower()
        assert int(observed) > 0
        assert int(total) >= int(observed)
        assert int(rank) > 0
        assert devanagari
        assert "converted_to=" in rules


def test_every_v3_addition_is_in_the_wordlist() -> None:
    words = {
        line.strip().lower()
        for line in WORDLIST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    for row in _parse_additions():
        assert row[0] in words


def test_observed_false_positive_english_tokens_are_now_protected() -> None:
    sentence = (
        "wow videos comment youtube bro india indian super lots media "
        "copy bless legend minister famous type view west east beauty "
        "leader touching heaven youth protest vocal hats series prank "
        "rupees cricket match korean tour log"
    )
    result = normalize(sentence)
    assert result.text == sentence
    assert result.unresolved == []
    assert all(r.rule == "english_wordlist" for r in result.replacements)


def test_v3_additions_do_not_block_core_nepali_tokens() -> None:
    # Common Nepali Romanized tokens must still normalize to Devanagari.
    result = normalize("mero account ko balance kati cha")
    assert result.text == "मेरो account को balance कति छ"
    result = normalize("mero naam ram ho")
    assert result.text == "मेरो नाम राम हो"


def test_possessive_apostrophe_tokens_are_protected() -> None:
    for sentence, expected in [
        ("Ram's account balance", "Ram's account balance"),
        ("Ram\u2019s account balance", "Ram\u2019s account balance"),
        ("account's balance is fine", "account's balance is fine"),
        ("Sita\u2019s phone number", "Sita\u2019s phone number"),
    ]:
        result = normalize(sentence)
        assert result.text == expected
        assert result.unresolved == []
        assert all(r.rule == "english_wordlist" for r in result.replacements)
        assert any(token.text.endswith(("'s", "\u2019s")) for token in tokenize(sentence))


def test_possessive_protection_does_not_enable_curly_contraction_regressions() -> None:
    result = normalize("I don\u2019t know, Ram\u2019s account is fine")
    assert result.text == "I don\u2019t know, Ram\u2019s account is fine"
    assert result.unresolved == []
