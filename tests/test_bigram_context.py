"""Tests for nepglish_norm.bigram_context and the corpus-context option."""

from __future__ import annotations

import json
import os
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
SEED_PVD_PATH = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"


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
    with pytest.raises(FileNotFoundError, match="bigram model not found"):
        load_bigram_model(tmp_path / "missing.json")


def test_scoring_contextual_choice_and_surface_only_rules() -> None:
    model = make_tiny_model()
    candidates = [("म", 0.5), ("मा", 0.5), ("ममा", 0.1)]
    # Contextual evidence picks मा (left घर 40 + attached 100, right कति 40).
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
    # No context: surface maps "ma" only to the PVD top म; surface-only must not
    # choose the top candidate (prevents the shuddha-biased "ma" -> म guess).
    assert (
        choose_bigram_candidate(
            model,
            code="M",
            token_text="ma",
            candidates=candidates,
            prev_dev=None,
            next_dev=None,
        )
        is None
    )


def test_scoring_context_beats_majority_surface_spelling() -> None:
    # Regression for "HK ma chu": both candidates have right-bigram evidence and
    # the majority surface spelling is "a" (like ma -> म), but "b" has a stronger
    # right-bigram count. A small surface tie-break must not drown that out.
    model = BigramModel(
        version="1",
        source="s",
        license="l",
        codes={
            "M": CodeModel(
                candidates={
                    "a": CandidateStats(1000, 100, 100, {}, {"छु": 40}, {}),
                    "b": CandidateStats(1000, 100, 100, {}, {"छु": 68}, {}),
                },
                surface={"ma": {"a": 37125}},
            )
        },
    )
    assert (
        choose_bigram_candidate(
            model,
            code="M",
            token_text="ma",
            candidates=[("a", 0.6), ("b", 0.4)],
            prev_dev=None,
            next_dev="छु",
        )
        == "b"
    )


def test_scoring_surface_only_fallback_requires_non_top_candidate() -> None:
    model = BigramModel(
        version="1",
        source="s",
        license="l",
        codes={
            "X": CodeModel(
                candidates={
                    "top": CandidateStats(1000, 10, 10, {}, {}, {}),
                    "alt": CandidateStats(1000, 10, 10, {}, {}, {}),
                },
                surface={"tok": {"alt": 100}},
            )
        },
    )
    assert (
        choose_bigram_candidate(
            model,
            code="X",
            token_text="tok",
            candidates=[("top", 0.5), ("alt", 0.5)],
            prev_dev=None,
            next_dev=None,
        )
        == "alt"
    )
    weak_surface = BigramModel(
        version="1",
        source="s",
        license="l",
        codes={
            "X": CodeModel(
                candidates={
                    "top": CandidateStats(1000, 10, 10, {}, {}, {}),
                    "alt": CandidateStats(1000, 10, 10, {}, {}, {}),
                },
                surface={"tok": {"alt": 1}},
            )
        },
    )
    # One surface hit is not enough to beat the top candidate by MIN_MARGIN.
    assert (
        choose_bigram_candidate(
            weak_surface,
            code="X",
            token_text="tok",
            candidates=[("top", 0.5), ("alt", 0.5)],
            prev_dev=None,
            next_dev=None,
        )
        is None
    )


def test_scoring_no_evidence_code_and_below_threshold_counts() -> None:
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
    # Counts below MIN_BIGRAM_COUNT provide no positive contextual evidence.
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
        "pani ko bottle": "पानी को bottle",
        "maile pathaye": "मैले पठाए",
        "garna parcha": "गर्न पर्छ",
        "yo haina": "यो होइन",
        "maile gareko ho": "मैले गरेको हो",
        "garena": "गरेन",
        "garena parcha": "गर्न पर्छ",
        "huna parcha": "हुन पर्छ",
        "paani ko bottle": "पानी को bottle",
        "HK ma chu": "HK मा छु",
    }
    seed_pvd = VariantDictionary.load(SEED_PVD_PATH)
    for text, expected in cases.items():
        result = normalize(
            text, pvd=seed_pvd, corpus_context=True, use_surface_lexicon=False
        )
        assert result.text == expected, text
        # Legacy seed path with context off remains unchanged.
        assert normalize(text, pvd=seed_pvd, use_surface_lexicon=False) == normalize(
            text, pvd=seed_pvd, corpus_context=False, use_surface_lexicon=False
        )
    # Only inputs with no other Latin tokens end up fully resolved.
    assert (
        normalize(
            "pani ko bottle", pvd=seed_pvd, corpus_context=True, use_surface_lexicon=False
        ).unresolved
        == []
    )
    assert (
        normalize(
            "garena", pvd=seed_pvd, corpus_context=True, use_surface_lexicon=False
        ).unresolved
        == []
    )
    pani = normalize(
        "pani ko bottle", pvd=seed_pvd, corpus_context=True, use_surface_lexicon=False
    )
    replacement = find_replacement(pani, "pani")
    assert replacement.chosen == "पानी"
    assert replacement.rule == "corpus_context"
    assert replacement.confidence < 0.70


