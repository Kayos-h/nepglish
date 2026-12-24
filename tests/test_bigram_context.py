"""Tests for nepglish_norm.bigram_context and the corpus-context option."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nepglish_norm.bigram_context import (
    MIN_BIGRAM_COUNT,
    BigramModel,
    CandidateStats,
    CodeModel,
    choose_bigram_candidate,
    load_bigram_model,
)
from nepglish_norm.normalize import normalize
from nepglish_norm.variant_dictionary import VariantDictionary
from tests.helpers import find_replacement

ROOT = Path(__file__).resolve().parent.parent
CORP_PVD_PATH = ROOT / "data" / "pvd_corpus_v3.json"


def make_tiny_model() -> BigramModel:
    candidates = {
        "म": CandidateStats(
            total=1000,
            left_total=100,
            right_total=100,
            left={"घर": 10},
            right={"भोलि": 10},
            attached_prev={},
        ),
        "मा": CandidateStats(
            total=1000,
            left_total=100,
            right_total=100,
            left={"घर": 40},
            right={"कति": 40},
            attached_prev={"घर": 100},
        ),
        "ममा": CandidateStats(
            total=10,
            left_total=0,
            right_total=0,
            left={},
            right={},
            attached_prev={},
        ),
    }
    return BigramModel(
        version="1.0",
        source="test",
        license="test",
        codes={"M": CodeModel(candidates=candidates, surface={"ma": {"म": 100}})},
    )


def test_load_real_model_provenance_and_shape() -> None:
    model = load_bigram_model()
    assert {"M", "HN", "GRN", "GRKO", "PNI", "MLE"} <= set(model.codes)
    assert "Boredoom17/Nepali-Corpus" in model.source
    assert "OpenSLR SLR54" in model.source
    assert "Brihat" in model.source
    assert "CC BY-SA 4.0" in model.license
    assert "synthetic" not in model.source.lower()
    assert model.codes["MLE"].surface["malai"]["मलाई"] > 0
    assert model.codes["GRKO"].surface["gareko"]["गरेको"] > 0
    assert model.codes["GRN"].surface["garena"]["गरेन"] > 0
    assert model.codes["M"].candidates["मा"].attached_prev.get("घर", 0) > 0


def test_loader_rejects_invalid_payloads(tmp_path: Path) -> None:
    bad_payloads: list[Any] = [
        [],
        {},
        {"codes": []},
        {"codes": {"M": []}},
        {"codes": {"M": {"candidates": [], "surface": {}}}},
        {"codes": {"M": {"candidates": {"म": "bad"}, "surface": {}}}},
        {"codes": {"M": {"candidates": {"म": {"total": -1}}, "surface": {}}}},
        {
            "codes": {
                "M": {
                    "candidates": {
                        "म": {"total": 1, "left_total": 0, "right_total": 0, "left": {"x": -1}}
                    },
                    "surface": {},
                }
            }
        },
        {"codes": {"M": {"candidates": {}, "surface": {"ma": []}}}},
    ]
    for index, payload in enumerate(bad_payloads):
        path = tmp_path / f"bad{index}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            load_bigram_model(path)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_bigram_model(broken)
    with pytest.raises(FileNotFoundError):
        load_bigram_model(tmp_path / "missing.json")


def test_scoring_surface_choice_and_context_override() -> None:
    model = make_tiny_model()
    candidates = [("म", 0.5), ("मा", 0.5), ("ममा", 0.1)]
    assert (
        choose_bigram_candidate(
            model,
            code="M",
            token_text="ma",
            candidates=candidates,
            prev_dev=None,
            next_dev=None,
        )
        == "म"
    )
    assert (
        choose_bigram_candidate(
            model,
            code="M",
            token_text="ma",
            candidates=candidates,
            prev_dev="घर",
            next_dev="कति",
        )
        == "मा"
    )


def test_scoring_no_evidence_code_and_tie() -> None:
    model = make_tiny_model()
    assert (
        choose_bigram_candidate(
            model,
            code="ZZ",
            token_text="x",
            candidates=[("a", 1.0)],
            prev_dev=None,
            next_dev=None,
        )
        is None
    )
    assert (
        choose_bigram_candidate(
            model,
            code="M",
            token_text="ma",
            candidates=[],
            prev_dev=None,
            next_dev=None,
        )
        is None
    )
    tiny = BigramModel(
        version="1",
        source="s",
        license="l",
        codes={
            "M": CodeModel(
                candidates={
                    "x": CandidateStats(1000, 100, 100, {"घर": MIN_BIGRAM_COUNT - 1}, {}, {}),
                    "y": CandidateStats(1000, 100, 100, {}, {}, {}),
                },
                surface={},
            )
        },
    )
    # Counts below MIN_BIGRAM_COUNT provide no positive evidence.
    assert (
        choose_bigram_candidate(
            tiny,
            code="M",
            token_text="q",
            candidates=[("x", 0.5), ("y", 0.5)],
            prev_dev="घर",
            next_dev=None,
        )
        is None
    )


def test_scoring_margin_requirement() -> None:
    model = BigramModel(
        version="1",
        source="s",
        license="l",
        codes={
            "X": CodeModel(
                candidates={
                    "a": CandidateStats(1000, 10, 10, {}, {}, {}),
                    "b": CandidateStats(1000, 10, 10, {}, {}, {}),
                },
                surface={"tok": {"a": 5, "b": 5}},
            )
        },
    )
    assert (
        choose_bigram_candidate(
            model,
            code="X",
            token_text="tok",
            candidates=[("a", 0.5), ("b", 0.5)],
            prev_dev=None,
            next_dev=None,
        )
        is None
    )


def test_seed_pvd_corpus_context_resolves_d20_cases() -> None:
    cases = {
        "ghar ma kati paisa cha": "घर मा कति पैसा छ",
        "ma bholi bank aauchu": "म भोलि bank आउँछु",
        "pani ko bottle": "पानी को bottle",
        "malai bhannu hola": "मलाई भन्नु होला",
        "maile pathaye": "मैले पठाए",
        "garna parcha": "गर्न पर्छ",
        "yo haina": "यो होइन",
        "maile gareko ho": "मैले गरेको हो",
        "garena": "गरेन",
        "garena parcha": "गर्न पर्छ",
        "huna parcha": "हुन पर्छ",
        "paani ko bottle": "पानी को bottle",
    }
    for text, expected in cases.items():
        result = normalize(text, corpus_context=True)
        assert result.text == expected, text
        assert result.unresolved == []
        # Default path remains unchanged/off.
        assert normalize(text) == normalize(text, corpus_context=False)
    pani = normalize("pani ko bottle", corpus_context=True)
    replacement = find_replacement(pani, "pani")
    assert replacement.chosen == "पानी"
    assert replacement.rule == "corpus_context"
    assert replacement.confidence < 0.70


def test_corpus_pvd_plus_corpus_context_on_d20_cases() -> None:
    pvd = VariantDictionary.load(CORP_PVD_PATH)
    assert normalize("pani ko bottle", pvd=pvd, corpus_context=True).text == "पानी को bottle"
    assert normalize("yo haina", pvd=pvd, corpus_context=True).text == "यो होइन"
    assert normalize("maile gareko ho", pvd=pvd, corpus_context=True).text == "मैले गरेको हो"
    assert normalize("garena", pvd=pvd, corpus_context=True).text == "गरेन"
    result = normalize("pani ko bottle", pvd=pvd, corpus_context=True)
    assert find_replacement(result, "pani").rule == "corpus_context"


def test_corpus_context_default_off_preserves_v2_behavior() -> None:
    assert normalize("pani ko bottle").text == "pani को bottle"
    assert normalize("pani ko bottle", corpus_context=False).text == "pani को bottle"
    assert normalize("ma bholi bank aauchu").text == "ma भोलि bank आउँछु"


def test_load_bigram_model_is_cached_by_path() -> None:
    from nepglish_norm.bigram_context import _load_bigram_model_cached

    before = _load_bigram_model_cached.cache_info()
    first = load_bigram_model()
    second = load_bigram_model()
    after = _load_bigram_model_cached.cache_info()
    assert first is second
    assert after.hits >= before.hits + 1
    assert after.misses == before.misses
