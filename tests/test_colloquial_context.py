"""Tests for nepglish_norm.colloquial_context (UI-side colloquial cues)."""

from __future__ import annotations

import pytest

from nepglish_norm.colloquial_context import (
    GAI_PREFIXES,
    KA_NEXT_VERBS,
    MANI_PREV_LOCATION_CUES,
    colloquial_cue,
)
from nepglish_norm.tokenizer import tokenize


def _cue_at(text: str, word: str) -> object:
    tokens = tokenize(text)
    for index, token in enumerate(tokens):
        if token.text.lower() == word:
            return colloquial_cue(tokens, index)
    raise AssertionError(f"token {word!r} not found in {text!r}")


def _cue(text: str, index: int) -> object:
    return colloquial_cue(tokenize(text), index)


def test_tiye_maps_to_thiye() -> None:
    cue = _cue_at("maile gareko tiye", "tiye")
    assert cue is not None
    assert cue.output == "थिएँ"
    assert cue.rule == "colloquial_surface"
    assert cue.status == "Resolved (colloquial surface)"
    assert cue.consume == 1
    assert "tiye" in cue.reason and "थिएँ" in cue.reason
    upper = _cue_at("Tiye", "tiye")
    assert upper is not None and upper.output == "थिएँ"


@pytest.mark.parametrize("verb", sorted(KA_NEXT_VERBS))
def test_ka_before_verb_maps_to_kaha(verb: str) -> None:
    cue = _cue_at(f"ka {verb}", "ka")
    assert cue is not None
    assert cue.output == "कहाँ"
    assert cue.rule == "colloquial_surface"
    assert f"'{verb}'" in cue.reason
    assert "कहाँ" in cue.reason


@pytest.mark.parametrize("text", ["ka", "ka ko", "ka ghar", "paisa ka dherai", "mero ka"])
def test_ka_without_following_verb_stays_uncued(text: str) -> None:
    assert _cue_at(text, "ka") is None


def test_ka_after_punctuation_or_at_end_has_no_lookahead() -> None:
    tokens = tokenize("ka")
    assert colloquial_cue(tokens, 0) is None
    tokens2 = tokenize("ka , gayo")
    assert colloquial_cue(tokens2, 0) is None  # next token is punctuation


@pytest.mark.parametrize("prev", sorted(MANI_PREV_LOCATION_CUES))
def test_mani_after_account_location_maps(prev: str) -> None:
    cue = _cue_at(f"{prev} mani", "mani")
    assert cue is not None
    assert cue.output == "मा नि"
    assert cue.rule == "colloquial_surface"
    assert prev in cue.reason


@pytest.mark.parametrize("text", ["mani", "mero mani", "ram mani", "khata"])
def test_mani_without_location_context_stays_uncued(text: str) -> None:
    tokens = tokenize(text)
    for index in range(len(tokens)):
        assert colloquial_cue(tokens, index) is None


@pytest.mark.parametrize("prefix", sorted(GAI_PREFIXES))
def test_gai_sakyo_phrase(prefix: str) -> None:
    cue = _cue_at(f"{prefix} sakyo", prefix)
    assert cue is not None
    assert cue.output == "गइसक्यो"
    assert cue.rule == "colloquial_phrase"
    assert cue.consume == 2
    assert cue.status == "Resolved (colloquial phrase)"
    assert prefix in cue.reason and "गइसक्यो" in cue.reason


@pytest.mark.parametrize("text", ["gai", "gayi", "gai gayo", "sakyo"])
def test_gai_requires_sakyo_next(text: str) -> None:
    tokens = tokenize(text)
    for index in range(len(tokens)):
        assert colloquial_cue(tokens, index) is None


def test_non_latin_and_out_of_range_return_none() -> None:
    tokens = tokenize("थिएँ ka gayo")
    assert colloquial_cue(tokens, 0) is None
    assert colloquial_cue(tokens, -1) is None
    assert colloquial_cue(tokens, len(tokens)) is None
    assert colloquial_cue([], 0) is None
