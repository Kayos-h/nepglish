"""Tests for nepglish_norm.unicode_repair."""

from __future__ import annotations

import pytest

from nepglish_norm.unicode_repair import _MOJIBAKE_MAP, RepairEvent, repair_unicode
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


def test_zwj_removed_in_valid_nepali_form_garyo_is_documented_behavior() -> None:
    # Valid Nepali orthography sometimes uses ZWJ (e.g. गर्‍यो). The brief's
    # rule 4 removes ZWJ everywhere, so the expected v2 behavior is गर्यो.
    text = "\u0917\u0930\u094d\u200d\u092f\u094b"  # गर्‍यो (with ZWJ)
    repaired, events = repair_unicode(text)
    assert repaired == "\u0917\u0930\u094d\u092f\u094b"  # गर्यो
    assert len(events) == 1
    assert events[0].rule == "zwj_remove"
    assert events[0].original == "\u200d"
    assert events[0].repaired == ""
    assert events[0].offset == 3
    assert repair_unicode(repaired) == (repaired, [])


def test_zwj_edge_cases_between_devanagari_and_after_zwnj() -> None:
    repaired, events = repair_unicode("\u092d\u090f\u0928\u200d\u092d\u0928\u0947")
    assert repaired == "\u092d\u090f\u0928\u092d\u0928\u0947"
    assert [event.rule for event in events] == ["zwj_remove"]

    repaired_run, events_run = repair_unicode("\u0915\u200d\u200d\u0937")
    assert repaired_run == "\u0915\u0937"
    assert events_run[0].original == "\u200d\u200d"
    assert events_run[0].offset == 1

    # ZWJ removed first, then the legitimate ZWNJ after virama is preserved.
    repaired_mixed, events_mixed = repair_unicode("\u0915\u094d\u200c\u200d\u0937")
    assert repaired_mixed == "\u0915\u094d\u200c\u0937"
    assert [event.rule for event in events_mixed] == ["zwj_remove"]


def test_all_curated_mojibake_entries_are_covered_and_unique() -> None:
    assert len(_MOJIBAKE_MAP) == 64
    assert all(len(key) == 3 for key in _MOJIBAKE_MAP)
    for key, value in _MOJIBAKE_MAP.items():
        repaired, events = repair_unicode(key)
        assert repaired == value
        assert [event.rule for event in events] == ["mojibake_fix"]
        assert events[0].original == key
        assert events[0].offset == 0


@pytest.mark.parametrize(
    ("mojibake", "expected"),
    [
        (
            "\xe0\xa4\u2022\xe0\xa4\xbf\xe0\xa4\xa4\xe0\xa4\xbe\xe0\xa4\xac",
            "किताब",
        ),
        ("\xe0\xa4\xac\xe0\xa4\u0153\xe0\xa4\xbe\xe0\xa4\xb0", "बजार"),
        ("\xe0\xa4\u0161\xe0\xa5\u2021\xe0\xa4\u2022", "चेक"),
        ("\xe0\xa4\xab\xe0\xa5\u2039\xe0\xa4\xa8", "फोन"),
        ("\xe0\xa4\u2014\xe0\xa4\xbe\xe0\xa4\xa1\xe0\xa5\u20ac", "गाडी"),
        (
            "\xe0\xa4\u2022\xe0\xa4\xbf\xe0\xa4\xa4\xe0\xa4\xbe\xe0\xa4\xac "
            "\xe0\xa4\xb0 \xe0\xa4\u0161\xe0\xa5\u2021\xe0\xa4\u2022",
            "किताब र चेक",
        ),
        ("\xe0\xa5\xab\xe0\xa5\xa6\xe0\xa5\xa6\xe0\xa5\xa6", "५०००"),
        (
            "\xe0\xa4\u2020\xe0\xa4\u0153 \xe0\xa4\xac\xe0\xa4\u0153\xe0\xa4\xbe"
            "\xe0\xa4\xb0\xe0\xa5\xa4",
            "आज बजार।",
        ),
    ],
)
def test_mojibake_regression_sequences(mojibake: str, expected: str) -> None:
    repaired, events = repair_unicode(mojibake)
    assert repaired == expected
    assert events
    assert all(event.rule == "mojibake_fix" for event in events)


def test_unmapped_ambiguous_mojibake_is_left_alone() -> None:
    # Characters whose UTF-8 bytes hit cp1252-undefined bytes (ए, ऐ, झ, ु, ँ, ्)
    # are intentionally omitted from the curated table; replacement-char forms
    # stay untouched instead of guessing.
    for text in ("\u00e0\u00a4\ufffd", "\u00e0\u00a4\u008f"):
        repaired, events = repair_unicode(text)
        assert repaired == text
        assert events == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Real-corpus regression: a misplaced matra moved onto a cluster that
        # already carries the same matra must collapse immediately, not leave a
        # second-pass repair for the next call.
        ("अाभारि", "अभारि"),
        ("अभाारि", "अभारि"),
        # Multiple misplaced matras before one consonant: reorder to a fixpoint.
        ("िाक", "किा"),
        ("िीक", "किी"),
        ("भएन िक", "भएन कि"),
        ("िक्ष", "क्षि"),
    ],
)
def test_matra_reorder_is_idempotent_in_one_call(text: str, expected: str) -> None:
    repaired, events = repair_unicode(text)
    assert repaired == expected
    assert events
    second, second_events = repair_unicode(repaired)
    assert second == repaired
    assert second_events == []

