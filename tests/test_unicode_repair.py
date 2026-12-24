"""Tests for nepglish_norm.unicode_repair."""

from __future__ import annotations

import pytest

from nepglish_norm.unicode_repair import RepairEvent, repair_unicode
from tests.helpers import BROKEN_UNICODE_CASES


@pytest.mark.parametrize(
    ("broken", "expected", "rule"),
    BROKEN_UNICODE_CASES,
    ids=[f"case-{i + 1:02d}-{rule}" for i, (_, _, rule) in enumerate(BROKEN_UNICODE_CASES)],
)
def test_broken_string_is_repaired_with_named_rule(broken: str, expected: str, rule: str) -> None:
    repaired, events = repair_unicode(broken)
    assert repaired == expected
    assert events, f"expected at least one RepairEvent for rule {rule}"
    assert any(event.rule == rule for event in events)
    assert all(isinstance(event, RepairEvent) for event in events)


@pytest.mark.parametrize(
    ("broken", "expected", "rule"),
    BROKEN_UNICODE_CASES,
    ids=[f"case-{i + 1:02d}-{rule}" for i, (_, _, rule) in enumerate(BROKEN_UNICODE_CASES)],
)
def test_repair_is_idempotent(broken: str, expected: str, rule: str) -> None:
    once, _ = repair_unicode(broken)
    twice, events = repair_unicode(once)
    assert twice == once
    assert events == []


def test_case_count_is_25() -> None:
    assert len(BROKEN_UNICODE_CASES) == 25
    rules = {rule for _, _, rule in BROKEN_UNICODE_CASES}
    assert rules == {
        "nfc_normalize",
        "mojibake_fix",
        "collapse_combining_marks",
        "zwnj_remove",
        "zwj_remove",
        "matra_reorder",
        "trim_boundary_zero_width",
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "\n\t",
        "hello world",
        "mero account ko balance kati cha?",
        "Hello, world! 123",
        "cafe\u0301",  # decomposed Latin is not NFC and is normalized
    ],
)
def test_ascii_and_latin_are_not_corrupted(text: str) -> None:
    repaired, events = repair_unicode(text)
    if text == "cafe\u0301":
        assert repaired == "caf\u00e9"
        assert [event.rule for event in events] == ["nfc_normalize"]
    else:
        assert repaired == text
        assert events == []


@pytest.mark.parametrize(
    "text",
    [
        "मेरो खाताको ब्यालेन्स कति छ?",
        "क्\u200cष लेख्नुहोस्।",
        "किताब",
        "आज ५००० रुपैया पठाएको छु।",
    ],
)
def test_valid_devanagari_is_unchanged(text: str) -> None:
    repaired, events = repair_unicode(text)
    assert repaired == text
    assert events == []


def test_zwnj_after_virama_is_preserved() -> None:
    text = "क्\u200cष"
    repaired, events = repair_unicode(text)
    assert repaired == text
    assert events == []


def test_event_fields_and_offset() -> None:
    text = "गर्न\u200cको"
    repaired, events = repair_unicode(text)
    assert repaired == "गर्नको"
    assert len(events) == 1
    event = events[0]
    assert event.original == "\u200c"
    assert event.repaired == ""
    assert event.rule == "zwnj_remove"
    assert event.offset == 4


def test_nfc_event_reports_whole_string_rule() -> None:
    broken = "\u0958\u093e\u0928\u0942\u0928"
    repaired, events = repair_unicode(broken)
    assert repaired == "\u0915\u093c\u093e\u0928\u0942\u0928"
    assert len(events) == 1
    assert events[0].rule == "nfc_normalize"
    assert events[0].original == broken
    assert events[0].repaired == repaired
    assert events[0].offset == 0


def test_empty_string_returns_empty_and_no_events() -> None:
    assert repair_unicode("") == ("", [])
