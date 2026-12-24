"""Tests for nepglish_norm.tokenizer."""

from __future__ import annotations

import pytest

from nepglish_norm.tokenizer import Script, Token, tokenize

TokenizerCase = tuple[str, list[tuple[str, str]]]

TOKENIZER_CASES: list[TokenizerCase] = [
    # 1. plain Latin sentence
    (
        "mero account ko balance kati cha",
        [
            ("mero", "latin"),
            ("account", "latin"),
            ("ko", "latin"),
            ("balance", "latin"),
            ("kati", "latin"),
            ("cha", "latin"),
        ],
    ),
    # 2. Devanagari + attached question mark
    (
        "मेरो खाताको ब्यालेन्स कति छ?",
        [
            ("मेरो", "devanagari"),
            ("खाताको", "devanagari"),
            ("ब्यालेन्स", "devanagari"),
            ("कति", "devanagari"),
            ("छ", "devanagari"),
            ("?", "punct"),
        ],
    ),
    # 3. Arabic digits inside a sentence
    ("aaja 5000 pathako", [("aaja", "latin"), ("5000", "digit"), ("pathako", "latin")]),
    # 4. Devanagari digits
    ("mero ५००० balance", [("mero", "latin"), ("५०००", "digit"), ("balance", "latin")]),
    # 5. number glued to Latin suffix -> digit + latin
    ("5000ko", [("5000", "digit"), ("ko", "latin")]),
    # 6. Latin glued to trailing digit -> latin + digit
    ("bhaneko5", [("bhaneko", "latin"), ("5", "digit")]),
    # 7. alternating Latin / digit runs
    ("abc123def", [("abc", "latin"), ("123", "digit"), ("def", "latin")]),
    # 8. e-mail address is one atomic "other" token
    (
        "contact me at mero@gmail.com please",
        [
            ("contact", "latin"),
            ("me", "latin"),
            ("at", "latin"),
            ("mero@gmail.com", "other"),
            ("please", "latin"),
        ],
    ),
    # 9. URL is one atomic "other" token
    (
        "visit https://example.com/pay?id=5 now",
        [
            ("visit", "latin"),
            ("https://example.com/pay?id=5", "other"),
            ("now", "latin"),
        ],
    ),
    # 10. emoji -> other
    (
        "mero naam 😀 ho",
        [("mero", "latin"), ("naam", "latin"), ("😀", "other"), ("ho", "latin")],
    ),
    # 11. emoji with skin-tone modifier stays one token
    (
        "thumbs 👍🏽 ramro",
        [("thumbs", "latin"), ("👍🏽", "other"), ("ramro", "latin")],
    ),
    # 12. consecutive punctuation grouped
    ("kasto cha??", [("kasto", "latin"), ("cha", "latin"), ("??", "punct")]),
    # 13. Devanagari with danda punctuation
    (
        "भएन भने फेरि सम्पर्क गर्नुहोस्।",
        [
            ("भएन", "devanagari"),
            ("भने", "devanagari"),
            ("फेरि", "devanagari"),
            ("सम्पर्क", "devanagari"),
            ("गर्नुहोस्", "devanagari"),
            ("।", "punct"),
        ],
    ),
    # 14. punctuation attached to words, separated by spaces
    (
        "yo (kaam) bhayena!",
        [
            ("yo", "latin"),
            ("(", "punct"),
            ("kaam", "latin"),
            (")", "punct"),
            ("bhayena", "latin"),
            ("!", "punct"),
        ],
    ),
    # 15. currency symbol -> other, adjacent to digits
    (
        "₹5000 ko payment",
        [("₹", "other"), ("5000", "digit"), ("ko", "latin"), ("payment", "latin")],
    ),
]


def expected_tokens(text: str, pairs: list[tuple[str, str]]) -> list[Token]:
    """Build expected tokens with offsets located sequentially in ``text``."""
    tokens: list[Token] = []
    cursor = 0
    for token_text, script in pairs:
        start = text.index(token_text, cursor)
        end = start + len(token_text)
        tokens.append(Token(text=token_text, script=script, start=start, end=end))  # type: ignore[arg-type]
        cursor = end
    return tokens


@pytest.mark.parametrize(
    ("text", "pairs"),
    TOKENIZER_CASES,
    ids=[f"case-{i + 1:02d}" for i in range(len(TOKENIZER_CASES))],
)
def test_tokenizer_cases(text: str, pairs: list[tuple[str, str]]) -> None:
    tokens = tokenize(text)
    assert tokens == expected_tokens(text, pairs)
    for token in tokens:
        assert text[token.start : token.end] == token.text
        assert token.script != "mixed"


