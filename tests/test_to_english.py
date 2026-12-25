"""Tests for nepglish_norm.to_english (deterministic pure-English helper)."""

from __future__ import annotations

import pytest

from nepglish_norm import normalize, pre_tts_normalize
from nepglish_norm.to_english import EnglishTranslation, to_english


def test_deterministic_same_input_same_output() -> None:
    text = "मेरो account को balance कति छ? pani को bottle"
    first = to_english(text)
    second = to_english(text)
    assert first == second
    assert isinstance(first, EnglishTranslation)
    assert to_english(normalize("mero naam ram ho").text).text == "my name is Ram"


@pytest.mark.parametrize(
    ("text", "expected", "unmapped", "unmapped_count", "translated", "english"),
    [
        ("मेरो नाम राम हो", "my name is Ram", (), 0, 4, 0),
        (
            "मेरो account को balance कति छ?",
            "how much is my account's balance?",
            (),
            0,
            4,
            2,
        ),
        ("Hello, मेरो नाम राम हो", "Hello, my name is Ram", (), 0, 4, 1),
        ("I don't know मेरो नाम", "I don't know my name", (), 0, 2, 3),
        ("pani को bottle", "bottle of water", (), 0, 2, 1),
        ("पानी को bottle", "bottle of water", (), 0, 2, 1),
        ("पानी", "water", (), 0, 1, 0),
        ("दूध को गिलास", "glass of milk", (), 0, 3, 0),
        ("चिया को कप", "cup of tea", (), 0, 3, 0),
        ("पानी को बोतल", "bottle of water", (), 0, 3, 0),
        ("यो कस्तो छ?", "how is this?", (), 0, 3, 0),
        ("मेरो नाम के हो", "what is my name", (), 0, 4, 0),
        ("के हो?", "what is it?", (), 0, 2, 0),
        ("को हो?", "who is it?", (), 0, 2, 0),
        ("यो को हो?", "who is this?", (), 0, 3, 0),
        ("राम्रो छ", "it is good", (), 0, 2, 0),
        ("म खाना खान्छु", "I eat food", (), 0, 3, 0),
        ("म घर जान्छु", "I go home", (), 0, 3, 0),
        ("मेरो खाताको ब्यालेन्स कति छ?", "how much is my account balance?", (), 0, 5, 0),
        ("राम को घर राम्रो छ", "Ram's home is good", (), 0, 5, 0),
        ("मेरो घर", "my home", (), 0, 2, 0),
        ("मेरो नाम , राम हो .", "my name, it is Ram.", (), 0, 4, 0),
    ],
)
def test_sentence_mappings(
    text: str,
    expected: str,
    unmapped: tuple[str, ...],
    unmapped_count: int,
    translated: int,
    english: int,
) -> None:
    result = to_english(text)
    assert result.text == expected
    assert result.unmapped == unmapped
    assert result.unmapped_count == unmapped_count
    assert result.translated_words == translated
    assert result.english_words == english


def test_genitive_reorder_strict_adjacent_noun_pairs_only() -> None:
    fixed = to_english("मेरो account को पैसा कहाँ गयो")
    assert fixed.text == "my account's money went where"
    assert "account's went money's" not in fixed.text
    # A genitive followed by a verb is not a safe noun pair; never merge.
    unsafe = to_english("पैसा को गयो")
    assert unsafe.text == "money of went"
    assert "money's" not in unsafe.text
    assert to_english("account को balance").text == "account's balance"
    assert to_english("पानी को bottle").text == "bottle of water"
    assert to_english("पानी को bottle छ").text == "it is bottle of water"
    assert to_english("पानी को दाम").text == "water of दाम"
    assert to_english("पानी को दाम").unmapped == ("दाम",)


