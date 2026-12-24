"""Shared test data and helpers for the nepglish_norm test suite."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_lines(name: str) -> list[str]:
    """Load stripped non-empty lines from a fixture file (UTF-8)."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip()]


MIXED_SENTENCES_50: list[str] = load_lines("mixed_sentences_50.txt")
CLEAN_DEVANAGARI_50: list[str] = load_lines("clean_devanagari_50.txt")
BENCHMARK_1000: list[str] = load_lines("benchmark_1000.txt")

# 25 broken Unicode cases: (broken, expected_repaired, named_rule).
# Every case is constructed from a documented failure mode (see DECISIONS.md).
BROKEN_UNICODE_CASES: list[tuple[str, str, str]] = [
    # --- nfc_normalize: precomposed nukta letters U+0958..U+095C are not NFC;
    # NFC decomposes them to consonant + nukta (U+093C).
    ("\u0958\u093e\u0928\u0942\u0928", "\u0915\u093c\u093e\u0928\u0942\u0928", "nfc_normalize"),
    ("\u0959\u092c\u0930", "\u0916\u093c\u092c\u0930", "nfc_normalize"),
    ("\u095a\u0930\u0940\u092c", "\u0917\u093c\u0930\u0940\u092c", "nfc_normalize"),
    ("\u095b\u0930\u0941\u0930\u0940", "\u091c\u093c\u0930\u0941\u0930\u0940", "nfc_normalize"),
    ("\u095c\u093e\u0915", "\u0921\u093c\u093e\u0915", "nfc_normalize"),
    # --- mojibake_fix: UTF-8 Devanagari bytes decoded as cp1252.
    ("\xe0\xa4\u2022\xe0\xa4\xbe\xe0\xa4\xae", "काम", "mojibake_fix"),
    ("\xe0\xa4\xaa\xe0\xa4\xbe\xe0\xa4\xa8\xe0\xa5\u20ac", "पानी", "mojibake_fix"),
    ("\xe0\xa4\xae\xe0\xa5\u2021\xe0\xa4\xb0\xe0\xa5\u2039", "मेरो", "mojibake_fix"),
    ("\xe0\xa4\xaa\xe0\xa5\u02c6\xe0\xa4\xb8\xe0\xa4\xbe", "पैसा", "mojibake_fix"),
    (
        "\xe0\xa4\u2020\xe0\xa4\u0153 \xe0\xa4\xac\xe0\xa4\u0153\xe0\xa4\xbe\xe0\xa4\xb0",
        "आज बजार",
        "mojibake_fix",
    ),
    # --- collapse_combining_marks: repeated identical combining marks.
    ("\u0915\u093c\u093c", "\u0915\u093c", "collapse_combining_marks"),
    ("\u0928\u0902\u0902", "\u0928\u0902", "collapse_combining_marks"),
    (
        "\u0928\u092e\u0938\u094d\u0924\u0947\u0947",
        "\u0928\u092e\u0938\u094d\u0924\u0947",
        "collapse_combining_marks",
    ),
    ("\u0928\u0926\u0940\u0940", "\u0928\u0926\u0940", "collapse_combining_marks"),
    # --- zwnj_remove / zwj_remove.
    (
        "\u0917\u0930\u094d\u0928\u200c\u0915\u094b",
        "\u0917\u0930\u094d\u0928\u0915\u094b",
        "zwnj_remove",
    ),
    (
        "\u0915\u094d\u200c\u0937\u200c\u0915\u094b",
        "\u0915\u094d\u200c\u0937\u0915\u094b",
        "zwnj_remove",
    ),
    (
        "\u0917\u0930\u094d\u0928\u200c\u200c\u0915\u094b",
        "\u0917\u0930\u094d\u0928\u0915\u094b",
        "zwnj_remove",
    ),
    (
        "\u092e\u0947\u0930\u094b\u200d\u0916\u093e\u0924\u093e",
        "\u092e\u0947\u0930\u094b\u0916\u093e\u0924\u093e",
        "zwj_remove",
    ),
    # --- matra_reorder: misplaced vowel signs before their consonant/cluster.
    ("\u093f\u0918\u0930", "\u0918\u093f\u0930", "matra_reorder"),
    ("\u093f\u0915\u0924\u093e\u092c", "\u0915\u093f\u0924\u093e\u092c", "matra_reorder"),
    ("\u092d\u090f\u0928 \u093f\u0915", "\u092d\u090f\u0928 \u0915\u093f", "matra_reorder"),
    ("\u093f\u0915\u094d\u0937", "\u0915\u094d\u0937\u093f", "matra_reorder"),
    # --- trim_boundary_zero_width: BOM / zero-width chars at boundaries.
    (
        "\ufeff\u0928\u092e\u0938\u094d\u0924\u0947",
        "\u0928\u092e\u0938\u094d\u0924\u0947",
        "trim_boundary_zero_width",
    ),
    (
        "\u0928\u092e\u0938\u094d\u0924\u0947\u200b",
        "\u0928\u092e\u0938\u094d\u0924\u0947",
        "trim_boundary_zero_width",
    ),
    (
        "\u200b\ufeff\u092e\u0947\u0930\u094b \u0928\u093e\u092e\u200b",
        "\u092e\u0947\u0930\u094b \u0928\u093e\u092e",
        "trim_boundary_zero_width",
    ),
]