def test_offsets_are_ordered_non_overlapping_and_reconstruct_input() -> None:
    for text, _ in TOKENIZER_CASES:
        tokens = tokenize(text)
        cursor = 0
        for token in tokens:
            assert token.start >= cursor
            assert token.end > token.start
            assert token.text == text[token.start : token.end]
            cursor = token.end
        parts: list[str] = []
        position = 0
        for tok in tokens:
            parts.append(text[position : tok.start])
            parts.append(tok.text)
            position = tok.end
        parts.append(text[position:])
        assert "".join(parts) == text


def test_empty_and_whitespace_only_return_no_tokens() -> None:
    assert tokenize("") == []
    assert tokenize("   \t\n  ") == []


def test_punctuation_attached_to_word_without_space() -> None:
    text = "mero naam ram."
    assert tokenize(text) == expected_tokens(
        text, [("mero", "latin"), ("naam", "latin"), ("ram", "latin"), (".", "punct")]
    )


def test_email_followed_by_sentence_period() -> None:
    text = "write to a@b.com."
    assert tokenize(text) == expected_tokens(
        text, [("write", "latin"), ("to", "latin"), ("a@b.com", "other"), (".", "punct")]
    )


def test_non_nepali_non_english_scripts_are_other_tokens() -> None:
    assert tokenize("你好 世界") == expected_tokens(
        "你好 世界", [("你好", "other"), ("世界", "other")]
    )
    assert tokenize("مرحبا") == expected_tokens("مرحبا", [("مرحبا", "other")])


def test_zwnj_between_devanagari_stays_inside_token() -> None:
    text = "क्\u200cष लेख्नुहोस्"
    tokens = tokenize(text)
    assert tokens == expected_tokens(text, [("क्\u200cष", "devanagari"), ("लेख्नुहोस्", "devanagari")])


def test_devanagari_digits_alone_are_digit_tokens() -> None:
    text = "५०००"
    assert tokenize(text) == expected_tokens(text, [("५०००", "digit")])


def test_mixed_label_is_never_emitted() -> None:
    scripts: set[Script] = set()
    for text, _ in TOKENIZER_CASES:
        scripts.update(token.script for token in tokenize(text))
    assert "mixed" not in scripts


def test_straight_apostrophe_contractions_stay_single_tokens() -> None:
    text = "I don't know, it's can't didn't won't"
    assert tokenize(text) == expected_tokens(
        text,
        [
            ("I", "latin"),
            ("don't", "latin"),
            ("know", "latin"),
            (",", "punct"),
            ("it's", "latin"),
            ("can't", "latin"),
            ("didn't", "latin"),
            ("won't", "latin"),
        ],
    )


def test_curly_apostrophe_contractions_stay_single_tokens() -> None:
    text = "I don\u2019t know, it\u2019s can\u2019t didn\u2019t won\u2019t"
    assert tokenize(text) == expected_tokens(
        text,
        [
            ("I", "latin"),
            ("don\u2019t", "latin"),
            ("know", "latin"),
            (",", "punct"),
            ("it\u2019s", "latin"),
            ("can\u2019t", "latin"),
            ("didn\u2019t", "latin"),
            ("won\u2019t", "latin"),
        ],
    )


def test_quotes_around_nepali_token_are_punctuation() -> None:
    text = "'pani' ko rate"
    assert tokenize(text) == expected_tokens(
        text,
        [
            ("'", "punct"),
            ("pani", "latin"),
            ("'", "punct"),
            ("ko", "latin"),
            ("rate", "latin"),
        ],
    )
    curly = "\u2018pani\u2019 ko rate"
    assert tokenize(curly) == expected_tokens(
        curly,
        [
            ("\u2018", "punct"),
            ("pani", "latin"),
            ("\u2019", "punct"),
            ("ko", "latin"),
            ("rate", "latin"),
        ],
    )
    double = '"pani" ko rate'
    assert tokenize(double) == expected_tokens(
        double,
        [
            ('"', "punct"),
            ("pani", "latin"),
            ('"', "punct"),
            ("ko", "latin"),
            ("rate", "latin"),
        ],
    )


def test_contraction_inside_quotes_is_one_token() -> None:
    text = "'don't'"
    assert tokenize(text) == expected_tokens(
        text, [("'", "punct"), ("don't", "latin"), ("'", "punct")]
    )
    trailing = "don't."
    assert tokenize(trailing) == expected_tokens(
        trailing, [("don't", "latin"), (".", "punct")]
    )


def test_zwj_emoji_sequence_is_one_other_token() -> None:
    text = "family 👨\u200d👩\u200d👧 ramro"
    assert tokenize(text) == expected_tokens(
        text, [("family", "latin"), ("👨\u200d👩\u200d👧", "other"), ("ramro", "latin")]
    )
