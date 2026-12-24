"""Tests for nepglish_norm.phonetic_code."""

from __future__ import annotations

import pytest

from nepglish_norm.phonetic_code import MAX_CODE_LENGTH, phonetic_code
from tests.helpers import edit_distance, most_common_code_count

BHAYENA_VARIANTS = ["bhayena", "vayena", "vaena", "bhayana", "vayna", "vhayena", "bhaena"]
HUNCHA_VARIANTS = ["huncha", "hunchha", "hunxa", "hunachha", "hunchaa"]
KASTO_VARIANTS = ["kasto", "ksto", "kassto"]

# 40 word families: (name, variants, expected shared code) under v2 D20.
PHONETIC_FAMILIES: list[tuple[str, list[str], str]] = [
    ("cha", ["cha", "chha", "chhaa", "chaa"], "C"),
    ("garna", ["garna", "grna", "garnaa"], "GRN"),
    ("garnu", ["garnu", "grnu", "garnoo"], "GRNU"),
    ("garne", ["garne", "grne"], "GRNE"),
    ("gareko", ["gareko", "grko"], "GRKO"),
    ("garcha", ["garcha", "garchha", "garxa", "garchaa"], "GRC"),
    ("gardin", ["gardin", "grdin"], "GRDN"),
    ("bhanne", ["bhanne", "bhane", "bhnae"], "BNE"),
    ("bhayo", ["bhayo", "vayo", "bhyo"], "BYO"),
    ("bhancha", ["bhancha", "bhanchha", "bhanxa", "bhanchaa"], "BNC"),
    ("hoina", ["hoina", "haina", "hoena"], "HN"),
    ("chaina", ["chaina", "chhaina", "chainaa"], "CN"),
    ("hunu", ["hunu", "hunoo"], "HNU"),
    ("hola", ["hola", "holaa"], "HL"),
    ("pani", ["pani", "paani", "panni"], "PNI"),
    ("paisa", ["paisa", "paisaa", "paesa"], "PS"),
    ("kharcha", ["kharcha", "kharchha", "kharxa", "kharchaa"], "KRC"),
    ("kati", ["kati", "katee", "katti"], "KTI"),
    ("kasari", ["kasari", "ksari", "kasaree"], "KSRI"),
    ("kina", ["kina", "keena", "kinaa"], "KN"),
    ("kasle", ["kasle", "ksle"], "KSLE"),
    ("hamro", ["hamro", "hmro", "haamro"], "HMRO"),
    ("timro", ["timro", "tmro", "teemro"], "TMRO"),
    ("hajur", ["hajur", "hjur", "hajoor"], "HJR"),
    ("dhanyabad", ["dhanyabad", "dhanyavaad", "dhanyabaad"], "DNYBD"),
    ("namaste", ["namaste", "nmste", "namaaste"], "NMSTE"),
    ("kripaya", ["kripaya", "krpya", "kripayaa"], "KRPY"),
    ("samparka", ["samparka", "smparka", "samparkaa"], "SMPRK"),
    ("bhandina", ["bhandina", "bhandeena"], "BNDN"),
    ("bhanchu", ["bhanchu", "bhanchhu", "bhanxu"], "BNCU"),
    ("garchu", ["garchu", "garchhu", "garxu"], "GRCU"),
    ("yesle", ["yesle", "yessle"], "YSLE"),
    ("ahile", ["ahile", "aahile"], "AHLE"),
    ("bholi", ["bholi", "bholee"], "BLI"),
    ("aaja", ["aaja", "aja"], "AJ"),
    ("bihana", ["bihana", "bihaana"], "BHN"),
    ("beluka", ["beluka", "belukaa"], "BLK"),
    ("sathi", ["sathi", "sathee"], "STI"),
    ("khata", ["khata", "khaata"], "KT"),
    ("rupiya", ["rupiya", "rupaiya", "rupaya"], "RPY"),
]


# --------------------------------------------------------------------- mandatory families
def test_bhayena_family() -> None:
    codes = [phonetic_code(w) for w in BHAYENA_VARIANTS]
    assert most_common_code_count(codes) >= 5
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            assert edit_distance(a, b) <= 2
    assert phonetic_code("bhayena") == "BYN"
    assert phonetic_code("bhaena") == "BN"


def test_huncha_family() -> None:
    codes = [phonetic_code(w) for w in HUNCHA_VARIANTS]
    assert most_common_code_count(codes) >= 5
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            assert edit_distance(a, b) <= 2
    assert set(codes) == {"HNC"}


def test_kasto_family() -> None:
    codes = [phonetic_code(w) for w in KASTO_VARIANTS]
    assert most_common_code_count(codes) >= 3
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            assert edit_distance(a, b) <= 2
    assert set(codes) == {"KSTO"}


# --------------------------------------------------------------------- 40 word families
@pytest.mark.parametrize(
    ("name", "variants", "expected"),
    PHONETIC_FAMILIES,
    ids=[name for name, _, _ in PHONETIC_FAMILIES],
)
def test_phonetic_family(name: str, variants: list[str], expected: str) -> None:
    assert len(expected) <= MAX_CODE_LENGTH
    for variant in variants:
        assert phonetic_code(variant) == expected, f"{name}: {variant}"


