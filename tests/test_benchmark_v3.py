"""Tests for scripts/benchmark_v3.py and the v3 report/fixtures."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "benchmark_v3.py"
V3_REPORT = ROOT / "benchmarks" / "v3_report.json"
V2_REPORT = ROOT / "benchmarks" / "v2_report.json"
V1_REPORT = ROOT / "benchmarks" / "v1_baseline.json"
HELDOUT = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
SPEECH = ROOT / "benchmarks" / "speech_v3.json"
CORPUS_PVD = ROOT / "data" / "pvd_corpus_v3.json"
GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
MIXED = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("benchmark_v3", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench_module() -> ModuleType:
    return load_script()


@pytest.fixture(scope="module")
def v3_report() -> dict[str, object]:
    assert V3_REPORT.exists(), "benchmarks/v3_report.json must be generated and committed"
    payload = json.loads(V3_REPORT.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_heldout_real_fixture_structure_and_licenses() -> None:
    rows = [
        json.loads(line)
        for line in HELDOUT.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 104
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["category"]] = counts.get(row["category"], 0) + 1
        assert row["row_id"].startswith("00")
        assert row["license"] in {"MIT", "CC BY 4.0"}
        assert row["origin"] == "boredoom17"
        if row["category"] in {"real_devanagari", "real_english_heavy"}:
            assert row["expected"] == row["input"]
        else:
            assert isinstance(row["expected"], str) and row["expected"]
    assert counts == {
        "real_devanagari": 40,
        "real_english_heavy": 11,
        "real_latin": 33,
        "real_mixed": 20,
    }
    metadata = json.loads(
        (ROOT / "tests" / "fixtures" / "heldout_real_v3.metadata.json").read_text(
            encoding="utf-8"
        )
    )
    assert metadata["original_rows"] == 113
    assert metadata["excluded_non_nepali_non_english_count"] == 9
    assert len(metadata["excluded_non_nepali_non_english_rows"]) == 9
    assert metadata["rows_after_exclusion"] == 104
    assert metadata["labeled_real_latin_mixed_rows"] == 53
    assert metadata["clean_english_noop_rows"] == 51
    assert metadata["label_status"] == "assistant_drafted_pending_human_verification"
    assert metadata["bonus_rows_included"] is False
    assert metadata["fixture_sha256"] == hashlib.sha256(HELDOUT.read_bytes()).hexdigest()
    assert (ROOT / "tests" / "fixtures" / "heldout_real_v3.unlabeled.bak").exists()


def test_v3_report_compatibility_with_v2_default(v3_report: dict[str, object]) -> None:
    assert v3_report["report_version"] == "3.0"
    assert v3_report["package_version"] == "0.3.0"
    assert v3_report["generated_by"] == "scripts/benchmark_v3.py"
    v2 = json.loads(V2_REPORT.read_text(encoding="utf-8"))
    v2_default = v2["accuracy"]["default"]
    v3_default = v3_report["accuracy"]["default"]  # type: ignore[index]
    for key in (
        "token_accuracy",
        "sentence_exact_match_rate",
        "cer",
        "wer",
        "false_normalization_rate",
    ):
        assert v3_default[key] == v2_default[key], key
    assert (
        v3_default["coverage"]["total_latin"] == v2["coverage"]["gold_eval"]["total_latin"]
    )
    assert (
        v3_default["coverage"]["honest_coverage"]
        == v2["coverage"]["gold_eval"]["honest_coverage"]
    )
    assert [row["threshold"] for row in v3_report["threshold_sweep"]] == [  # type: ignore[union-attr]
        0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90
    ]
    delta = v3_report["delta_v2_v3"]
    assert delta["v2_report_sha256"] == hashlib.sha256(V2_REPORT.read_bytes()).hexdigest()  # type: ignore[index]
    assert delta["metrics"]["accuracy.token_accuracy"]["delta"] == 0.0  # type: ignore[index]


def test_v3_report_variants_and_real_corpus_sections(v3_report: dict[str, object]) -> None:
    variants = v3_report["accuracy"]["variants"]  # type: ignore[index]
    assert set(variants) == {
        "seed_default",
        "seed_context",
        "seed_corpus_context",
        "corpus_pvd_default",
        "corpus_pvd_corpus_context",
    }
    assert variants["seed_corpus_context"]["token_accuracy"] == 0.994083
    assert variants["seed_corpus_context"]["sentence_exact_match_rate"] == 0.971429
    assert variants["seed_corpus_context"]["coverage"]["context_resolved"] == 8
    assert variants["seed_corpus_context"]["coverage"]["unresolved_total"] == 2
    assert variants["seed_default"]["false_normalization_rate"] == 0.0
    for payload in variants.values():
        assert payload["false_normalization_rate"] == 0.0
        assert payload["coverage"]["english_guarded"] == 125
    mixed_variants = v3_report["coverage"]["mixed_50_variants"]  # type: ignore[index]
    assert mixed_variants["seed_default"]["coverage"]["total_latin"] == 235
    assert mixed_variants["seed_default"]["false_normalization_rate"] == 0.0

    real = v3_report["real_corpus_evaluation"]["heldout_real"]  # type: ignore[index]
    assert real["rows"] == 104
    assert real["labeled_real_subset_rows"] == 53
    assert real["noop_subset_rows"] == 51
    assert real["headline_subset"] == "labeled_real_subset"
    assert real["label_status"] == "assistant_drafted_pending_human_verification"
    assert "drafted by the assistant" in real["label_provenance"]
    assert real["noop_subset_is_noop"] is True
    assert "excluded from headline accuracy" in real["noop_subset_role"]
    assert "NOT Romanized disambiguation accuracy" in real["noop_subset_note"]
    real_variants = real["variants"]
    for payload in real_variants.values():
        labeled_eval = payload["labeled_real_subset"]
        assert labeled_eval["expected_available"] is True
        assert labeled_eval["false_normalization_rate"] == 0.0
        assert labeled_eval["top_error_tokens"]
        assert labeled_eval["top_error_tokens"][0]["count"] >= 1
        noop_eval = payload["noop_subset"]
        assert noop_eval["token_accuracy"] == 1.0
        assert noop_eval["sentence_exact_match_rate"] == 1.0
        assert noop_eval["false_normalization_rate"] == 0.0
    seed_labeled = real_variants["seed_default"]["labeled_real_subset"]
    assert seed_labeled["token_accuracy"] == 0.779575
    assert seed_labeled["sentence_exact_match_rate"] == 0.301887
    assert seed_labeled["cer"] == 0.193011
    assert seed_labeled["wer"] == 0.22548
    assert seed_labeled["coverage"]["total_latin"] == 575
    assert seed_labeled["coverage"]["english_guarded"] == 133
    assert seed_labeled["coverage"]["pvd_resolved"] == 155
    assert seed_labeled["coverage"]["unresolved_total"] == 287
    assert seed_labeled["coverage"]["unresolved_below_threshold"] == 55
    assert seed_labeled["coverage"]["unresolved_pvd_miss"] == 232
    assert seed_labeled["coverage"]["raw_coverage"] == 0.269565
    assert seed_labeled["coverage"]["honest_coverage"] == 0.350679
    corpus_labeled = real_variants["corpus_pvd_default"]["labeled_real_subset"]
    assert corpus_labeled["token_accuracy"] == 0.804853
    assert corpus_labeled["coverage"]["honest_coverage"] == 0.477376
    best_labeled = real_variants["corpus_pvd_corpus_context"]["labeled_real_subset"]
    assert best_labeled["token_accuracy"] == 0.812942
    assert best_labeled["token_accuracy"] > seed_labeled["token_accuracy"]


def test_v3_report_pvd_wordlist_and_assets(v3_report: dict[str, object]) -> None:
    pvd = v3_report["pvd"]  # type: ignore[index]
    corpus_pvd = v3_report["corpus_pvd"]  # type: ignore[index]
    assert pvd["is_synthetic"] is True
    assert pvd["size"] == 866
    assert pvd["default_in_package"] is True
    assert corpus_pvd["is_synthetic"] is False
    assert corpus_pvd["size"] == 32212
    assert corpus_pvd["default_in_package"] is False
    assert "CC BY-SA 4.0" in corpus_pvd["license"]
    assert corpus_pvd["sha256"] == hashlib.sha256(CORPUS_PVD.read_bytes()).hexdigest()
    # Confidence inflation is exposed: singleton codes get automatic weight 1.0.
    assert corpus_pvd["min_count"] == 1
    assert corpus_pvd["singleton_codes"] == 3759
    assert corpus_pvd["singleton_confident_codes"] == 3759
    assert corpus_pvd["confident_codes"] == 6543
    assert corpus_pvd["confident_codes_excluding_singletons"] == 2784
    assert corpus_pvd["confident_code_coverage"] == 0.675581
    assert corpus_pvd["confident_code_coverage_excluding_singletons"] == 0.287455
    assert "not calibrated probabilities" in corpus_pvd["confidence_caveat"]
    assert "pani ko bottle" in corpus_pvd["homograph_notes"]["PNI"]
    wordlist = v3_report["wordlist"]  # type: ignore[index]
    assert wordlist["reference_words"] == 1313
    assert wordlist["additions_v3"]["rows"] == 48
    assert len(wordlist["additions_v3"]["columns"]) == 6
    assets = v3_report["real_corpus_evaluation"]["committed_assets"]  # type: ignore[index]
    assert set(assets) == {
        "pvd_corpus_v3",
        "wordlist_additions_v3",
        "context_bigrams_v3",
        "heldout_real_fixture",
    }
    assert assets["heldout_real_fixture"]["sha256"] == hashlib.sha256(
        HELDOUT.read_bytes()
    ).hexdigest()


def test_v3_report_d20_audit(v3_report: dict[str, object]) -> None:
    audit = v3_report["d20_collision_audit"]  # type: ignore[index]
    assert audit["codes"] == ["M", "HN", "GRN", "GRKO", "PNI", "MLE"]
    buckets = audit["buckets"]
    assert set(buckets) == set(audit["codes"])
    for code in audit["codes"]:
        bucket = buckets[code]
        assert bucket["seed_top_candidates"]
        assert bucket["corpus_top_candidates"]
        assert bucket["corpus_top_weight"] > 0
        assert len(bucket["examples"]) <= 4
        for example in bucket["examples"]:
            assert example["tokens"]
            assert set(example["outputs"]) == {
                "seed_default",
                "seed_corpus_context",
                "corpus_pvd_default",
                "corpus_pvd_corpus_context",
            }
            assert set(example["token_decisions"]) == set(example["outputs"])
        assert bucket["heldout_rows"] >= 1
        assert bucket["heldout_gap"] is False
    assert audit["heldout_coverage_complete"] is True
    assert audit["zero_occurrence_buckets"] == []
    assert buckets["M"]["heldout_occurrences"] >= 1
    assert buckets["PNI"]["heldout_variant_rules"]["corpus_pvd_default"]["rules"]["pvd"] >= 1
    assert buckets["GRN"]["heldout_occurrences"] >= 1
    assert buckets["MLE"]["heldout_occurrences"] >= 1
    assert (
        buckets["MLE"]["heldout_variant_rules"]["seed_corpus_context"]["rules"][
            "corpus_context"
        ]
        == 1
    )


def test_v3_report_speech_and_comparison(v3_report: dict[str, object]) -> None:
    speech = v3_report["speech"]  # type: ignore[index]
    assert speech["report_path"] == "benchmarks/speech_v3.json"
    assert speech["sha256"] == hashlib.sha256(SPEECH.read_bytes()).hexdigest()
    summary = speech["report"]["summary"]
    assert summary["slr143_rows"] == 675
    assert summary["slr54_holdout_rows"] == 595
    assert summary["audio_roundtrip_performed"] is False
    assert speech["report"]["audio_checks"]["performed"] is False
    comparison = v3_report["v1_v2_v3_comparison"]
    metrics = {row["metric"]: row for row in comparison}
    assert metrics["accuracy.token_accuracy"]["v1"] == 0.964497
    assert metrics["accuracy.token_accuracy"]["v2"] == 0.970414
    assert metrics["accuracy.token_accuracy"]["v3"] == 0.970414
    assert metrics["accuracy.false_normalization_rate"]["v1"] == 0.016
    assert metrics["accuracy.false_normalization_rate"]["v3"] == 0.0
    assert metrics["coverage.honest_coverage"]["v1"] == 0.632653
    assert metrics["coverage.honest_coverage"]["v3"] == 0.857143
    assert metrics["wordlist.reference_words"]["delta_v2_v3"] == 48.0
    assert metrics["pvd.size"]["v3"] == 866
    assert V1_REPORT.exists()


def test_d20_audit_is_deterministic(bench_module: ModuleType) -> None:
    from nepglish_norm.variant_dictionary import VariantDictionary

    wordlist = bench_module.v2.load_wordlist(WORDLIST)
    rows = bench_module.load_heldout_real(HELDOUT)
    seed_path = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"
    audit = bench_module._d20_audit(
        rows,
        wordlist=wordlist,
        seed_pvd=VariantDictionary.load(seed_path),
        corpus_pvd=VariantDictionary.load(CORPUS_PVD),
        seed_payload=json.loads(seed_path.read_text(encoding="utf-8")),
        corpus_payload=json.loads(CORPUS_PVD.read_text(encoding="utf-8")),
        threshold=0.7,
    )
    again = bench_module._d20_audit(
        rows,
        wordlist=wordlist,
        seed_pvd=VariantDictionary.load(seed_path),
        corpus_pvd=VariantDictionary.load(CORPUS_PVD),
        seed_payload=json.loads(seed_path.read_text(encoding="utf-8")),
        corpus_payload=json.loads(CORPUS_PVD.read_text(encoding="utf-8")),
        threshold=0.7,
    )
    assert audit == again
    assert json.dumps(audit, ensure_ascii=False, sort_keys=True)


def test_build_report_small_and_speech_missing(
    tmp_path: Path, bench_module: ModuleType
) -> None:
    small_benchmark = tmp_path / "small.txt"
    small_benchmark.write_text(
        "\n".join(["mero naam ram ho", "pani ko bottle", "aaja 10 baje aauchu"]) + "\n",
        encoding="utf-8",
    )
    report = bench_module.build_report(
        gold_path=GOLD,
        benchmark_path=small_benchmark,
        mixed_50_path=MIXED,
        heldout_real_path=HELDOUT,
        wordlist_path=WORDLIST,
        seed_pvd_path=ROOT / "nepglish_norm" / "data" / "seed_pvd.json",
        corpus_pvd_path=CORPUS_PVD,
        speech_report_path=tmp_path / "missing_speech.json",
        v1_report_path=V1_REPORT,
        v2_report_path=V2_REPORT,
        thresholds=[0.5, 0.7, 0.9],
        default_threshold=0.7,
        latency_runs=1,
    )
    assert report["speech"]["available"] is False
    assert report["accuracy"]["default"]["token_accuracy"] == 0.970414
    assert len(report["threshold_sweep"]) == 3
    assert len(report["threshold_sweep_corpus_pvd"]) == 3
    assert report["latency"]["variants"]["seed_default"]["ms_per_100_chars"]["mean"] > 0
    json.dumps(report, ensure_ascii=False)
