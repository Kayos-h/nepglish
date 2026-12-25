"""Tests for scripts/benchmark_typo_v4.py and benchmarks/v4_typo_report.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import benchmark_typo_v4 as bench_typo

ROOT = Path(__file__).resolve().parent.parent
TYPO_REPORT = ROOT / "benchmarks" / "v4_typo_report.json"
V4_REPORT = ROOT / "benchmarks" / "v4_report.json"
GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
HELDOUT = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"


@pytest.fixture(scope="module")
def report() -> dict[str, object]:
    assert TYPO_REPORT.exists()
    payload = json.loads(TYPO_REPORT.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_typo_report_is_separate_and_references_untouched_v4_report(
    report: dict[str, object],
) -> None:
    assert report["report_version"] == "4.0-typo-delta"
    assert report["package_version"] == "0.4.0"
    assert report["generated_by"] == "scripts/benchmark_typo_v4.py"
    base = report["base_v4_report"]  # type: ignore[index]
    assert base["path"] == "benchmarks/v4_report.json"
    assert base["available"] is True
    assert base["modified_by_this_script"] is False
    assert base["sha256"] == hashlib.sha256(V4_REPORT.read_bytes()).hexdigest()
    assert base["v4_default_gold_token_accuracy"] == 0.988166
    assert base["v4_default_labeled_real_token_accuracy"] == 0.88271
    core = report["core_v4"]  # type: ignore[index]
    assert core["all_match_frozen_v4_report_baseline"] is True
    assert all(core["matches_frozen_v4_report_baseline"].values())
    assert core["typo_fnr_remains_zero"] is True
    assert core["baseline"]["gold"]["token_accuracy"] == 0.988166
    assert core["baseline"]["labeled_real_subset"]["token_accuracy"] == 0.88271
    assert core["typo_tolerant"]["gold"]["false_normalization_rate"] == 0.0
    assert core["typo_tolerant"]["labeled_real_subset"]["false_normalization_rate"] == 0.0


def test_typo_report_metrics_fnr_probes_and_safety(report: dict[str, object]) -> None:
    assert report["fnr_remains_zero"] is True
    baseline = report["baseline"]  # type: ignore[index]
    typo = report["typo_tolerant"]  # type: ignore[index]
    delta = report["delta"]  # type: ignore[index]
    for name in ("gold", "labeled_real_subset", "noop_subset", "typo_probes"):
        assert typo[name]["false_normalization_rate"] == 0.0
        assert delta[name]["typo_fnr"] == 0.0
    assert baseline["gold"]["false_normalization_rate"] == 0.0
    assert baseline["labeled_real_subset"]["false_normalization_rate"] == 0.0
    assert baseline["noop_subset"]["false_normalization_rate"] == 0.0
    assert baseline["typo_probes"]["false_normalization_rate"] == 0.7
    assert typo["typo_probes"]["false_normalization_rate"] == 0.0
    assert typo["typo_probes"]["token_accuracy"] == 1.0
    assert typo["typo_probes"]["sentence_exact_match_rate"] == 1.0
    assert delta["typo_probes"]["typo_corrections_applied"] == 8
    assert report["probe_summary"] == {
        "total": 8,
        "improved_exact_match": 6,
        "unchanged_output": 2,
    }
    probes = report["probes"]  # type: ignore[index]
    assert len(probes) == 8
    by_id = {probe["probe_id"]: probe for probe in probes}
    assert by_id["english_transposition"]["baseline"]["exact_match"] is False
    assert by_id["english_transposition"]["typo_tolerant"]["output"] == (
        "मेरो transaction check गर"
    )
    assert by_id["english_transposition"]["typo_tolerant"]["typo_corrections"][0] == {
        "input": "transcation",
        "original": "transcation",
        "corrected": "transaction",
        "kind": "english",
        "edit_kind": "transposition",
        "source": "english_wordlist.txt",
        "display": "transcation → transaction",
    }
    assert by_id["three_typos_one_sentence"]["typo_tolerant"]["output"] == (
        "transaction balance account"
    )
    assert by_id["short_words_protected"]["baseline"]["output"] == (
        by_id["short_words_protected"]["typo_tolerant"]["output"]
    )
    assert by_id["ambiguous_tie_untouched"]["baseline"]["output"] == (
        by_id["ambiguous_tie_untouched"]["typo_tolerant"]["output"]
    )
    assert all(
        value is True
        for value in report["safety_checks"].values()  # type: ignore[union-attr]
    )
    latency = report["latency_typo_layer"]  # type: ignore[index]
    assert latency["under_2ms_per_100_chars"] is True
    assert latency["ms_per_100_chars"]["mean"] < 2.0
    assert latency["method"]["runs"] == 3


def test_helpers_and_missing_base_report(tmp_path: Path) -> None:
    corrected, corrections = bench_typo._typo_corrected_text(
        "mero transcation balnce accout"
    )
    assert corrected == "mero transaction balance account"
    assert [item.corrected for item in corrections] == [
        "transaction",
        "balance",
        "account",
    ]
    untouched, no_corrections = bench_typo._typo_corrected_text("")
    assert untouched == ""
    assert no_corrections == []
    assert bench_typo._coverage_rule("surface_lexicon") == "pvd"
    assert bench_typo._coverage_rule("colloquial_phrase") == "pvd"
    assert bench_typo._coverage_rule("numeric_suffix") == "english_wordlist"
    assert bench_typo._coverage_rule("context") == "context"
    assert bench_typo._coverage_rule("corpus_context") == "corpus_context"
    assert bench_typo._coverage_rule("below_threshold") == "below_threshold"
    assert bench_typo._coverage_rule("pvd_miss") == "pvd_miss"
    assert bench_typo._coverage_rule("unexpected") == "pvd_miss"
    assert bench_typo._display(tmp_path / "x.json").endswith("x.json")
    missing = bench_typo._load_base_report_summary(tmp_path / "missing.json")
    assert missing == {
        "path": (tmp_path / "missing.json").as_posix(),
        "available": False,
        "sha256": None,
    } or missing["available"] is False


def test_build_report_small_and_main_writes_only_out(tmp_path: Path) -> None:
    tiny_benchmark = tmp_path / "tiny.txt"
    tiny_benchmark.write_text(
        "\n".join(
            [
                "mero transcation balnce accout",
                "mero naam ram ho",
                "mero account ko balance kati cha",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    before_v4 = V4_REPORT.read_bytes()
    payload = bench_typo.build_report(
        gold_path=GOLD,
        heldout_path=HELDOUT,
        benchmark_path=tiny_benchmark,
        wordlist_path=WORDLIST,
        base_report_path=V4_REPORT,
        latency_runs=1,
    )
    assert payload["core_v4"]["all_match_frozen_v4_report_baseline"] is True
    assert payload["fnr_remains_zero"] is True
    assert payload["latency_typo_layer"]["method"]["sentences"] == 3
    assert payload["inputs"]["benchmark_sentences"]["sentences"] == 3  # type: ignore[index]
    json.dumps(payload, ensure_ascii=False)

    out_path = tmp_path / "typo_report.json"
    assert (
        bench_typo.main(
            [
                "--out",
                str(out_path),
                "--benchmark",
                str(tiny_benchmark),
                "--base-report",
                str(V4_REPORT),
                "--latency-runs",
                "1",
            ]
        )
        == 0
    )
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["report_version"] == "4.0-typo-delta"
    assert V4_REPORT.read_bytes() == before_v4
    assert not (tmp_path / "typo_report.json.tmp").exists()
    with pytest.raises(ValueError, match="latency_runs"):
        bench_typo.build_report(
            benchmark_path=tiny_benchmark,
            latency_runs=0,
        )
    parser = bench_typo._build_parser()
    defaults = parser.parse_args([])
    assert defaults.out == bench_typo.DEFAULT_OUT
    assert defaults.latency_runs == 3
