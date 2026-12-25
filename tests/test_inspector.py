"""Tests for nepglish_norm.inspector (UI playground introspection layer)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nepglish_norm import (
    inspector,
    normalize,
    normalize_for_speech,
    post_asr_normalize,
    pre_tts_normalize,
)
from nepglish_norm.inspector import (
    ENGINE_LABELS,
    PRESETS,
    build_options,
    inspect_text,
    resolve_engine,
)
from nepglish_norm.variant_dictionary import DEFAULT_SEED_PATH, VariantDictionary

ROOT = Path(__file__).resolve().parent.parent
CORPUS_V3 = ROOT / "data" / "pvd_corpus_v3.json"
MIXED = "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle"
LEGACY_SAMPLE = "bhai k bhane chai? thik thikai dai geet"


def test_build_options_and_presets() -> None:
    options = build_options()
    assert options["package_version"] == "0.4.0"
    assert [mode["id"] for mode in options["modes"]] == ["standard", "pre_tts", "post_asr"]
    engines = options["engines"]
    assert [engine["id"] for engine in engines] == [
        "v4_default",
        "v4_no_surface",
        "seed_legacy",
        "corpus_v3_legacy",
    ]
    assert [engine["surface_lexicon"] for engine in engines] == [True, False, False, False]
    assert options["defaults"] == {
        "mode": "standard",
        "pvd_choice": "v4_default",
        "confidence_threshold": 0.7,
        "context_disambiguate": False,
        "corpus_context": False,
        "typo_recovery": True,
    }
    assert options["typo_recovery"] == {
        "default": True,
        "engine": "deterministic_damerau_levenshtein_1",
        "min_length": 5,
        "english_source": "english_wordlist.txt",
        "romanized_source": "surface_lexicon_v4.json",
    }
    assert options["threshold"] == {"min": 0.5, "max": 0.9, "step": 0.01, "default": 0.7}
    presets = options["presets"]
    assert presets == PRESETS
    assert [preset["label"] for preset in presets] == [
        "Mixed chat",
        "English-heavy",
        "Preeti",
        "Broken Unicode / ZWJ",
        "Speech 10:30 / ₹250 / emoji",
    ]
    assert presets[0]["text"] == MIXED
    assert presets[4]["mode"] == "pre_tts"


def test_default_inspection_matches_normalize_and_describes_tokens() -> None:
    result = inspect_text(MIXED)
    assert result["core_output"] == result["output"]
    assert "pani को bottle" in normalize(MIXED).text  # core API safe default unchanged
    assert result["output"] == (
        "भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle"
    )
    assert result["input"] == MIXED
    assert result["mode"] == "standard"
    assert result["typo_recovery"] is True
    assert result["typo_corrections"] == []
    assert result["engine"]["typo_recovery"] is True
    assert result["engine"]["choice"] == "v4_default"
    assert result["engine"]["surface_lexicon"] is True
    assert result["engine"]["pvd_file"] == "pvd_v4.json"
    assert result["engine"]["confidence_threshold"] == 0.7
    assert result["preeti"]["detected"] is False
    assert result["preeti"]["input"] is None
    assert result["preeti"]["converted"] is None
    assert result["preprocessing"] == []
    assert result["speech_transformed"] is False
    assert result["notes"] == []
    assert result["unresolved"] == []
    assert result["english_output"] == {
        "text": "what did brother say? how much is my account's balance. bottle of water",
        "unmapped": [],
        "unmapped_count": 0,
        "translated_words": 10,
        "english_words": 3,
        "backend": "deterministic_lexicon_v1",
        "mode": "gloss",
        "status": "gloss_no_model",
        "model": None,
        "badge": "Deterministic gloss mode — local NLLB model not available",
        "reason": None,
    }
    assert result["stats"] == {"tokens": 15, "replaced": 10, "unresolved": 0}
    assert result["stats"]["tokens"] == len(result["tokens"])
    counts = result["counts"]
    assert counts == {
        "resolved_surface": 9,
        "resolved_pvd": 0,
        "context": 1,
        "english": 3,
        "unresolved_below": 0,
        "unresolved_miss": 0,
        "preeti": 0,
        "unicode_repair": 0,
        "preserved": 2,
    }
    by_input = {token["input"]: token for token in result["tokens"]}
    bhai = by_input["bhai"]
    assert bhai["output"] == "भाइ"
    assert bhai["rule"] == "surface_lexicon"
    assert bhai["category"] == "resolved"
    assert bhai["status"] == "Resolved (surface lexicon)"
    assert bhai["changed"] is True
    assert bhai["chosen"] == "भाइ"
    assert bhai["confidence"] == 1.0
    assert bhai["phonetic_code"] == "BHAI" or isinstance(bhai["phonetic_code"], str)
    assert bhai["candidates"] == [{"word": "भाइ", "weight": 1.0}]
    assert bhai["surface_hit"] is True
    assert bhai["candidate_source"] == "surface_lexicon"
    assert bhai["preeti"] is False
    assert bhai["unicode_repaired"] is False
    assert bhai["threshold"] == 0.7
    assert "Exact spelling 'bhai' matched the surface lexicon" in bhai["reason"]

    account = by_input["account"]
    assert account["output"] == "account"
    assert account["rule"] == "english_wordlist"
    assert account["category"] == "english"
    assert account["status"] == "Preserved English"
    assert account["candidates"] == []
    assert account["confidence"] == 0.0
    assert account["chosen"] is None
    assert account["surface_hit"] is False
    assert account["candidate_source"] is None
    assert "protected by the English guard" in account["reason"]

    pani = by_input["pani"]
    assert pani["output"] == "पानी"
    assert pani["rule"] == "context"
    assert pani["category"] == "context"
    assert pani["status"] == "Context-disambiguated (water cue)"
    assert pani["chosen"] == "पानी"
    assert pani["confidence"] == pytest.approx(0.45)
    assert len(pani["candidates"]) >= 2
    assert {cand["word"] for cand in pani["candidates"]} >= {"पनि", "पानी"}
    assert pani["candidate_source"] == "surface_lexicon"
    assert "water-context cue" in pani["reason"]
    assert "pani + ko + bottle container" in pani["reason"]

    question = by_input["?"]
    assert question["rule"] == "punct"
    assert question["category"] == "preserved"
    assert question["status"] == "Preserved (punctuation)"
    assert question["phonetic_code"] is None
    assert question["candidates"] == []
    assert question["changed"] is False


def test_v4_no_surface_and_legacy_engines_match_public_api() -> None:
    v4_no_surface = inspect_text(LEGACY_SAMPLE, pvd_choice="v4_no_surface")
    assert v4_no_surface["output"] == normalize(
        LEGACY_SAMPLE, use_surface_lexicon=False
    ).text
    assert v4_no_surface["engine"]["surface_lexicon"] is False
    rules = {token["rule"] for token in v4_no_surface["tokens"]}
    assert "surface_lexicon" not in rules
    assert "pvd" in rules
    pvd_token = next(token for token in v4_no_surface["tokens"] if token["rule"] == "pvd")
    assert pvd_token["surface_hit"] is False
    assert pvd_token["candidate_source"] == "pvd"
    assert "phonetic code" in pvd_token["reason"]

    seed = inspect_text(LEGACY_SAMPLE, pvd_choice="seed_legacy")
    seed_pvd = VariantDictionary.load(DEFAULT_SEED_PATH)
    assert seed["output"] == normalize(
        LEGACY_SAMPLE, pvd=seed_pvd, use_surface_lexicon=False
    ).text
    assert seed["engine"]["pvd_file"] == "seed_pvd.json"
    assert seed["counts"]["unresolved_miss"] >= 1

    corpus = inspect_text(LEGACY_SAMPLE, pvd_choice="corpus_v3_legacy")
    corpus_pvd = VariantDictionary.load(CORPUS_V3)
    assert corpus["output"] == normalize(
        LEGACY_SAMPLE, pvd=corpus_pvd, use_surface_lexicon=False
    ).text
    assert corpus["engine"]["pvd_file"] == "pvd_corpus_v3.json"


def test_resolve_engine_labels_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    for choice, label in ENGINE_LABELS.items():
        selection = resolve_engine(choice)
        assert selection.choice == choice
        assert selection.label == label
    with pytest.raises(ValueError, match="unsupported pvd_choice"):
        resolve_engine("nope")
    monkeypatch.setattr(inspector, "_CORPUS_V3_PATH", Path("definitely-missing-corpus-v3.json"))
    with pytest.raises(FileNotFoundError, match="corpus v3 legacy PVD not found"):
        resolve_engine("corpus_v3_legacy")


def test_context_toggles_mark_context_resolved_tokens() -> None:
    default = inspect_text("pani ko bottle")
    assert default["output"] == "पानी को bottle"
    assert default["counts"]["context"] == 1
    default_pani = default["tokens"][0]
    assert default_pani["rule"] == "context"
    assert default_pani["status"] == "Context-disambiguated (water cue)"
    assert default_pani["chosen"] == "पानी"
    assert "water-context cue" in default_pani["reason"]

    corpus = inspect_text("pani ko bottle", corpus_context=True)
    assert corpus["output"] == "पानी को bottle"
    assert corpus["counts"]["context"] == 1
    token = corpus["tokens"][0]
    assert token["rule"] == "corpus_context"
    assert token["category"] == "context"
    assert token["status"] == "Context-disambiguated (corpus)"
    assert token["chosen"] == "पानी"
    assert token["confidence"] == pytest.approx(0.45)
    assert "corpus_context" in token["reason"]

    curated = inspect_text("pani ko bottle", context_disambiguate=True)
    assert curated["output"] == "पानी को bottle"
    assert curated["tokens"][0]["rule"] == "context"
    assert curated["tokens"][0]["status"] == "Context-disambiguated (curated)"
    assert "curated context cues" in curated["tokens"][0]["reason"]

    both = inspect_text("pani ko bottle", context_disambiguate=True, corpus_context=True)
    assert both["output"] == "पानी को bottle"
    assert both["tokens"][0]["rule"] == "corpus_context"


def test_water_context_cues_resolve_pani_but_safe_default_stays_unresolved() -> None:
    for text in (
        "pani ko bottle",
        "pani ko glass",
        "pani khanu",
        "pani paryo",
        "tato pani",
        "pani ko बोतल",
    ):
        result = inspect_text(text)
        pani = next(token for token in result["tokens"] if token["input"].lower() == "pani")
        assert pani["output"] == "पानी"
        assert pani["chosen"] == "पानी"
        assert pani["rule"] == "context"
        assert pani["category"] == "context"
        assert pani["status"] == "Context-disambiguated (water cue)"
        assert "पानी" in result["output"]
        assert result["counts"]["context"] == 1
        assert "pani" not in result["unresolved"]

    for text in ("pani", "pani cha", "ma pani"):
        result = inspect_text(text)
        pani = next(token for token in result["tokens"] if token["input"].lower() == "pani")
        assert pani["output"] == "pani"
        assert pani["chosen"] is None
        assert pani["rule"] == "below_threshold"
        assert pani["category"] == "unresolved"
        assert pani["status"] == "Unresolved (below threshold)"
        assert "pani" in result["unresolved"]
        assert result["counts"]["context"] == 0


def test_required_mixed_sentence_output1_water_and_output2_bottle_of_water() -> None:
    text = "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle"
    result = inspect_text(text)
    assert "पानी को bottle" in result["output"]
    assert result["core_output"] == result["output"]
    assert "pani को bottle" in normalize(text).text  # core API safe default unchanged
    english_text = result["english_output"]["text"]
    assert english_text == (
        "what did brother say? how much is my account's balance. bottle of water"
    )
    assert "bottle of water" in english_text
    assert "pani of bottle" not in english_text
    assert "water of bottle" not in english_text
    assert result["english_output"]["unmapped"] == []
    assert result["english_output"]["unmapped_count"] == 0
    assert result["unresolved"] == []
    assert [r["output"] for r in result["tokens"] if r["input"].lower() == "pani"] == [
        "पानी"
    ]


def test_threshold_controls_resolution_and_numeric_suffix() -> None:
    low = inspect_text("pani", confidence_threshold=0.5)
    assert low["output"] == "पनि"
    pani = low["tokens"][0]
    assert pani["rule"] == "surface_lexicon"
    assert pani["confidence"] == pytest.approx(0.55)
    assert low["engine"]["confidence_threshold"] == 0.5

    high = inspect_text("pani", confidence_threshold=0.9)
    assert high["output"] == "pani"
    assert high["tokens"][0]["rule"] == "below_threshold"

    water_low = inspect_text("pani ko bottle", confidence_threshold=0.5)
    assert water_low["output"] == "पानी को bottle"
    assert water_low["tokens"][0]["rule"] == "context"
    assert water_low["tokens"][0]["chosen"] == "पानी"

    suffix = inspect_text("K 137K")
    assert suffix["output"] == "K 137K"
    upper_guard, digit, unit = suffix["tokens"]
    assert upper_guard["rule"] == "english_wordlist"
    assert digit["rule"] == "digit"
    assert digit["status"] == "Preserved (digit)"
    assert unit["input"] == "K"
    assert unit["rule"] == "numeric_suffix"
    assert unit["category"] == "english"
    assert unit["status"] == "Preserved (numeric unit suffix)"
    assert unit["candidates"] == []
    assert unit["candidate_source"] is None
    assert "single-letter unit suffix after the number '137'" in unit["reason"]
    assert unit["output"] == "K"


def test_non_latin_tokens_and_pvd_miss_reason() -> None:
    mixed = inspect_text("मेरो 123 test@example.com ? 😊")
    by_script = {token["script"]: token for token in mixed["tokens"]}
    other_tokens = [token for token in mixed["tokens"] if token["script"] == "other"]
    assert [token["input"] for token in other_tokens] == ["test@example.com", "😊"]
    assert by_script["devanagari"]["rule"] == "devanagari"
    assert by_script["devanagari"]["status"] == "Preserved (Devanagari)"
    assert by_script["digit"]["rule"] == "digit"
    assert other_tokens[0]["status"] == "Preserved (URL/email/symbol)"
    assert by_script["punct"]["rule"] == "punct"
    assert mixed["output"] == "मेरो 123 test@example.com ? 😊"
    assert mixed["counts"]["preserved"] == 5

    miss = inspect_text("xyzzyqq")
    token = miss["tokens"][0]
    assert token["rule"] == "pvd_miss"
    assert token["category"] == "unresolved"
    assert token["status"] == "Unresolved (PVD miss)"
    assert token["output"] == "xyzzyqq"
    assert token["candidates"] == []
    assert token["confidence"] == 0.0
    assert token["phonetic_code"]
    assert "no PVD candidates" in token["reason"]
    assert miss["output"] == "xyzzyqq"


def test_preeti_preset_reports_preeti_tokens() -> None:
    preset = next(item for item in PRESETS if item["id"] == "preeti")
    assert isinstance(preset["text"], str)
    result = inspect_text(preset["text"])
    assert result["output"] == "मेरो खाताको ब्यालेन्स कति छ?"
    assert result["preeti"] == {
        "detected": True,
        "input": "d]/f] vftfsf] Aofn]G; slt 5<",
        "converted": "मेरो खाताको ब्यालेन्स कति छ?",
    }
    assert result["unicode_repaired"] is False
    assert result["preprocessing"] == []
    assert result["counts"]["preeti"] == 5
    assert result["counts"]["preserved"] == 1
    first = result["tokens"][0]
    assert first["input"] == "मेरो"
    assert first["rule"] == "preeti"
    assert first["category"] == "preeti"
    assert first["status"] == "Resolved (Preeti conversion)"
    assert first["preeti"] is True
    assert first["changed"] is False
    assert first["candidates"] == []
    assert "Preeti" in first["reason"]


def test_broken_unicode_preset_reports_repair_events_and_tokens() -> None:
    preset = next(item for item in PRESETS if item["id"] == "broken_unicode")
    assert isinstance(preset["text"], str)
    result = inspect_text(preset["text"])
    assert result["output"] == "गर्यो काम"
    assert result["unicode_repaired"] is True
    rules = {event["rule"] for event in result["preprocessing"]}
    assert rules == {"mojibake_fix", "zwj_remove"}
    assert all(
        {"rule", "original", "repaired", "offset"} <= set(event)
        for event in result["preprocessing"]
    )
    assert result["preeti"]["detected"] is False
    assert result["counts"]["unicode_repair"] == 2
    assert [token["rule"] for token in result["tokens"]] == [
        "unicode_repair",
        "unicode_repair",
    ]
    assert all(token["unicode_repaired"] is True for token in result["tokens"])
    assert all(token["category"] == "unicode_repair" for token in result["tokens"])
    assert all("Unicode repair changed this token" in token["reason"] for token in result["tokens"])


def test_speech_modes_match_speech_api_and_keep_core_output() -> None:
    text = "aaja 10:30 baje meeting cha, mero balance ₹250 cha 😊"
    pre = inspect_text(text, mode="pre_tts")
    assert pre["output"] == pre_tts_normalize(text).text
    assert pre["output"] == "आज १० बजे ३० मिनेट meeting छ, मेरो balance रुपैयाँ २५० छ"
    assert pre["core_output"] == normalize(text).text
    assert pre["speech_transformed"] is True
    assert len(pre["notes"]) == 2
    assert any("Final speech output differs" in note for note in pre["notes"])
    assert pre["mode"] == "pre_tts"
    assert pre["english_output"]["text"] == (
        "meeting is today 10:30, my balance is rupees 250"
    )
    assert pre["english_output"]["unmapped"] == []

    post = inspect_text("mero naam , ram ho .", mode="post_asr")
    assert post["output"] == post_asr_normalize("mero naam , ram ho .").text
    assert post["output"] == "मेरो नाम, राम हो."
    assert post["core_output"] == normalize("mero naam , ram ho .").text
    assert post["speech_transformed"] is True

    unchanged = inspect_text("mero naam", mode="pre_tts")
    assert unchanged["output"] == pre_tts_normalize("mero naam").text
    assert unchanged["speech_transformed"] is False
    assert len(unchanged["notes"]) == 1

    no_surface = inspect_text("thik thikai", mode="pre_tts", pvd_choice="v4_no_surface")
    assert no_surface["output"] == pre_tts_normalize(
        "thik thikai", use_surface_lexicon=False
    ).text
    assert no_surface["engine"]["surface_lexicon"] is False
    assert post_asr_normalize(
        "thik thikai", use_surface_lexicon=False
    ).text == "thik thikai"
    assert normalize_for_speech(
        "thik thikai", mode="pre_tts", use_surface_lexicon=False
    ).text == "thik thikai"


def test_colloquial_surface_and_phrase_cues_regression() -> None:
    text = (
        "mero account ko paisa ka gayo , maile transaction gareko tiye "
        "usko khata mani ako xaina mero bata gai sakyo"
    )
    result = inspect_text(text)
    expected_output = (
        "मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ "
        "उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो"
    )
    assert result["output"] == expected_output
    assert "कहाँ गयो" in result["output"]
    assert "गरेको थिएँ" in result["output"]
    assert "खाता मा नि" in result["output"]
    assert "बाट गइसक्यो" in result["output"]
    assert "का गयो" not in result["output"]
    assert "tiye" not in result["output"]
    assert "गए सक्यो" not in result["output"]

    # Core defaults remain unchanged (UI-only colloquial cues).
    core = normalize(text).text
    assert "का गयो" in core
    assert "tiye" in core
    assert "मानि" in core
    assert "गए सक्यो" in core

    by_input = {token["input"]: token for token in result["tokens"]}
    ka = by_input["ka"]
    assert ka["output"] == "कहाँ"
    assert ka["chosen"] == "कहाँ"
    assert ka["rule"] == "colloquial_surface"
    assert ka["category"] == "resolved"
    assert ka["status"] == "Resolved (colloquial surface)"
    assert ka["candidate_source"] == "colloquial_surface"
    assert ka["confidence"] == 1.0
    assert "before verb 'gayo'" in ka["reason"]

    tiye = by_input["tiye"]
    assert tiye["output"] == "थिएँ"
    assert tiye["rule"] == "colloquial_surface"
    assert tiye["chosen"] == "थिएँ"
    assert "tiye" in tiye["reason"]

    mani = by_input["mani"]
    assert mani["output"] == "मा नि"
    assert mani["rule"] == "colloquial_surface"
    assert mani["chosen"] == "मा नि"
    assert "khata mani" in mani["reason"]

    phrase = by_input["gai sakyo"]
    assert phrase["output"] == "गइसक्यो"
    assert phrase["chosen"] == "गइसक्यो"
    assert phrase["rule"] == "colloquial_phrase"
    assert phrase["status"] == "Resolved (colloquial phrase)"
    assert phrase["confidence"] == 1.0
    assert "sakyo" not in by_input  # consumed into the phrase entry

    assert result["stats"]["tokens"] == len(result["tokens"]) == 19
    assert result["stats"]["unresolved"] == 0
    assert result["unresolved"] == []
    assert result["counts"]["resolved_surface"] == 16
    assert result["counts"]["english"] == 2
    assert result["counts"]["preserved"] == 1
    assert result["core_output"] == result["output"]

    english = result["english_output"]
    assert "account's went money's" not in english["text"]
    assert "my account's money" in english["text"]
    assert english["unmapped"] == []
    assert english["unmapped_count"] == 0
    assert english["mode"] == "gloss"
    assert english["status"] == "gloss_no_model"
    assert english["badge"] == (
        "Deterministic gloss mode — local NLLB model not available"
    )


def test_colloquial_cues_require_their_contexts_and_phrase_variants() -> None:
    ka_non_verb = inspect_text("ka ghar")
    assert ka_non_verb["tokens"][0]["output"] == "का"
    assert ka_non_verb["tokens"][0]["rule"] == "surface_lexicon"

    bare_mani = inspect_text("mani")
    assert bare_mani["tokens"][0]["output"] == "मानि"
    assert bare_mani["tokens"][0]["rule"] == "surface_lexicon"

    gai_alone = inspect_text("gai")
    assert gai_alone["tokens"][0]["output"] != "गइसक्यो"
    assert gai_alone["tokens"][0]["rule"] != "colloquial_phrase"

    for phrase_text in ("gai sakyo", "gayi sakyo"):
        phrase_result = inspect_text(phrase_text)
        assert phrase_result["output"] == "गइसक्यो"
        assert phrase_result["tokens"][0]["rule"] == "colloquial_phrase"
        assert phrase_result["tokens"][0]["input"] == phrase_text
        assert phrase_result["stats"]["tokens"] == 1

    for verb in ("gayo", "gaye", "cha", "x"):
        ka_verb = inspect_text(f"ka {verb}")
        assert ka_verb["tokens"][0]["output"] == "कहाँ"

    for prev in ("khata", "account", "ghar"):
        mani_ctx = inspect_text(f"{prev} mani")
        assert mani_ctx["tokens"][1]["output"] == "मा नि"


def test_speech_modes_keep_water_context_override_and_postprocessing_api() -> None:
    from nepglish_norm.speech_norm import apply_speech_postprocessing

    for mode in ("standard", "pre_tts", "post_asr"):
        result = inspect_text("pani ko bottle", mode=mode)
        assert result["output"] == "पानी को bottle"
        assert result["core_output"] == "पानी को bottle"
        assert result["english_output"]["text"] == "bottle of water"
        assert result["speech_transformed"] is False
        assert result["unresolved"] == []
        assert result["tokens"][0]["rule"] == "context"
    with pytest.raises(ValueError, match="unsupported speech mode"):
        apply_speech_postprocessing("mero", mode="bogus")  # type: ignore[arg-type]


def test_whitespace_empty_and_validation_errors() -> None:
    empty = inspect_text("")
    assert empty["output"] == ""
    assert empty["tokens"] == []
    assert empty["unresolved"] == []
    assert all(value == 0 for value in empty["counts"].values())
    assert empty["counts"]["preserved"] == 0

    spaces = inspect_text("   \n\t ")
    assert spaces["output"] == "   \n\t "
    assert spaces["tokens"] == []

    with pytest.raises(ValueError, match="unsupported mode"):
        inspect_text("mero", mode="bogus")
    with pytest.raises(ValueError, match="confidence_threshold"):
        inspect_text("mero", confidence_threshold=0.0)
    with pytest.raises(ValueError, match="confidence_threshold"):
        inspect_text("mero", confidence_threshold=1.5)
    with pytest.raises(ValueError, match="unsupported pvd_choice"):
        inspect_text("mero", pvd_choice="bogus")


def test_long_input_uses_chunked_inspection() -> None:
    long_text = ("mero naam " * 5100).strip()
    assert len(long_text) > 50_000
    result = inspect_text(long_text)
    assert result["output"] == normalize(long_text).text
    assert len(result["tokens"]) == 10_200
    assert result["stats"]["tokens"] == 10_200
    assert result["counts"]["resolved_surface"] == 10_200
    assert result["tokens"][0]["input"] == "mero"
    assert result["tokens"][-1]["output"] == "नाम"


def test_typo_recovery_corrects_mixed_english_typos_and_reports_notes() -> None:
    text = "mero transcation balnce accout check gara"
    result = inspect_text(text)
    assert result["typo_recovery"] is True
    assert "transaction" in result["output"]
    assert "balance" in result["output"]
    assert "account" in result["output"]
    assert "transcation" not in result["output"].split()
    assert "balnce" not in result["output"].split()
    assert "accout" not in result["output"].split()
    corrections = result["typo_corrections"]
    assert [item["corrected"] for item in corrections] == [
        "transaction",
        "balance",
        "account",
    ]
    assert corrections[0]["input"] == "transcation"
    assert corrections[0]["kind"] == "english"
    assert corrections[0]["edit_kind"] == "transposition"
    assert corrections[0]["display"] == "transcation → transaction"
    by_input = {token["input"]: token for token in result["tokens"]}
    transcation = by_input["transcation"]
    assert transcation["output"] == "transaction"
    assert transcation["rule"] == "english_wordlist"
    assert transcation["category"] == "english"
    assert transcation["status"] == "Preserved English (typo-corrected)"
    assert transcation["changed"] is True
    assert transcation["typo_corrected"] == {
        "input": "transcation",
        "corrected": "transaction",
        "kind": "english",
        "edit_kind": "transposition",
        "source": "english_wordlist.txt",
    }
    assert "Typo-corrected 'transcation' → 'transaction'" in transcation["reason"]
    assert transcation["candidate_source"] is None
    assert result["unresolved"] == []
    assert "transaction balance account" in result["english_output"]["text"]
    # Duplicate typo occurrences collapse into one UI note while both tokens fix.
    dup = inspect_text("transcation transcation")
    assert dup["output"].count("transaction") == 2
    assert len(dup["typo_corrections"]) == 1


def test_typo_recovery_romanized_nepali_unique_match_and_toggle_off() -> None:
    text = "maile garekoo kam garekoo"
    enabled = inspect_text(text, typo_recovery=True)
    assert enabled["output"] == "मैले गरेको काम गरेको"
    assert len(enabled["typo_corrections"]) == 1
    correction = enabled["typo_corrections"][0]
    assert correction["input"] == "garekoo"
    assert correction["corrected"] == "gareko"
    assert correction["kind"] == "romanized_nepali"
    assert correction["edit_kind"] == "deletion"
    assert correction["source"] == "surface_lexicon_v4.json"
    token = next(token for token in enabled["tokens"] if token["input"] == "garekoo")
    assert token["output"] == "गरेको"
    assert token["rule"] == "surface_lexicon"
    assert token["status"] == "Resolved (surface lexicon, typo-corrected)"
    assert token["typo_corrected"] is not None
    assert "unique edit-distance-1 deletion match" in token["reason"]

    disabled = inspect_text(text, typo_recovery=False)
    assert disabled["typo_recovery"] is False
    assert disabled["typo_corrections"] == []
    assert "garekoo" in disabled["output"]
    assert disabled["engine"]["typo_recovery"] is False
    assert all(token["typo_corrected"] is None for token in disabled["tokens"])


def test_typo_recovery_never_touches_short_words_exact_surface_or_ties() -> None:
    short_words = "ma xa ka ko ni ta"
    short = inspect_text(short_words)
    assert short["typo_corrections"] == []
    assert all(
        token["typo_corrected"] is None and token["rule"] != "english_wordlist"
        for token in short["tokens"]
    )
    assert all(
        token["output"] == token["input"] or not token["output"].isascii()
        for token in short["tokens"]
    )
    # Exact surface-lexicon matches win even when an ED-1 neighbor exists.
    for exact in ("garek", "xain", "gareko", "khata"):
        result = inspect_text(exact)
        assert result["typo_corrections"] == []
        assert result["tokens"][0]["typo_corrected"] is None
    # Ambiguous English ties are left untouched.
    tie = inspect_text("mero acount check gara")
    assert tie["typo_corrections"] == []
    assert "acount" in tie["output"]
    # English guard exact words are never changed.
    guarded = inspect_text("account balance transaction")
    assert guarded["typo_corrections"] == []
    assert guarded["output"] == "account balance transaction"


def test_typo_recovery_token_details_and_preeti_unaffected() -> None:
    result = inspect_text("Transcation ACCOUT")
    assert result["output"] == "Transaction ACCOUNT"
    assert [item["corrected"] for item in result["typo_corrections"]] == ["Transaction", "ACCOUNT"]
    preeti = inspect_text("d]/f] vftfsf] Aofn]G; slt 5<")
    assert preeti["preeti"]["detected"] is True
    assert preeti["typo_corrections"] == []
