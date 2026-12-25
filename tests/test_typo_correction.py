"""Tests for nepglish_norm.typo_correction (bounded deterministic ED-1 recovery)."""

from __future__ import annotations

import time

import pytest

from nepglish_norm.typo_correction import (
    MIN_TYPO_LENGTH,
    PROTECTED_SHORT_TOKENS,
    TypoCorrection,
    _apply_case,
    _build_index,
    _dl1_kind,
    correct_typo,
    load_english_typo_index,
    load_surface_typo_index,
)


def test_real_indexes_contract_and_cache() -> None:
    english = load_english_typo_index()
    surface = load_surface_typo_index()
    assert english is load_english_typo_index()
    assert surface is load_surface_typo_index()
    assert english.language == "english"
    assert english.source == "english_wordlist.txt"
    assert english.min_length == MIN_TYPO_LENGTH == 5
    assert english.size() >= 1800
    assert surface.language == "romanized_nepali"
    assert surface.source == "surface_lexicon_v4.json"
    assert surface.size() >= 17000
    assert all(len(word) >= 5 and word.isascii() and word.isalpha() for word in english.words)
    assert all(len(word) >= 5 and word.isascii() and word.isalpha() for word in surface.words)
    assert "transaction" in english.words
    assert "gareko" in surface.words
    assert english.words_by_len
    assert surface.delete_index


def test_english_examples_case_and_edit_kinds() -> None:
    transcation = correct_typo("transcation")
    assert transcation == TypoCorrection(
        input="transcation",
        corrected="transaction",
        kind="english",
        edit_kind="transposition",
        source="english_wordlist.txt",
    )
    balnce = correct_typo("balnce")
    assert balnce is not None
    assert balnce.corrected == "balance"
    assert balnce.kind == "english"
    assert balnce.edit_kind == "insertion"
    accout = correct_typo("accout")
    assert accout is not None
    assert accout.corrected == "account"
    assert accout.edit_kind == "insertion"

    title = correct_typo("Transcation")
    assert title is not None and title.corrected == "Transaction"
    upper = correct_typo("ACCOUT")
    assert upper is not None and upper.corrected == "ACCOUNT"
    mixed_case = correct_typo("TrAnScAtIoN")
    assert mixed_case is not None and mixed_case.corrected == "transaction"


def test_romanized_nepali_unique_recovery_and_exact_protection() -> None:
    gareko = correct_typo("garekoo")
    assert gareko is not None
    assert gareko.corrected == "gareko"
    assert gareko.kind == "romanized_nepali"
    assert gareko.edit_kind == "deletion"
    assert gareko.source == "surface_lexicon_v4.json"
    namaste = correct_typo("namastee")
    assert namaste is not None and namaste.corrected == "namaste"
    assert correct_typo("Namastee") == TypoCorrection(
        input="Namastee",
        corrected="Namaste",
        kind="romanized_nepali",
        edit_kind="deletion",
        source="surface_lexicon_v4.json",
    )
    # Exact surface-lexicon keys always win over ED-1 neighbors.
    for exact in ("garek", "xain", "gareko", "khata", "paisa", "bhane"):
        assert correct_typo(exact) is None
    # Exact guarded English words are never changed.
    for english in ("account", "balance", "transaction", "Translation"):
        assert correct_typo(english) is None


def test_short_protected_non_alpha_and_ambiguous_tokens_untouched() -> None:
    for short in PROTECTED_SHORT_TOKENS:
        assert correct_typo(short) is None
    for token in ("", "a", "ma", "abcd", "tiye", "ab12cd", "12345", "गरeko", "trans cation"):
        assert correct_typo(token) is None
    # acount has two ED-1 English matches (account insertion, amount substitution).
    assert correct_typo("acount") is None
    assert correct_typo("blanace") is None


def test_apply_case_patterns() -> None:
    assert _apply_case("ACCOUT", "account") == "ACCOUNT"
    assert _apply_case("Accout", "account") == "Account"
    assert _apply_case("accout", "account") == "account"
    assert _apply_case("aCcOuT", "account") == "account"


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("abcde", "abxde", "substitution"),
        ("abcde", "bacde", "transposition"),
        ("abcde", "abced", "transposition"),
        ("abcde", "abcdef", "insertion"),
        ("abcde", "abxcde", "insertion"),
        ("abcdef", "abcde", "deletion"),
        ("abxcde", "abcde", "deletion"),
        ("abcde", "abcdf", "substitution"),
        ("abcde", "abxyz", None),
        ("abcde", "bacdf", None),
        ("abcde", "abcdefg", None),
        ("abc", "abxd", None),
        ("abc", "axyd", None),
        ("abc", "bcd", None),
    ],
)
def test_dl1_kind_branches(source: str, target: str, expected: str | None) -> None:
    assert _dl1_kind(source, target) == expected