def test_forty_families_are_defined() -> None:
    assert len(PHONETIC_FAMILIES) == 40


# --------------------------------------------------------------------- rule tests for D5 additions
def test_rule_v_merges_with_b() -> None:
    assert phonetic_code("vayena") == phonetic_code("bhayena") == "BYN"
    assert phonetic_code("vhayena") == "BYN"


def test_rule_x_is_chh() -> None:
    assert phonetic_code("hunxa") == phonetic_code("huncha") == "HNC"
    assert phonetic_code("garxa") == phonetic_code("garcha") == "GRC"


def test_rule_f_is_ph() -> None:
    assert phonetic_code("kafi") == phonetic_code("kaphi") == "KPI"


def test_rule_z_is_j() -> None:
    assert phonetic_code("bazar") == phonetic_code("bajaar") == "BJR"


# --------------------------------------------------------------------- D20 final inherent schwa
@pytest.mark.parametrize(
    ("devanagari", "roman", "expected"),
    [
        ("काम", "kaam", "KM"),
        ("नाम", "naam", "NM"),
        ("राम", "raam", "RM"),
        ("घर", "ghar", "GR"),
        ("बजार", "bazar", "BJR"),
        ("बजार", "bajaar", "BJR"),
        ("सम्पर्क", "samparka", "SMPRK"),
        ("आमा", "aama", "AM"),
        ("गर्न", "garna", "GRN"),
        ("भएन", "bhaena", "BN"),
        ("हुन्छ", "huncha", "HNC"),
    ],
)
def test_d20_final_schwa_alignment_across_scripts(
    devanagari: str, roman: str, expected: str
) -> None:
    assert phonetic_code(devanagari) == expected
    assert phonetic_code(roman) == expected


def test_d20_final_vowels_other_than_short_a_are_kept() -> None:
    assert phonetic_code("kati") == "KTI"
    assert phonetic_code("ko") == "KO"
    assert phonetic_code("garnu") == "GRNU"
    assert phonetic_code("mero") == "MRO"
    assert phonetic_code("bhayo") == "BYO"


def test_d20_single_symbol_codes_are_not_emptied() -> None:
    assert phonetic_code("a") == "A"
    assert phonetic_code("aa") == "A"
    assert phonetic_code("i") == "I"


# --------------------------------------------------------------------- Devanagari transliteration
@pytest.mark.parametrize(
    ("devanagari", "roman", "expected"),
    [
        ("भएन", "bhaena", "BN"),
        ("हुन्छ", "huncha", "HNC"),
        ("कस्तो", "kasto", "KSTO"),
        ("मेरो", "mero", "MRO"),
        ("को", "ko", "KO"),
        ("कति", "kati", "KTI"),
        ("छ", "cha", "C"),
        ("यो", "yo", "YO"),
        ("भयो", "bhayo", "BYO"),
        ("पनि", "pani", "PNI"),
        ("पानी", "paani", "PNI"),
        ("गर्नु", "garnu", "GRNU"),
    ],
)
def test_devanagari_transliteration_gives_same_code_as_common_roman(
    devanagari: str, roman: str, expected: str
) -> None:
    assert phonetic_code(devanagari) == expected
    assert phonetic_code(roman) == expected


def test_devanagari_nukta_and_precomposed_nukta_letters() -> None:
    assert phonetic_code("\u0915\u093c") == "Q"
    assert phonetic_code("\u0958") == "Q"
    assert phonetic_code("\u095b") == phonetic_code("\u091c\u093c") == "J"


def test_devanagari_virama_with_zwnj_and_standalone_marks() -> None:
    assert phonetic_code("क्\u200cष") == "KS"
    assert phonetic_code("\u093e") == "A"  # standalone matra
    assert phonetic_code("\u0902") == "N"  # anusvara
    assert phonetic_code("\u0903") == "H"  # visarga
    assert phonetic_code("५०") == "50"  # Devanagari digits
    assert phonetic_code("\u094d\u093c\u200d") == ""  # only virama/nukta/ZWJ


# --------------------------------------------------------------------- edge cases
def test_empty_string() -> None:
    assert phonetic_code("") == ""


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("a", "A"),
        ("k", "K"),
        ("ka", "K"),
        ("aeiou", "AO"),
        ("aeiouAEIOU", "AO"),
        ("123", "123"),
        ("123000", "1230"),
        ("5000", "50"),
        ("KASTO", "KSTO"),
        ("BhAyEnA", "BYN"),
        ("kkkk", "K"),
        ("kka", "K"),
        ("aa", "A"),
        ("chh", "C"),
        ("v", "B"),
    ],
)
def test_edge_cases(word: str, expected: str) -> None:
    assert phonetic_code(word) == expected


def test_code_length_cap_keeps_first_four_and_last_two() -> None:
    # 7 consonant symbols (no digraphs) -> first 4 (BCDP) + last 2 (MN)
    assert phonetic_code("bcdfgmn") == "BCDPMN"


def test_exact_six_symbols_are_not_truncated() -> None:
    assert phonetic_code("hunuparne") == "HNPRNE"
    assert len(phonetic_code("hunuparne")) == 6
    assert phonetic_code("samparka") == "SMPRK"
    assert len(phonetic_code("samparka")) == 5
