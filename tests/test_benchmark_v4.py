"""Tests for scripts/benchmark_v4.py and benchmarks/v4_report.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import benchmark_v4 as bench4

ROOT = Path(__file__).resolve().parent.parent
V4_REPORT = ROOT / "benchmarks" / "v4_report.json"
SPEECH_V4 = ROOT / "benchmarks" / "speech_v4.json"
GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
MIXED = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
HELDOUT = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
SEED_PVD = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"
CORPUS_V3 = ROOT / "data" / "pvd_corpus_v3.json"
PVD_V4 = ROOT / "nepglish_norm" / "data" / "pvd_v4.json"


@pytest.fixture(scope="module")
def report() -> dict[str, object]:
    assert V4_REPORT.exists()
    payload = json.loads(V4_REPORT.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_v4_report_structure_and_versions(report: dict[str, object]) -> None:
    assert report["report_version"] == "4.0"
    assert report["package_version"] == "0.4.0"
    assert report["generated_by"] == "scripts/benchmark_v4.py"
    variants = report["variants"]  # type: ignore[index]
    assert set(variants) == {
        "seed_legacy_default",
        "seed_legacy_curated",
        "seed_legacy_corpus_context",
        "corpus_v3_legacy_default",
        "corpus_v3_legacy_corpus_context",
        "v4_default",
        "v4_curated_context",
        "v4_corpus_context",
        "v4_both_context",
    }
    assert len(report["threshold_sweep_v4_default"]) == 9  # type: ignore[arg-type]
    assert set(report["latency"]) == {  # type: ignore[arg-type]
        "seed_legacy_default",
        "v4_default",
        "v4_corpus_context",
        "v4_both_context",
    }
    assert report["v3_report_sha256"] is not None
    assert report["inputs"]["heldout_real"]["rows"] == 104  # type: ignore[index]
    assert report["inputs"]["heldout_real"]["labeled_real_subset_rows"] == 53  # type: ignore[index]
    assert report["inputs"]["heldout_real"]["noop_subset_rows"] == 51  # type: ignore[index]
    assert report["inputs"]["reference_english_wordlist"]["words"] == 2524  # type: ignore[index]


def test_v4_default_metrics_and_improvement_over_legacy(report: dict[str, object]) -> None:
    variants = report["variants"]  # type: ignore[index]
    v4 = variants["v4_default"]
    legacy = variants["seed_legacy_default"]
    assert v4["gold"]["token_accuracy"] == 0.988166
    assert v4["gold"]["sentence_exact_match_rate"] == 0.942857
    assert v4["gold"]["cer"] == 0.006028
    assert v4["gold"]["false_normalization_rate"] == 0.0
    assert legacy["gold"]["token_accuracy"] == 0.970414
    real = v4["labeled_real_subset"]
    assert real["token_accuracy"] == 0.88271
    assert real["sentence_exact_match_rate"] == 0.320755
    assert real["cer"] == 0.097636
    assert real["wer"] == 0.118301
    assert real["false_normalization_rate"] == 0.0
    coverage = real["coverage"]
    assert coverage["total_latin"] == 575
    assert coverage["english_guarded"] == 195
    assert coverage["pvd_resolved"] == 300
    assert coverage["unresolved_total"] == 80
    assert coverage["unresolved_below_threshold"] == 50
    assert coverage["unresolved_pvd_miss"] == 30
    assert coverage["raw_coverage"] == 0.521739
    assert coverage["honest_coverage"] == 0.789474
    assert legacy["labeled_real_subset"]["token_accuracy"] == 0.782609
    assert real["token_accuracy"] > legacy["labeled_real_subset"]["token_accuracy"]
    assert real.get("top_error_tokens")
    top = real["top_error_tokens"][0]
    assert top == {"expected_token": "पनि", "actual_token": "pani", "count": 7}
    # No-op subset remains exact and separate.
    for payload in variants.values():
        assert payload["noop_subset"]["token_accuracy"] == 1.0
        assert payload["noop_subset"]["false_normalization_rate"] == 0.0
    # All variants keep FNR at zero on the real subset.
    for payload in variants.values():
        assert payload["labeled_real_subset"]["false_normalization_rate"] == 0.0


def test_v4_context_variants_and_threshold_sweep(report: dict[str, object]) -> None:
    variants = report["variants"]  # type: ignore[index]
    assert variants["v4_curated_context"]["gold"]["token_accuracy"] == 1.0
    assert variants["v4_corpus_context"]["gold"]["token_accuracy"] == 0.997041
    assert variants["v4_corpus_context"]["labeled_real_subset"]["token_accuracy"] == 0.89181
    assert variants["v4_both_context"]["labeled_real_subset"]["token_accuracy"] == 0.89181
    sweep = report["threshold_sweep_v4_default"]  # type: ignore[index]
    assert [row["threshold"] for row in sweep] == [
        0.5,
        0.55,
        0.6,
        0.65,
        0.7,
        0.75,
        0.8,
        0.85,
        0.9,
    ]
    at_default = next(row for row in sweep if row["threshold"] == 0.7)
    assert at_default["gold_token_accuracy"] == 0.988166
    assert at_default["real_token_accuracy"] == 0.88271
    assert all(row["real_fnr"] == 0.0 for row in sweep)


def test_v4_report_assets_speech_and_delta(report: dict[str, object]) -> None:
    assets = report["assets"]  # type: ignore[index]
    assert assets["default_pvd_v4"]["sha256"] == hashlib.sha256(
        PVD_V4.read_bytes()
    ).hexdigest()
    assert assets["default_pvd_v4"]["codes"] == 6642
    assert assets["default_pvd_v4"]["confident_codes"] == 3147
    assert assets["surface_lexicon_v4"]["tokens"] == 22057
    assert assets["wordlist_additions_v4"]["rows"] == 1211
    assert assets["wordlist_additions_v4"]["manual_allowlist_rows"] == 35
    assert assets["wordlist_additions_v4"]["auto_rows"] == 1176
    speech = report["speech"]  # type: ignore[index]
    assert speech["report_path"] == "benchmarks/speech_v4.json"
    assert speech["sha256"] == hashlib.sha256(SPEECH_V4.read_bytes()).hexdigest()
    assert speech["report"]["summary"]["feature_probes_passed"] == "8/8"
    assert speech["report"]["summary"]["audio_roundtrip_performed"] is False
    assert speech["report"]["pre_tts"]["real_code_mixed_holdout"]["honest_coverage"] > 0.78
    delta = report["delta_v3_v4"]  # type: ignore[index]
    assert delta["labeled_real_subset_token_accuracy"]["v3"] == 0.779575
    assert delta["labeled_real_subset_token_accuracy"]["v4"] == 0.88271
    assert delta["labeled_real_subset_token_accuracy"]["delta"] == 0.103135
    assert delta["gold_token_accuracy"]["delta"] == 0.017752
    default_pair = report["default_pair"]  # type: ignore[index]
    pair_real = default_pair["labeled_real_subset"]
    assert pair_real["v4"]["token_accuracy"] == 0.88271
    assert pair_real["legacy"]["token_accuracy"] == 0.782609
    assert default_pair["gold"]["v4"]["token_accuracy"] == 0.988166


def test_build_report_small_fixture(tmp_path: Path) -> None:
    benchmark = tmp_path / "tiny.txt"
    benchmark.write_text(
        "\n".join(["mero naam ram ho", "thik thikai dai", "pani ko bottle"]) + "\n",
        encoding="utf-8",
    )
    speech = tmp_path / "missing_speech.json"
    payload = bench4.build_report(
        gold_path=GOLD,
        benchmark_path=benchmark,
        mixed_50_path=MIXED,
        heldout_path=HELDOUT,
        wordlist_path=WORDLIST,
        seed_pvd_path=SEED_PVD,
        corpus_v3_pvd_path=CORPUS_V3,
        speech_report_path=speech,
        v3_report_path=ROOT / "benchmarks" / "v3_report.json",
        thresholds=[0.6, 0.7, 0.8],
        default_threshold=0.7,
        latency_runs=1,
    )
    assert payload["variants"]["v4_default"]["gold"]["token_accuracy"] == 0.988166
    assert payload["variants"]["seed_legacy_default"]["gold"]["token_accuracy"] == 0.970414
    assert payload["speech"]["available"] is False
    assert len(payload["threshold_sweep_v4_default"]) == 3
    assert payload["latency"]["v4_default"]["ms_per_100_chars"]["mean"] > 0
    assert payload["variants"]["v4_default"]["labeled_real_subset"]["token_accuracy"] == 0.88271
    json.dumps(payload, ensure_ascii=False)