def test_corpus_context_conservative_no_context_and_surface_guard() -> None:
    # Judge regression cases: no contextual evidence must not let a majority
    # surface spelling (ma -> म) guess a below-threshold top candidate.
    seed_pvd = VariantDictionary.load(SEED_PVD_PATH)
    legacy = {"pvd": seed_pvd, "corpus_context": True, "use_surface_lexicon": False}
    assert normalize("ma", **legacy).text == "ma"
    assert normalize("ma", **legacy).unresolved == ["ma"]
    assert normalize("playlist ma save", **legacy).text == "playlist ma save"
    assert normalize("ma bholi bank aauchu", **legacy).text == "ma भोलि bank आउँछु"
    assert normalize("malai bhannu hola", **legacy).text == "malai भन्नु होला"
    # Contextual choice corrects "HK ma chu" to मा (right-bigram evidence).
    result = normalize("HK ma chu", **legacy)
    assert result.text == "HK मा छु"
    ma = find_replacement(result, "ma")
    assert ma.chosen == "मा"
    assert ma.rule == "corpus_context"
    assert ma.confidence < 0.70  # context evidence overrides unigram threshold by design


def test_spelling_specific_non_top_candidate_beats_noisy_bigram() -> None:
    # "Hoina sabai thikai cha" (no, everything is fine): the real-corpus
    # neighbor bigram for "sabai" slightly favors हुन, but the exact surface
    # spelling "hoina" maps to the non-top candidate होइन. The non-top spelling
    # bonus must pick होइन under both PVDs.
    corpus_pvd = VariantDictionary.load(CORP_PVD_PATH)
    seed_pvd = VariantDictionary.load(SEED_PVD_PATH)
    for pvd in (seed_pvd, corpus_pvd):
        result = normalize(
            "Hoina sabai thikai cha",
            pvd=pvd,
            corpus_context=True,
            use_surface_lexicon=False,
        )
        assert result.text == "होइन सबै thikai छ"
        assert find_replacement(result, "Hoina").chosen == "होइन"
    # v4 default surface layer fixes both spellings without context.
    assert normalize("Hoina sabai thikai cha").text == "होइन सबै ठीकै छ"


def test_corpus_pvd_plus_corpus_context_on_d20_cases() -> None:
    pvd = VariantDictionary.load(CORP_PVD_PATH)
    assert normalize("pani ko bottle", pvd=pvd, corpus_context=True).text == "पानी को bottle"
    assert normalize("yo haina", pvd=pvd, corpus_context=True).text == "यो होइन"
    assert normalize("maile gareko ho", pvd=pvd, corpus_context=True).text == "मैले गरेको हो"
    assert normalize("garena parcha", pvd=pvd, corpus_context=True).text == "गर्न पर्छ"
    # Corpus PVD top for ma/pani alone stays unresolved via surface guard, not guessed.
    assert normalize("ma", pvd=pvd, corpus_context=True).text == "ma"
    assert normalize("playlist ma save", pvd=pvd, corpus_context=True).text == (
        "playlist ma save"
    )
    result = normalize("pani ko bottle", pvd=pvd, corpus_context=True)
    assert find_replacement(result, "pani").rule == "corpus_context"


def test_corpus_context_default_off_preserves_v2_behavior() -> None:
    assert normalize("pani ko bottle").text == "pani को bottle"
    assert normalize("pani ko bottle", corpus_context=False).text == "pani को bottle"
    assert normalize("ma bholi bank aauchu").text == "ma भोलि bank आउँछु"


def test_load_bigram_model_is_cached_read_only_and_invalidates(tmp_path: Path) -> None:
    from nepglish_norm.bigram_context import _load_bigram_model_cached

    load_bigram_model()  # warm
    before = _load_bigram_model_cached.cache_info()
    first = load_bigram_model()
    second = load_bigram_model()
    after = _load_bigram_model_cached.cache_info()
    assert first is second
    assert after.hits >= before.hits + 2
    # Deeply read-only: mutating shared cached mappings raises TypeError.
    with pytest.raises(TypeError):
        first.codes["M"].candidates["x"] = first.codes["M"].candidates["म"]  # type: ignore[index]
    with pytest.raises(TypeError):
        first.codes["M"].surface["ma"]["म"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        first.codes["M"].candidates["म"].left["x"] = 1  # type: ignore[index]

    # Replacing the file (new size/mtime fingerprint) invalidates the cache.
    path = tmp_path / "tiny.json"
    payload_one = {
        "version": "1",
        "source": "s",
        "license": "l",
        "codes": {
            "M": {
                "candidates": {"x": {"total": 1000, "left_total": 0, "right_total": 0}},
                "surface": {},
            }
        },
    }
    payload_two = {
        "version": "1",
        "source": "s",
        "license": "l",
        "codes": {
            "M": {
                "candidates": {"y": {"total": 1000, "left_total": 0, "right_total": 0}},
                "surface": {},
            }
        },
    }
    path.write_text(json.dumps(payload_one), encoding="utf-8")
    model_one = load_bigram_model(path)
    path.write_text(json.dumps(payload_two), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    model_two = load_bigram_model(path)
    assert model_one is not model_two
    assert "x" in model_one.codes["M"].candidates
    assert "y" in model_two.codes["M"].candidates
