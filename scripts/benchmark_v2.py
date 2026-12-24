"""v2 evaluation and benchmarking harness for nepglish_norm.

Separates three concerns instead of blending a single score:
1. Accuracy on the held-out gold fixture (``tests/fixtures/gold_eval_v2.jsonl``):
   Token Accuracy, Sentence Exact-Match, CER, WER, and False-Normalization
   Rate. Gold rows are never used to build the PVD.
2. Coverage on the gold fixture and the v1 50-sentence set: T (Latin tokens),
   E (English-guarded), R (PVD-resolved >= threshold), U (unresolved, split
   into below-threshold and PVD-miss), raw R/T and honest R/(T-E), plus a
   confidence-threshold sweep.
3. Latency over ``tests/fixtures/benchmark_1000.txt``: mean/p50/p95/p99 in
   ms/100 chars and ms/sentence, warmed up, 5 runs by default, with recorded
   CPU/OS/Python metadata.

Metric definitions (fixed across v1/v2 for fair comparison):
- Evaluation token unit: regex ``[\\u0900-\\u097f]+|[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*|[^\\s]``
  (Devanagari run, Latin/digit run with internal apostrophe, or single
  non-space character). This evaluator tokenizer is independent of the package
  tokenizer so both versions are measured with the same units.
- Token Accuracy: exact matched evaluation tokens / reference tokens (micro).
- WER: evaluation-token edit distance (S+D+I) / reference tokens (micro).
- CER: character Levenshtein distance / reference characters (micro).
- Sentence Exact-Match Rate: rows with actual text == expected / rows.
- False-Normalization Rate: reference English tokens (Latin evaluation tokens
  present in the reference English wordlist) missing from the actual Latin
  token multiset / total reference English tokens.
- Coverage: counted from ``NormalizationResult.replacements`` over all rows;
  U split by ``below_threshold`` vs ``pvd_miss``; raw = R/T, honest = R/(T-E).

Usage::

    python scripts/benchmark_v2.py

Writes ``benchmarks/v2_report.json``. If ``benchmarks/v1_baseline.json`` exists
(measured from v1 HEAD 99237ce with this same harness), the report includes a
v1-vs-v2 delta table.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import math
import os
import platform
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import nepglish_norm
from nepglish_norm.normalize import CONFIDENCE_THRESHOLD, normalize
from nepglish_norm.variant_dictionary import VariantDictionary

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
DEFAULT_BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
DEFAULT_MIXED_50 = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
DEFAULT_WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
DEFAULT_OUT = ROOT / "benchmarks" / "v2_report.json"
DEFAULT_V1_BASELINE = ROOT / "benchmarks" / "v1_baseline.json"

DEFAULT_THRESHOLDS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]
CATEGORIES = ["mixed_chat", "english_heavy", "clean_devanagari", "preeti", "broken_unicode"]

EVAL_TOKEN_RE = re.compile(r"[\u0900-\u097f]+|[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)*|[^\s]")
LATIN_ALPHA_RE = re.compile(r"[A-Za-z]")


def _display_path(path: Path) -> str:
    """Return a repo-relative path string when possible for portable reports."""
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


@dataclass
class _Accumulator:
    """Mutable micro-averaged counts for one evaluation slice."""

    rows: int = 0
    exact_rows: int = 0
    ref_tokens: int = 0
    matched_tokens: int = 0
    word_edits: int = 0
    ref_chars: int = 0
    char_edits: int = 0
    ref_english_tokens: int = 0
    converted_english_tokens: int = 0
    total_latin: int = 0
    english_guarded: int = 0
    pvd_resolved: int = 0
    context_resolved: int = 0
    unresolved_below: int = 0
    unresolved_miss: int = 0


def eval_tokens(text: str) -> list[str]:
    """Tokenize text for evaluation metrics (fixed, package-independent)."""
    return EVAL_TOKEN_RE.findall(text)


def _token_edit_stats(ref: list[str], hyp: list[str]) -> tuple[int, int, int, int]:
    """Return (matches, substitutions, deletions, insertions) via DP alignment."""
    n = len(ref)
    m = len(hyp)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        dp[i][0] = i
    for j in range(m + 1):
        dp[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    matches = substitutions = deletions = insertions = 0
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
            matches += 1
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + 1:
            substitutions += 1
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            deletions += 1
            i -= 1
        else:
            insertions += 1
            j -= 1
    return matches, substitutions, deletions, insertions


def char_distance(ref: str, hyp: str) -> int:
    """Return the character-level Levenshtein distance between ref and hyp."""
    if ref == hyp:
        return 0
    if not ref:
        return len(hyp)
    if not hyp:
        return len(ref)
    previous = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        current = [i]
        for j, hc in enumerate(hyp, 1):
            cost = 0 if rc == hc else 1
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            )
        previous = current
    return previous[-1]


def _eng_key(token: str) -> str:
    """Lowercase key with curly apostrophe normalized to straight."""
    return token.lower().replace("\u2019", "'")


def load_wordlist(path: Path) -> frozenset[str]:
    """Load lowercase reference English tokens from the wordlist file."""
    words: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        word = line.strip().lower()
        if word and not word.startswith("#"):
            words.add(word)
    return frozenset(words)


def load_gold(path: Path) -> list[dict[str, str]]:
    """Load and validate the gold JSONL fixture."""
    rows: list[dict[str, str]] = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number}: invalid JSON ({exc})") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"{path}:{line_number}: row must be a JSON object")
        for field in ("input", "expected", "category"):
            value = payload.get(field)
            if not isinstance(value, str) or not value:
                raise ValueError(f"{path}:{line_number}: field {field!r} must be non-empty string")
        category = payload["category"]
        if category not in CATEGORIES:
            raise ValueError(f"{path}:{line_number}: unknown category {category!r}")
        rows.append(
            {"input": payload["input"], "expected": payload["expected"], "category": category}
        )
    if not rows:
        raise ValueError(f"{path}: gold fixture is empty")
    return rows


def _supports_context() -> bool:
    """Return True when the imported normalize() accepts context_disambiguate."""
    return "context_disambiguate" in inspect.signature(normalize).parameters


def _normalize_call(
    text: str,
    *,
    threshold: float,
    context_disambiguate: bool,
) -> Any:
    """Call normalize() compatibly with v1 (no context kwarg) and v2."""
    if context_disambiguate:
        return normalize(
            text, confidence_threshold=threshold, context_disambiguate=True
        )
    return normalize(text, confidence_threshold=threshold)


def _accumulate_row(
    acc: _Accumulator,
    row: dict[str, str],
    result: Any,
    wordlist: frozenset[str],
) -> None:
    """Accumulate metrics for one row into ``acc``."""
    expected = row["expected"]
    actual = result.text
    ref_toks = eval_tokens(expected)
    hyp_toks = eval_tokens(actual)
    matches, subs, dels, ins = _token_edit_stats(ref_toks, hyp_toks)
    acc.rows += 1
    acc.exact_rows += 1 if actual == expected else 0
    acc.ref_tokens += len(ref_toks)
    acc.matched_tokens += matches
    acc.word_edits += subs + dels + ins
    acc.ref_chars += len(expected)
    acc.char_edits += char_distance(expected, actual)

    # Reference English tokens: every Latin token in an English-heavy gold row
    # is true English; elsewhere a Latin token counts as English when it is in
    # the reference wordlist (gold mixed rows may keep unresolved Nepali Latin).
    english_heavy = row["category"] == "english_heavy"
    ref_eng = Counter(
        _eng_key(tok)
        for tok in ref_toks
        if LATIN_ALPHA_RE.search(tok)
        and (english_heavy or _eng_key(tok) in wordlist)
    )
    actual_latin = Counter(
        _eng_key(tok) for tok in hyp_toks if LATIN_ALPHA_RE.search(tok)
    )
    for key, count in ref_eng.items():
        acc.ref_english_tokens += count
        missing = max(0, count - actual_latin.get(key, 0))
        acc.converted_english_tokens += missing

    for replacement in result.replacements:
        acc.total_latin += 1
        rule = replacement.rule
        if rule == "english_wordlist":
            acc.english_guarded += 1
        elif rule == "pvd":
            acc.pvd_resolved += 1
        elif rule == "context":
            acc.context_resolved += 1
        elif rule == "below_threshold":
            acc.unresolved_below += 1
        else:
            acc.unresolved_miss += 1


def _finalize(acc: _Accumulator) -> dict[str, Any]:
    """Convert accumulated counts into rounded metrics."""
    unresolved_total = acc.unresolved_below + acc.unresolved_miss
    non_english = acc.total_latin - acc.english_guarded
    raw_cov = acc.pvd_resolved / acc.total_latin if acc.total_latin else 0.0
    honest_cov = acc.pvd_resolved / non_english if non_english else 0.0
    return {
        "rows": acc.rows,
        "token_accuracy": round(acc.matched_tokens / acc.ref_tokens, 6)
        if acc.ref_tokens
        else 0.0,
        "sentence_exact_match_rate": round(acc.exact_rows / acc.rows, 6) if acc.rows else 0.0,
        "cer": round(acc.char_edits / acc.ref_chars, 6) if acc.ref_chars else 0.0,
        "wer": round(acc.word_edits / acc.ref_tokens, 6) if acc.ref_tokens else 0.0,
        "false_normalization_rate": round(
            acc.converted_english_tokens / acc.ref_english_tokens, 6
        )
        if acc.ref_english_tokens
        else 0.0,
        "coverage": {
            "total_latin": acc.total_latin,
            "english_guarded": acc.english_guarded,
            "pvd_resolved": acc.pvd_resolved,
            "context_resolved": acc.context_resolved,
            "unresolved_total": unresolved_total,
            "unresolved_below_threshold": acc.unresolved_below,
            "unresolved_pvd_miss": acc.unresolved_miss,
            "raw_coverage": round(raw_cov, 6),
            "honest_coverage": round(honest_cov, 6),
        },
    }


def evaluate_gold(
    rows: list[dict[str, str]],
    *,
    threshold: float,
    context_disambiguate: bool,
    wordlist: frozenset[str],
) -> dict[str, Any]:
    """Evaluate all gold rows and return overall + per-category metrics."""
    overall = _Accumulator()
    by_category: dict[str, _Accumulator] = {category: _Accumulator() for category in CATEGORIES}
    for row in rows:
        result = _normalize_call(
            row["input"], threshold=threshold, context_disambiguate=context_disambiguate
        )
        _accumulate_row(overall, row, result, wordlist)
        _accumulate_row(by_category[row["category"]], row, result, wordlist)
    payload = _finalize(overall)
    payload["by_category"] = {
        category: _finalize(by_category[category]) for category in CATEGORIES
    }
    return payload


def _coverage_from_rows(
    rows: list[dict[str, str]], *, threshold: float, wordlist: frozenset[str]
) -> dict[str, Any]:
    """Coverage-only pass over sentence rows encoded as gold-like dicts."""
    acc = _Accumulator()
    for row in rows:
        result = normalize(row["input"], confidence_threshold=threshold)
        _accumulate_row(acc, row, result, wordlist)
    unresolved_total = acc.unresolved_below + acc.unresolved_miss
    non_english = acc.total_latin - acc.english_guarded
    raw_cov = acc.pvd_resolved / acc.total_latin if acc.total_latin else 0.0
    honest_cov = acc.pvd_resolved / non_english if non_english else 0.0
    return {
        "total_latin": acc.total_latin,
        "english_guarded": acc.english_guarded,
        "pvd_resolved": acc.pvd_resolved,
        "context_resolved": acc.context_resolved,
        "unresolved_total": unresolved_total,
        "unresolved_below_threshold": acc.unresolved_below,
        "unresolved_pvd_miss": acc.unresolved_miss,
        "raw_coverage": round(raw_cov, 6),
        "honest_coverage": round(honest_cov, 6),
    }


def threshold_sweep(
    rows: list[dict[str, str]],
    thresholds: list[float],
    *,
    wordlist: frozenset[str],
) -> list[dict[str, Any]]:
    """Sweep confidence thresholds and report coverage vs accuracy vs FNR."""
    sweep: list[dict[str, Any]] = []
    for threshold in thresholds:
        metrics = evaluate_gold(
            rows, threshold=threshold, context_disambiguate=False, wordlist=wordlist
        )
        sweep.append(
            {
                "threshold": threshold,
                "token_accuracy": metrics["token_accuracy"],
                "sentence_exact_match_rate": metrics["sentence_exact_match_rate"],
                "cer": metrics["cer"],
                "wer": metrics["wer"],
                "false_normalization_rate": metrics["false_normalization_rate"],
                "raw_coverage": metrics["coverage"]["raw_coverage"],
                "honest_coverage": metrics["coverage"]["honest_coverage"],
                "total_latin": metrics["coverage"]["total_latin"],
                "english_guarded": metrics["coverage"]["english_guarded"],
                "pvd_resolved": metrics["coverage"]["pvd_resolved"],
                "unresolved_below_threshold": metrics["coverage"][
                    "unresolved_below_threshold"
                ],
                "unresolved_pvd_miss": metrics["coverage"]["unresolved_pvd_miss"],
            }
        )
    return sweep


def percentile(sorted_values: list[float], pct: float) -> float:
    """Linear-interpolated percentile of a non-empty sorted list."""
    if not sorted_values:
        return 0.0
    position = (len(sorted_values) - 1) * pct / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[int(position)]
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


def _summarize_latency(samples: list[float]) -> dict[str, float]:
    ordered = sorted(samples)
    return {
        "mean": round(sum(ordered) / len(ordered), 6),
        "p50": round(percentile(ordered, 50), 6),
        "p95": round(percentile(ordered, 95), 6),
        "p99": round(percentile(ordered, 99), 6),
    }


def measure_latency(
    sentences: list[str],
    *,
    runs: int = 5,
    warmup_sentences: int = 100,
) -> dict[str, Any]:
    """Measure latency percentiles over sentences (default normalize path)."""
    if runs < 1:
        raise ValueError("runs must be >= 1")
    warmup = sentences[: min(warmup_sentences, len(sentences))]
    for sentence in warmup:
        normalize(sentence)
    per_100_ms: list[float] = []
    per_sentence_ms: list[float] = []
    per_run_means: list[float] = []
    batch_times: list[float] = []
    for _ in range(runs):
        run_values: list[float] = []
        batch_start = time.perf_counter()
        for sentence in sentences:
            start = time.perf_counter()
            normalize(sentence)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            value = elapsed_ms * 100.0 / max(len(sentence), 1)
            per_sentence_ms.append(elapsed_ms)
            per_100_ms.append(value)
            run_values.append(value)
        batch_times.append((time.perf_counter() - batch_start) * 1000.0)
        per_run_means.append(round(sum(run_values) / len(run_values), 6))
    return {
        "method": {
            "fixture": "tests/fixtures/benchmark_1000.txt",
            "sentences": len(sentences),
            "mean_sentence_chars": round(sum(len(s) for s in sentences) / len(sentences), 4),
            "warmup_sentences": len(warmup),
            "runs": runs,
            "samples_per_metric": len(per_100_ms),
            "percentile_method": "linear interpolation on sorted pooled per-sentence samples",
            "path": "default unigram normalize() (context_disambiguate=False)",
        },
        "ms_per_100_chars": _summarize_latency(per_100_ms),
        "ms_per_sentence": _summarize_latency(per_sentence_ms),
        "per_run_mean_ms_per_100_chars": per_run_means,
        "batch_mean_ms": round(sum(batch_times) / len(batch_times), 3),
        "batch_runs_ms": [round(item, 3) for item in batch_times],
    }


def _environment() -> dict[str, Any]:
    """Collect runtime environment metadata for the report."""
    processor = platform.processor() or platform.machine() or "unknown"
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "os": platform.system(),
        "os_release": platform.release(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": processor,
        "cpu_count": os.cpu_count(),
    }


def _pvd_info() -> dict[str, Any]:
    """Inspect the shipped PVD metadata and local corpus intake status."""
    package_dir = Path(nepglish_norm.__file__).resolve().parent
    seed_path = package_dir / "data" / "seed_pvd.json"
    raw = json.loads(seed_path.read_text(encoding="utf-8"))
    pvd = VariantDictionary.load(seed_path)
    entries = raw.get("entries", {})
    codes = list(entries.keys()) if isinstance(entries, dict) else []
    confident = 0
    for code in codes:
        candidates = pvd.lookup(code)
        if candidates and candidates[0][1] >= CONFIDENCE_THRESHOLD:
            confident += 1
    source = str(raw.get("source", ""))
    raw_dir = ROOT / "data" / "raw"
    corpus_files: list[str] = []
    if raw_dir.exists():
        corpus_files = sorted(
            item.name
            for item in raw_dir.iterdir()
            if item.is_file() and item.suffix.lower() in {".jsonl", ".tsv", ".txt"}
        )
    return {
        "path": str(seed_path.relative_to(ROOT))
        if seed_path.is_relative_to(ROOT)
        else str(seed_path),
        "version": raw.get("version"),
        "source": source,
        "license": raw.get("license"),
        "is_synthetic": "synthetic" in source.lower(),
        "size": pvd.size(),
        "codes": len(codes),
        "confident_codes": confident,
        "confident_code_coverage": round(confident / len(codes), 6) if codes else 0.0,
        "real_corpus_mode": {
            "data_raw_dir": "data/raw",
            "real_corpus_files_found": corpus_files,
            "note": (
                "No local real corpus files found in data/raw; shipped PVD remains "
                "explicitly SYNTHETIC. Use scripts/build_pvd_from_corpus.py for a "
                "provenance-logged corpus PVD."
                if not corpus_files
                else "Local corpus files found; build a real PVD with "
                "scripts/build_pvd_from_corpus.py and compare before switching."
            ),
        },
    }


def _lookup_path(payload: Any, path: list[str]) -> Any:
    """Return nested value at path or None if absent."""
    current = payload
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def _build_delta(baseline: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """Build v1-vs-v2 metric delta entries for a fixed list of metric paths."""
    metric_paths: list[tuple[str, list[str]]] = [
        ("accuracy.token_accuracy", ["accuracy", "default", "token_accuracy"]),
        (
            "accuracy.sentence_exact_match_rate",
            ["accuracy", "default", "sentence_exact_match_rate"],
        ),
        ("accuracy.cer", ["accuracy", "default", "cer"]),
        ("accuracy.wer", ["accuracy", "default", "wer"]),
        (
            "accuracy.false_normalization_rate",
            ["accuracy", "default", "false_normalization_rate"],
        ),
        ("coverage.total_latin", ["coverage", "gold_eval", "total_latin"]),
        ("coverage.english_guarded", ["coverage", "gold_eval", "english_guarded"]),
        ("coverage.pvd_resolved", ["coverage", "gold_eval", "pvd_resolved"]),
        ("coverage.unresolved_total", ["coverage", "gold_eval", "unresolved_total"]),
        ("coverage.raw_coverage", ["coverage", "gold_eval", "raw_coverage"]),
        ("coverage.honest_coverage", ["coverage", "gold_eval", "honest_coverage"]),
        ("latency.ms_per_100_chars.mean", ["latency", "ms_per_100_chars", "mean"]),
        ("latency.ms_per_100_chars.p50", ["latency", "ms_per_100_chars", "p50"]),
        ("latency.ms_per_100_chars.p95", ["latency", "ms_per_100_chars", "p95"]),
        ("latency.ms_per_100_chars.p99", ["latency", "ms_per_100_chars", "p99"]),
        ("latency.ms_per_sentence.p50", ["latency", "ms_per_sentence", "p50"]),
        ("latency.ms_per_sentence.p95", ["latency", "ms_per_sentence", "p95"]),
        ("latency.ms_per_sentence.p99", ["latency", "ms_per_sentence", "p99"]),
    ]
    delta: dict[str, Any] = {}
    for name, path in metric_paths:
        v1_val = _lookup_path(baseline, path)
        v2_val = _lookup_path(report, path)
        if isinstance(v1_val, (int, float)) and isinstance(v2_val, (int, float)):
            delta[name] = {
                "v1": v1_val,
                "v2": v2_val,
                "delta": round(float(v2_val) - float(v1_val), 6),
            }
    return delta


def build_report(
    *,
    gold_path: Path,
    benchmark_path: Path,
    mixed_50_path: Path,
    wordlist_path: Path,
    thresholds: list[float],
    default_threshold: float,
    latency_runs: int,
    v1_baseline_path: Path | None,
) -> dict[str, Any]:
    """Run all evaluations and return the complete v2 report payload."""
    gold_rows = load_gold(gold_path)
    benchmark_sentences = [
        line.strip()
        for line in benchmark_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not benchmark_sentences:
        raise ValueError(f"{benchmark_path}: benchmark fixture is empty")
    mixed_rows = [
        {"input": line.strip(), "expected": "", "category": "mixed_chat"}
        for line in mixed_50_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    wordlist = load_wordlist(wordlist_path)
    supports_context = _supports_context()

    default_eval = evaluate_gold(
        gold_rows,
        threshold=default_threshold,
        context_disambiguate=False,
        wordlist=wordlist,
    )
    context_eval = (
        evaluate_gold(
            gold_rows,
            threshold=default_threshold,
            context_disambiguate=True,
            wordlist=wordlist,
        )
        if supports_context
        else None
    )
    context_delta: dict[str, Any] | None = None
    if context_eval is not None:
        context_delta = {}
        for key in (
            "token_accuracy",
            "sentence_exact_match_rate",
            "cer",
            "wer",
            "false_normalization_rate",
        ):
            before = float(default_eval[key])
            after = float(context_eval[key])
            context_delta[key] = {
                "default": before,
                "context_on": after,
                "delta": round(after - before, 6),
            }

    gold_coverage = default_eval["coverage"]
    mixed_coverage = _coverage_from_rows(
        mixed_rows, threshold=default_threshold, wordlist=wordlist
    )
    sweep = threshold_sweep(gold_rows, thresholds, wordlist=wordlist)
    latency = measure_latency(benchmark_sentences, runs=latency_runs)

    report: dict[str, Any] = {
        "report_version": "2.0",
        "generated_by": "scripts/benchmark_v2.py",
        "environment": _environment(),
        "inputs": {
            "gold_eval": {
                "path": _display_path(gold_path),
                "rows": len(gold_rows),
                "categories": {
                    category: sum(1 for row in gold_rows if row["category"] == category)
                    for category in CATEGORIES
                },
                "used_to_build_pvd": False,
            },
            "benchmark_sentences": {
                "path": _display_path(benchmark_path),
                "sentences": len(benchmark_sentences),
            },
            "mixed_50": {"path": _display_path(mixed_50_path), "rows": len(mixed_rows)},
            "reference_english_wordlist": {
                "path": _display_path(wordlist_path),
                "words": len(wordlist),
                "sha256": hashlib.sha256(wordlist_path.read_bytes()).hexdigest(),
            },
        },
        "definitions": {
            "eval_tokenizer": EVAL_TOKEN_RE.pattern,
            "token_accuracy": "exact matched evaluation tokens / reference tokens (micro)",
            "sentence_exact_match_rate": "rows with actual == expected / rows",
            "cer": "character Levenshtein distance / reference characters (micro)",
            "wer": "evaluation-token edit distance (S+D+I) / reference tokens (micro)",
            "false_normalization_rate": (
                "reference English tokens (in reference wordlist) missing from actual "
                "Latin token multiset / total reference English tokens"
            ),
            "coverage": (
                "T=Latin tokens, E=English-wordlist guarded, R=PVD resolved >= threshold, "
                "U=unresolved split below_threshold/pvd_miss; raw=R/T; honest=R/(T-E)"
            ),
            "latency": "per-sentence perf_counter timing; pooled percentiles over runs",
        },
        "accuracy": {
            "default": default_eval,
            "context_on": context_eval,
            "context_delta": context_delta,
        },
        "coverage": {
            "gold_eval": gold_coverage,
            "v1_mixed_50": mixed_coverage,
        },
        "threshold_sweep": sweep,
        "latency": latency,
        "pvd": _pvd_info(),
        "wordlist": {
            "reference_path": _display_path(wordlist_path),
            "reference_words": len(wordlist),
        },
    }

    baseline: dict[str, Any] | None = None
    if v1_baseline_path is not None and v1_baseline_path.exists():
        loaded = json.loads(v1_baseline_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            baseline = loaded
    report["v1_baseline"] = baseline
    report["delta_v1_v2"] = _build_delta(baseline, report) if baseline else None
    return report


def _parse_thresholds(value: str) -> list[float]:
    """Parse comma-separated thresholds."""
    try:
        parsed = [float(item.strip()) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise ValueError(f"invalid --thresholds value: {value!r}") from exc
    if not parsed:
        raise ValueError("--thresholds must contain at least one value")
    return parsed


def main(argv: list[str] | None = None) -> int:
    """Run the v2 benchmark CLI and return a process exit code."""
    parser = argparse.ArgumentParser(
        prog="benchmark_v2.py",
        description="Accuracy + coverage + threshold sweep + latency benchmark (v2).",
    )
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--benchmark-sentences", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--mixed-50", type=Path, default=DEFAULT_MIXED_50)
    parser.add_argument("--reference-wordlist", type=Path, default=DEFAULT_WORDLIST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--thresholds",
        default=",".join(f"{value:.2f}" for value in DEFAULT_THRESHOLDS),
    )
    parser.add_argument("--default-threshold", type=float, default=CONFIDENCE_THRESHOLD)
    parser.add_argument("--latency-runs", type=int, default=5)
    parser.add_argument("--v1-baseline", type=Path, default=DEFAULT_V1_BASELINE)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    try:
        if args.latency_runs < 1:
            raise ValueError("--latency-runs must be >= 1")
        thresholds = _parse_thresholds(str(args.thresholds))
        report = build_report(
            gold_path=Path(args.gold),
            benchmark_path=Path(args.benchmark_sentences),
            mixed_50_path=Path(args.mixed_50),
            wordlist_path=Path(args.reference_wordlist),
            thresholds=thresholds,
            default_threshold=float(args.default_threshold),
            latency_runs=int(args.latency_runs),
            v1_baseline_path=Path(args.v1_baseline),
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    default_metrics = report["accuracy"]["default"]
    coverage = report["coverage"]["gold_eval"]
    latency_100 = report["latency"]["ms_per_100_chars"]
    sys.stdout.write(
        f"Wrote {out_path}\n"
        f"accuracy(default): token_acc={default_metrics['token_accuracy']:.4f} "
        f"sentence_em={default_metrics['sentence_exact_match_rate']:.4f} "
        f"cer={default_metrics['cer']:.4f} wer={default_metrics['wer']:.4f} "
        f"fnr={default_metrics['false_normalization_rate']:.4f}\n"
        f"coverage(gold): T={coverage['total_latin']} E={coverage['english_guarded']} "
        f"R={coverage['pvd_resolved']} U={coverage['unresolved_total']} "
        f"raw={coverage['raw_coverage']:.4f} honest={coverage['honest_coverage']:.4f}\n"
        f"latency: mean={latency_100['mean']:.4f} p50={latency_100['p50']:.4f} "
        f"p95={latency_100['p95']:.4f} p99={latency_100['p99']:.4f} ms/100chars\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
