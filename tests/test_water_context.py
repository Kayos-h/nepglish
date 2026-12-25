"""Tests for nepglish_norm.water_context (targeted deterministic pani cues)."""

from __future__ import annotations

import pytest

from nepglish_norm.tokenizer import tokenize
from nepglish_norm.water_context import (
    WATER_CONTAINER_NOUNS,
    WATER_NEXT_CUES,
    WATER_PREV_CUES,
    is_latin_water_token,
    water_context_reason,
)


def _reason(text: str, index: int | None = None) -> str | None:
    tokens = tokenize(text)
    if index is None:
        index = next(
            (i for i, token in enumerate(tokens) if is_latin_water_token(token)),
            0,
        )
    return water_context_reason(tokens, index)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("pani ko bottle", "pani + ko + bottle container"),
        ("pani ko glass", "pani + ko + glass container"),
        ("pani को bottle", "pani + को + bottle container"),
        ("pani ko बोतल", "pani + ko + बोतल container"),
        ("pani khanu", "pani + khanu drink/container cue"),
        ("pani paryo", "pani + paryo drink/container cue"),
        ("pani bottle", "pani + bottle drink/container cue"),
        ("tato pani", "tato + pani temperature/container cue"),
        ("sital pani", "sital + pani temperature/container cue"),
        ("bottle pani", "bottle + pani temperature/container cue"),
        ("paani ko cup", "pani + ko + cup container"),
        ("Pani Ko Bottle", "pani + ko + bottle container"),
    ],
)
def test_water_context_reasons(text: str, reason: str) -> None:
    assert _reason(text) == reason


@pytest.mark.parametrize(
    "text",
    [
        "pani",
        "pani cha",
        "ma pani",
        "pani ko",
        "pani ko dham",
        "mero naam",
        "khana",
        "पानी",
        "Pani",
    ],
)
def test_no_water_context_reason(text: str) -> None:
    tokens = tokenize(text)
    for index in range(len(tokens)):
        assert water_context_reason(tokens, index) is None


def test_out_of_range_indices_return_none() -> None:
    tokens = tokenize("pani ko bottle")
    assert water_context_reason(tokens, -1) is None
    assert water_context_reason(tokens, len(tokens)) is None
    assert water_context_reason([], 0) is None


def test_is_latin_water_token() -> None:
    tokens = tokenize("pani paani Pani पानी bottle")
    flags = [is_latin_water_token(token) for token in tokens]
    assert flags == [True, True, True, False, False]


def test_cue_sets_are_populated_and_specific() -> None:
    assert {"bottle", "glass", "बोतल", "गिलास"} <= WATER_CONTAINER_NOUNS
    assert {"khanu", "paryo", "खानु"} <= WATER_NEXT_CUES
    assert {"tato", "sital", "bottle", "glass", "तातो"} <= WATER_PREV_CUES
