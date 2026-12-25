"""Tests for the opt-in context tie-breaker (D22)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import nepglish_norm
from nepglish_norm.normalize import _load_context_cues, normalize
from tests.helpers import find_replacement

CUES_PATH = Path(nepglish_norm.__file__).resolve().parent / "data" / "context_cues.json"


def test_context_cues_file_is_labeled_synthetic() -> None:
    raw = json.loads(CUES_PATH.read_text(encoding="utf-8"))
    assert raw["version"] == "1.0"
    assert "SYNTHETIC" in raw["source"].upper()
    assert "not corpus-derived" in raw["source"].lower()
    assert raw["license"] == "MIT"
    cues = _load_context_cues()
    assert "M" in cues.bigram_cues
    assert "PNI" in cues.bigram_cues
    assert cues.surface_preferences["MLE"]["malai"] == "मलाई"


def test_default_v4_path_resolves_unambiguous_spellings_without_context() -> None:
    cases = {
        "pani ko bottle": "pani को bottle",
        "ma bholi bank aauchu": "ma भोलि bank आउँछु",
        "ghar ma kati paisa cha": "घर ma कति पैसा छ",
        "malai bhannu hola": "मलाई भन्नु होला",
        "maile pathaye": "मैले पठाए",
        "garna parcha": "गर्न पर्छ",
        "yo haina": "यो होइन",
    }
    for text, expected in cases.items():
        result = normalize(text)
        assert result.text == expected
        assert normalize(text, context_disambiguate=False).text == expected
        # Default does not use the context rule; surface/PVD handles spellings.
        assert not any(r.rule == "context" for r in result.replacements)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pani ko bottle", "पानी को bottle"),
        ("ma bholi bank aauchu", "म भोलि bank आउँछु"),
        ("ghar ma kati paisa cha", "घर मा कति पैसा छ"),
    ],
)
def test_context_disambiguation_resolves_below_threshold_tokens(
    text: str, expected: str
) -> None:
    result = normalize(text, context_disambiguate=True)
    assert result.text == expected
    assert result.unresolved == []
    assert any(r.rule == "context" for r in result.replacements)
    # Re-normalizing the output with the default path is stable (idempotence).
    assert normalize(result.text).text == result.text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("malai bhannu hola", "मलाई भन्नु होला"),
        ("maile pathaye", "मैले पठाए"),
        ("garna parcha", "गर्न पर्छ"),
        ("yo haina", "यो होइन"),
        ("maile gareko ho", "मैले गरेको हो"),
    ],
)
def test_v4_surface_layer_resolves_spellings_with_or_without_context(
    text: str, expected: str
) -> None:
    for flag in (False, True):
        result = normalize(text, context_disambiguate=flag)
        assert result.text == expected
        assert result.unresolved == []
        assert all(r.rule != "context" for r in result.replacements)


def test_context_replacement_records_weight_rule_and_candidates() -> None:
    result = normalize("pani ko bottle", context_disambiguate=True)
    pani = find_replacement(result, "pani")
    assert pani.chosen == "पानी"
    assert pani.rule == "context"
    assert [w for w, _ in pani.candidates] == ["पनि", "पानी"]
    assert pani.confidence == pytest.approx(dict(pani.candidates)["पानी"])
    assert pani.confidence < 0.70
    ko = find_replacement(result, "ko")
    assert ko.rule == "pvd"
    assert ko.chosen == "को"


def test_context_does_not_override_above_threshold_pvd_replacements() -> None:
    result = normalize("mero khata", context_disambiguate=True)
    assert result.text == "मेरो खाता"
    assert all(r.rule == "pvd" for r in result.replacements)


def test_context_leaves_ambiguous_token_without_cues_unresolved() -> None:
    result = normalize("pani", context_disambiguate=True)
    assert result.text == "pani"
    assert result.unresolved == ["pani"]
    assert result.replacements[0].rule == "below_threshold"


def test_context_surface_preferences_resolve_single_tokens() -> None:
    assert normalize("malai", context_disambiguate=True).text == "मलाई"
    assert normalize("maile", context_disambiguate=True).text == "मैले"
    assert normalize("haina", context_disambiguate=True).text == "होइन"
    assert normalize("garna", context_disambiguate=True).text == "गर्न"