def test_water_ko_container_reorder_and_possessive_rule() -> None:
    assert to_english("पानी").text == "water"
    assert to_english("पानी").unmapped == ()
    assert to_english("पानी को bottle").text == "bottle of water"
    assert to_english("pani को bottle").text == "bottle of water"
    assert to_english("pani को bottle").unmapped == ()
    assert to_english("दूध को गिलास").text == "glass of milk"
    assert to_english("चिया को कप").text == "cup of tea"
    assert to_english("तेल को बोतल").text == "bottle of oil"
    assert to_english("account को balance").text == "account's balance"
    assert to_english("मेरो account को balance").text == "my account's balance"
    # Unknown/non-noun target is not a safe adjacent noun pair: keep literal of.
    possessive = to_english("पानी को दाम")
    assert possessive.text == "water of दाम"
    assert possessive.unmapped == ("दाम",)
    # Bare pani without water context stays safe/unmapped in the helper.
    bare = to_english("pani")
    assert bare.text == "pani"
    assert bare.unmapped == ("pani",)
    assert bare.unmapped_count == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("काठमाडौंमा", "in Kathmandu"),
        ("देशमा", "in country"),
        ("रामलाई", "to Ram"),
        ("घरबाट", "from home"),
        ("साथीसँग", "with friend"),
        ("रामको", "Ram's"),
        ("रामका", "Ram's"),
        ("रामकी", "Ram's"),
        ("address को", "address of"),
        ("address को balance", "address' balance"),
        ("को", "of"),
        ("मेरो को", "my of"),
        ("मेरोमा", "मेरोमा"),
    ],
)
def test_suffix_rules_and_genitive_edges(text: str, expected: str) -> None:
    result = to_english(text)
    assert result.text == expected
    if text == "मेरोमा":
        assert result.unmapped == ("मेरोमा",)
        assert result.unmapped_count == 1
    elif text == "को":
        assert result.translated_words == 1
    else:
        assert result.unmapped_count == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ठीक छ", "it is okay"),
        ("यो ठीक छ", "this is okay"),
        ("मेरो नाम ठीक छ", "my name is okay"),
        ("10:30", "10:30"),
        ("10:30 बजे", "10:30"),
        ("१० बजे ३० मिनेट", "10:30"),
        ("१० बजे", "10:00"),
        ("३० मिनेट", "30 minutes"),
        ("10 बजे meeting छ", "meeting is 10:00"),
        ("मेरो phone ५००० हो", "my phone is 5000"),
        ("₹250 छ", "it is rupees 250"),
        ("म जान्छु", "I go"),
        ("घर जान्छु", "go home"),
    ],
)
def test_phrases_time_currency_and_reorder_edges(text: str, expected: str) -> None:
    assert to_english(text).text == expected


def test_pre_tts_speech_output_maps_deterministically() -> None:
    normalized = pre_tts_normalize("aaja 10:30 baje meeting cha, mero balance ₹250 cha 😊").text
    result = to_english(normalized)
    assert result.text == "meeting is today 10:30, my balance is rupees 250"
    assert result.unmapped == ()
    assert result.unmapped_count == 0


def test_core_mixed_output_with_currency_time_and_emoji() -> None:
    normalized = normalize("aaja 10:30 baje meeting cha, mero balance ₹250 cha 😊").text
    result = to_english(normalized)
    assert result.text == "meeting is today 10:30, my balance is rupees 250 😊"
    assert result.unmapped == ()


def test_unmapped_words_preserved_and_unique_in_first_seen_order() -> None:
    result = to_english("xyzzyqq अपरिचित xyzzyqq")
    assert result.unmapped == ("xyzzyqq", "अपरिचित")
    assert result.unmapped_count == 3
    assert result.translated_words == 0
    assert result.english_words == 0
    assert "xyzzyqq" in result.text
    assert "अपरिचित" in result.text


def test_danda_and_punctuation_cleanup() -> None:
    assert to_english("मेरो नाम राम हो ।").text == "my name is Ram."
    assert to_english("मेरो नाम राम हो  ,  ठीक छ").text == "my name is Ram, it is okay"


def test_empty_and_whitespace_inputs() -> None:
    for text in ("", "   \n\t "):
        result = to_english(text)
        assert result == EnglishTranslation(
            text="", unmapped=(), unmapped_count=0, translated_words=0, english_words=0
        )


def test_other_tokens_preserved_as_boundaries() -> None:
    result = to_english("मेरो नाम राम हो 😊 https://example.com")
    assert "😊" in result.text
    assert "https://example.com" in result.text
    assert result.unmapped == ()


def test_latin_only_text_is_kept_untouched() -> None:
    text = "Please check the meeting notes on Facebook."
    result = to_english(text)
    assert result.text == text
    assert result.unmapped == ()
    assert result.unmapped_count == 0
    assert result.english_words == 7


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("notes", True),
        ("meetings", True),
        ("boxes", True),
        ("stories", True),
        ("playing", True),
        ("making", True),
        ("played", True),
        ("liked", True),
        ("tried", True),
        ("quickly", True),
        ("faster", True),
        ("longest", True),
        ("address", True),
        ("pani", False),
        ("ma", False),
        ("xy", False),
        ("123", False),
    ],
)
def test_probable_english_inflection_helper(token: str, expected: bool) -> None:
    from nepglish_norm.to_english import _is_probable_english

    assert _is_probable_english(token) is expected