# 10 Preeti cases. Every Preeti string was produced by shuddha 0.1.1's public
# `unicode_to_preeti` (MIT licence, https://github.com/AnmolAdhikari/shuddha)
# from the documented Unicode sentence, and the expected value below is that
# source sentence. Additional verbatim public samples live in
# PUBLIC_PREETI_SAMPLES.
PREETI_CASES: list[tuple[str, str, str]] = [
    (
        "d]/f] vftfsf] Aofn]G; slt 5<",
        "मेरो खाताको ब्यालेन्स कति छ?",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "cfh %))) ?k}of k7fPsf] 5'",
        "आज ५००० रुपैया पठाएको छु",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "ef]ln laxfg !) ah] a}+sdf cfpg'xf]nf",
        "भोलि बिहान १० बजे बैंकमा आउनुहोला",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "tkfO{+sf] sf8{ gDa/ /fVg'xf]:",
        "तपाईंको कार्ड नम्बर राख्नुहोस्",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "of] sfd ePg eg] km]l/ ;Dks{ ug'{xf]:",
        "यो काम भएन भने फेरि सम्पर्क गर्नुहोस्",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "gd:t], d]/f] gfd /fd xf]",
        "नमस्ते, मेरो नाम राम हो",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "kf;j8{ kl/jt{g ug'{xf]:",
        "पासवर्ड परिवर्तन गर्नुहोस्",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "s[kof /sd :yfgfGt/0f ug'{xf]:",
        "कृपया रकम स्थानान्तरण गर्नुहोस्",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "a}+ssf] ;do laxfg !) ah]b]lv ;fFem $ ah];Dd xf]",
        "बैंकको समय बिहान १० बजेदेखि साँझ ४ बजेसम्म हो",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
    (
        "d]/f] 3/ sf7df8f}+df 5 / d a}+sdf sfd u5'{",
        "मेरो घर काठमाडौंमा छ र म बैंकमा काम गर्छु",
        "generated via shuddha.unicode_to_preeti from documented Unicode sentence",
    ),
]

# Verbatim public Preeti samples from shuddha's README and tests
# (https://github.com/AnmolAdhikari/shuddha, MIT licence).
PUBLIC_PREETI_SAMPLES: list[tuple[str, str]] = [
    ("g]kfn", "नेपाल"),
    ('sf7df08"', "काठमाण्डू"),
    ("lzIff dGqfno", "शिक्षा मन्त्रालय"),
]

ENGLISH_SENTENCES_10: list[str] = [
    "Please confirm the payment details for my account.",
    "I will call you tomorrow morning.",
    "The balance is not correct, please check.",
    "Thank you for your help and support.",
    "Your card has been blocked for security reasons.",
    "We received your request and will reply soon.",
    "The box was delivered on time.",
    "If you need any help, contact our office.",
    "This is a simple test of the system.",
    "Kindly share the invoice before Friday.",
]

ROMANIZED_SENTENCES_10: list[str] = [
    "mero account ko balance kati cha",
    "aaja 5000 pathako bhayena ki bhayena bhanne confirm gardin na",
    "yo kaam bhayena bhane malai bhaninu hola",
    "kasto chha halkhabar timro",
    "huncha huncha ma aaja aauchu",
    "kasari garna parcha malai batau na",
    "timro naam k ho",
    "bholi bhetaula hai",
    "paisa pathaunu parne ho ki nai",
    "ghar ma kati jana chhan",
]


def edit_distance(a: str, b: str) -> int:
    """Return the Levenshtein edit distance between two strings."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def find_replacement(result: Any, original: str) -> Any:
    """Return the first Replacement in ``result`` whose original == ``original``."""
    for replacement in result.replacements:
        if replacement.original == original:
            return replacement
    raise AssertionError(f"no Replacement recorded for {original!r}")


def most_common_code_count(codes: list[str]) -> int:
    """Return how many times the most frequent code appears."""
    if not codes:
        return 0
    return Counter(codes).most_common(1)[0][1]