def test_build_index_filters_and_synthetic_lookup_kinds() -> None:
    filtered = _build_index(
        {"abc", "abcd", "abcde", "abc1de", "गरeko"},
        language="english",
        source="synthetic",
        min_length=4,
    )
    assert filtered.size() == 2
    assert filtered.words == frozenset({"abcd", "abcde"})
    assert filtered.words_by_len[4] == frozenset({"abcd"})
    assert "abc" not in filtered.words_by_len

    deletion_idx = _build_index({"abcde"}, language="english", source="s", min_length=3)
    assert deletion_idx.lookup("abcdef") == ("abcde", "deletion")
    assert deletion_idx.lookup("ab") is None
    assert deletion_idx.lookup("zzzzz") is None

    insertion_idx = _build_index({"abcd"}, language="english", source="s", min_length=3)
    assert insertion_idx.lookup("abc") == ("abcd", "insertion")

    substitution_idx = _build_index({"abcde"}, language="english", source="s", min_length=3)
    assert substitution_idx.lookup("abxde") == ("abcde", "substitution")

    transposition_idx = _build_index({"abcde"}, language="english", source="s", min_length=3)
    assert transposition_idx.lookup("bacde") == ("abcde", "transposition")
    # Exact dictionary words and short tokens are ignored by lookup.
    assert transposition_idx.lookup("abcde") is None
    assert transposition_idx.lookup("ab") is None

    # Shared delete key but distance > 1 must be rejected.
    far_idx = _build_index({"bcd"}, language="english", source="s", min_length=3)
    assert far_idx.lookup("abc") is None
    assert far_idx._matches("abc") == {}


def test_synthetic_ambiguous_ties_and_tiebreak_rules() -> None:
    tie = _build_index({"cart", "cast"}, language="english", source="s", min_length=4)
    assert tie.lookup("cant") is None
    # Two transposition matches stay ambiguous.
    trans_tie = _build_index({"bacde", "acbde"}, language="english", source="s", min_length=5)
    assert trans_tie.lookup("abcde") is None
    # Transposition + insertion is not reduced to the transposition winner.
    mixed_tie = _build_index(
        {"bacde", "xabcde"}, language="english", source="s", min_length=5
    )
    assert mixed_tie.lookup("abcde") is None
    # A unique transposition beats a substitution alternative (real transcation case).
    trans_beats_sub = _build_index(
        {"transaction", "translation"}, language="english", source="s", min_length=5
    )
    assert trans_beats_sub.lookup("transcation") == ("transaction", "transposition")
    # Non-English indexes do not use the transposition tie-break.
    non_english = _build_index(
        {"transaction", "translation"}, language="romanized_nepali", source="s", min_length=5
    )
    assert non_english.lookup("transcation") is None
    # Repeated shared-delete matches for one word are deduplicated; exact
    # self-candidates are skipped inside _matches.
    repeated = _build_index({"bac"}, language="english", source="s", min_length=3)
    assert repeated._matches("abc") == {"bac": "transposition"}
    self_idx = _build_index({"abcde"}, language="english", source="s", min_length=3)
    assert self_idx._matches("abcde") == {}


def test_correct_typo_with_custom_indexes_covers_fallback_paths() -> None:
    english = _build_index(
        {"transaction", "translation"}, language="english", source="s", min_length=5
    )
    surface = _build_index(
        {"gareko"}, language="romanized_nepali", source="surface", min_length=5
    )
    assert correct_typo(
        "transcation", english_index=english, surface_index=surface
    ) == TypoCorrection(
        input="transcation",
        corrected="transaction",
        kind="english",
        edit_kind="transposition",
        source="s",
    )
    assert correct_typo("garekoo", english_index=english, surface_index=surface) == TypoCorrection(
        input="garekoo",
        corrected="gareko",
        kind="romanized_nepali",
        edit_kind="deletion",
        source="surface",
    )
    assert correct_typo("acount", english_index=english, surface_index=surface) is None
    # Exact surface token blocks even when the English index would match.
    surface_exact = _build_index(
        {"garek", "gareko"},
        language="romanized_nepali",
        source="surface",
        min_length=5,
    )
    assert correct_typo("garek", english_index=english, surface_index=surface_exact) is None


def test_typo_layer_latency_well_under_two_ms_per_100_chars() -> None:
    sentence = (
        "mero transcation balnce accout check gara ma xa ka ko ni ta "
        "account balance transaction gareko khata"
    )
    tokens = sentence.split()
    for _ in range(20):
        for token in tokens:
            correct_typo(token)
    iterations = 400
    started = time.perf_counter()
    for _ in range(iterations):
        for token in tokens:
            correct_typo(token)
    elapsed_ms_per_call = (time.perf_counter() - started) * 1000.0 / iterations
    ms_per_100_chars = elapsed_ms_per_call * 100.0 / len(sentence)
    assert ms_per_100_chars < 2.0
