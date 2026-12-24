"""Tests for scripts/benchmark_v2.py and the held-out gold fixture."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "benchmark_v2.py"
GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
MIXED = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"


def load_benchmark() -> ModuleType:
    spec = importlib.util.spec_from_file_location("benchmark_v2", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def benchmark_module() -> ModuleType:
    return load_benchmark()


def test_gold_fixture_structure_and_category_counts(benchmark_module: ModuleType) -> None:
    rows = benchmark_module.load_gold(GOLD)
    assert len(rows) == 70
    counts = {category: 0 for category in benchmark_module.CATEGORIES}
    for row in rows:
        assert set(row) == {"input", "expected", "category"}
        counts[row["category"]] += 1
    assert counts == {
        "mixed_chat": 20,
        "english_heavy": 15,
        "clean_devanagari": 15,
        "preeti": 10,
        "broken_unicode": 10,
    }
    assert len({row["input"] for row in rows}) > 60


def test_gold_fixture_never_used_to_build_pvd() -> None:
    generator = (ROOT / "scripts" / "generate_seed_pvd.py").read_text(encoding="utf-8")
    seed_words = (ROOT / "scripts" / "seed_words.tsv").read_text(encoding="utf-8")
    assert "gold" not in generator.lower()
    assert "gold" not in seed_words.lower()
    gold_text = GOLD.read_text(encoding="utf-8")
    assert "gold" not in gold_text.lower()


def test_eval_tokenizer_and_edit_helpers(benchmark_module: ModuleType) -> None:
    tokens = benchmark_module.eval_tokens
    assert tokens("I don't know") == ["I", "don't", "know"]
    assert tokens("I don\u2019t know") == ["I", "don\u2019t", "know"]
    assert tokens("mero 5000ko") == ["mero", "5000ko"]
    assert tokens("'pani'") == ["'", "pani", "'"]
    assert tokens("मेरो account") == ["मेरो", "account"]
    stats = benchmark_module._token_edit_stats(["a", "b"], ["a", "c"])
    assert stats == (1, 1, 0, 0)
    assert benchmark_module._token_edit_stats(["a", "b"], ["a"]) == (1, 0, 1, 0)
    assert benchmark_module.char_distance("kitten", "sitting") == 3
    assert benchmark_module.char_distance("abc", "abc") == 0
    ordered = [1.0, 2.0, 3.0, 4.0]
    assert benchmark_module.percentile(ordered, 50) == pytest.approx(2.5)
    assert benchmark_module.percentile(ordered, 0) == 1.0
    assert benchmark_module.percentile(ordered, 100) == 4.0


def test_gold_default_and_context_evaluation_invariants(benchmark_module: ModuleType) -> None:
    rows = benchmark_module.load_gold(GOLD)
    wordlist = benchmark_module.load_wordlist(WORDLIST)
    default = benchmark_module.evaluate_gold(
        rows, threshold=0.70, context_disambiguate=False, wordlist=wordlist
    )
    context = benchmark_module.evaluate_gold(
        rows, threshold=0.70, context_disambiguate=True, wordlist=wordlist
    )
    cov = default["coverage"]
    assert cov["total_latin"] == (
        cov["english_guarded"]
        + cov["pvd_resolved"]
        + cov["context_resolved"]
        + cov["unresolved_total"]
    )
    assert cov["unresolved_total"] == (
        cov["unresolved_below_threshold"] + cov["unresolved_pvd_miss"]
    )
    assert cov["context_resolved"] == 0
    assert cov["raw_coverage"] == pytest.approx(
        cov["pvd_resolved"] / cov["total_latin"], abs=1e-5
    )
    assert cov["honest_coverage"] == pytest.approx(
        cov["pvd_resolved"] / (cov["total_latin"] - cov["english_guarded"]), abs=1e-5
    )
    assert 0.0 <= default["false_normalization_rate"] <= 1.0
    assert default["token_accuracy"] > 0.9
    assert default["sentence_exact_match_rate"] > 0.8
    assert context["token_accuracy"] >= default["token_accuracy"]
    assert context["sentence_exact_match_rate"] >= default["sentence_exact_match_rate"]
    assert context["coverage"]["context_resolved"] > 0
    assert set(default["by_category"]) == set(benchmark_module.CATEGORIES)


def test_threshold_sweep_monotone_coverage(benchmark_module: ModuleType) -> None:
    rows = benchmark_module.load_gold(GOLD)
    wordlist = benchmark_module.load_wordlist(WORDLIST)
    sweep = benchmark_module.threshold_sweep(rows, [0.50, 0.70, 0.90], wordlist=wordlist)
    assert [item["threshold"] for item in sweep] == [0.50, 0.70, 0.90]
    assert sweep[0]["pvd_resolved"] >= sweep[1]["pvd_resolved"] >= sweep[2]["pvd_resolved"]
    assert sweep[0]["raw_coverage"] >= sweep[1]["raw_coverage"] >= sweep[2]["raw_coverage"]
    for item in sweep:
        assert item["total_latin"] == (
            item["english_guarded"]
            + item["pvd_resolved"]
            + item["unresolved_below_threshold"]
            + item["unresolved_pvd_miss"]
        )


def test_build_report_with_small_custom_fixtures(
    benchmark_module: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gold = tmp_path / "gold.jsonl"
    gold.write_text(
        "\n".join(
            [
                json.dumps(
                    {"input": "mero", "expected": "मेरो", "category": "mixed_chat"}
                ),
                json.dumps(
                    {"input": "account", "expected": "account", "category": "english_heavy"}
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    bench = tmp_path / "bench.txt"
    bench.write_text("mero account\n" * 5, encoding="utf-8")
    mixed = tmp_path / "mixed.txt"
    mixed.write_text("mero\naccount\n", encoding="utf-8")
    out = tmp_path / "report.json"
    rc = benchmark_module.main(
        [
            "--gold",
            str(gold),
            "--benchmark-sentences",
            str(bench),
            "--mixed-50",
            str(mixed),
            "--reference-wordlist",
            str(WORDLIST),
            "--out",
            str(out),
            "--thresholds",
            "0.70",
            "--latency-runs",
            "2",
            "--v1-baseline",
            str(tmp_path / "absent_baseline.json"),
        ]
    )
    capsys.readouterr()
    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    default = report["accuracy"]["default"]
    assert default["rows"] == 2
    assert default["token_accuracy"] == pytest.approx(1.0)
    assert default["sentence_exact_match_rate"] == pytest.approx(1.0)
    assert default["cer"] == pytest.approx(0.0)
    assert default["false_normalization_rate"] == pytest.approx(0.0)
    cov = report["coverage"]["gold_eval"]
    assert cov["total_latin"] == 2
    assert cov["english_guarded"] == 1
    assert cov["pvd_resolved"] == 1
    assert cov["unresolved_total"] == 0
    assert cov["raw_coverage"] == pytest.approx(0.5)
    assert cov["honest_coverage"] == pytest.approx(1.0)
    assert report["threshold_sweep"][0]["threshold"] == 0.70
    assert report["latency"]["ms_per_100_chars"]["mean"] >= 0.0
    assert report["latency"]["method"]["runs"] == 2
    assert report["environment"]["python_version"]
    assert report["pvd"]["is_synthetic"] is True
    assert report["v1_baseline"] is None
    assert report["delta_v1_v2"] is None


def test_full_report_end_to_end(
    benchmark_module: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "v2_report.json"
    rc = benchmark_module.main(
        [
            "--out",
            str(out),
            "--latency-runs",
            "1",
            "--thresholds",
            "0.50,0.55,0.60,0.65,0.70,0.75,0.80,0.85,0.90",
            "--v1-baseline",
            str(tmp_path / "absent_baseline.json"),
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "accuracy(default):" in captured.out
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["inputs"]["gold_eval"]["rows"] == 70
    assert report["inputs"]["gold_eval"]["used_to_build_pvd"] is False
    assert len(report["threshold_sweep"]) == 9
    assert report["accuracy"]["context_on"] is not None
    for key in ("mean", "p50", "p95", "p99"):
        assert key in report["latency"]["ms_per_100_chars"]
        assert key in report["latency"]["ms_per_sentence"]
    assert report["pvd"]["source"].upper().find("SYNTHETIC") >= 0
    assert report["pvd"]["real_corpus_mode"]["real_corpus_files_found"] == []


def test_delta_builder(benchmark_module: ModuleType) -> None:
    baseline = {
        "accuracy": {"default": {"token_accuracy": 0.5}},
        "coverage": {"gold_eval": {"total_latin": 10}},
        "latency": {"ms_per_100_chars": {"p50": 1.0}},
    }
    report = {
        "accuracy": {"default": {"token_accuracy": 0.75}},
        "coverage": {"gold_eval": {"total_latin": 12}},
        "latency": {"ms_per_100_chars": {"p50": 0.5}},
    }
    delta = benchmark_module._build_delta(baseline, report)
    assert delta["accuracy.token_accuracy"]["delta"] == pytest.approx(0.25)
    assert delta["coverage.total_latin"]["delta"] == 2
    assert delta["latency.ms_per_100_chars.p50"]["delta"] == pytest.approx(-0.5)


@pytest.mark.parametrize(
    ("content", "expected_rc"),
    [
        ("not json\n", 1),
        ('{"input": "x", "expected": "y", "category": "bogus"}\n', 1),
        ('{"input": "x", "expected": "y"}\n', 1),
    ],
)
def test_bad_gold_fixture_returns_one(
    benchmark_module: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    content: str,
    expected_rc: int,
) -> None:
    bad = tmp_path / "bad_gold.jsonl"
    bad.write_text(content, encoding="utf-8")
    rc = benchmark_module.main(
        [
            "--gold",
            str(bad),
            "--out",
            str(tmp_path / "out.json"),
            "--latency-runs",
            "1",
        ]
    )
    captured = capsys.readouterr()
    assert rc == expected_rc
    assert "error:" in captured.err


def test_invalid_latency_runs_and_thresholds_return_one(
    benchmark_module: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = benchmark_module.main(["--out", str(tmp_path / "o.json"), "--latency-runs", "0"])
    assert rc == 1
    capsys.readouterr()
    rc = benchmark_module.main(
        ["--out", str(tmp_path / "o.json"), "--thresholds", "abc", "--latency-runs", "1"]
    )
    assert rc == 1
    capsys.readouterr()
