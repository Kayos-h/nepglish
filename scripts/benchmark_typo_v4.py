"""Separate D41 typo-tolerant delta benchmark for Output 1 (v0.4.0 UI layer).

Compares ``inspect_text(..., typo_recovery=False)`` against
``inspect_text(..., typo_recovery=True)`` on the existing frozen evaluation
fixtures plus a small explicitly-labeled synthetic probe set. Writes
``benchmarks/v4_typo_report.json`` and never writes or modifies
``benchmarks/v4_report.json`` (whose SHA-256 is recorded for reference).

Output-2 translation is forced into deterministic gloss mode for this
benchmark so only the Stage-1 Output-1 layer is measured and no local GPU model
is loaded. This is a diagnostic delta report, not a replacement for the frozen
v4 benchmark and not additional corpus data.

Usage::

    python scripts/benchmark_typo_v4.py
    python scripts/benchmark_typo_v4.py --out benchmarks/v4_typo_report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nepglish_norm  # noqa: E402
from nepglish_norm.inspector import inspect_text  # noqa: E402
from nepglish_norm.local_translator import MODEL_DIR_ENV  # noqa: E402
from nepglish_norm.normalize import normalize  # noqa: E402
from nepglish_norm.tokenizer import tokenize  # noqa: E402
from nepglish_norm.typo_correction import TypoCorrection, correct_typo  # noqa: E402
from scripts import benchmark_v2 as v2  # noqa: E402
from scripts import benchmark_v3 as v3  # noqa: E402

DEFAULT_GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
DEFAULT_HELDOUT_REAL = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
DEFAULT_BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
DEFAULT_WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
DEFAULT_BASE_REPORT = ROOT / "benchmarks" / "v4_report.json"
DEFAULT_OUT = ROOT / "benchmarks" / "v4_typo_report.json"

# Explicitly synthetic diagnostic probes for D41 (not corpus data). Expected
# Output-1 strings are the deterministic results after intended typo recovery
# (or unchanged baseline behavior for safety/negative probes).
TYPO_PROBES: tuple[dict[str, str], ...] = (
    {
        "probe_id": "english_transposition",
        "category": "typo_probe",
        "input": "mero transcation check gara",
        "expected": "मेरो transaction check गर",
        "purpose": "transcation -> transaction (ED-1 transposition)",
    },
    {
        "probe_id": "english_insertion_balance",
        "category": "typo_probe",
        "input": "mero account ko balnce kati cha",
        "expected": "मेरो account को balance कति छ",
        "purpose": "balnce -> balance (ED-1 insertion)",
    },
    {
        "probe_id": "english_insertion_account",
        "category": "typo_probe",
        "input": "usko accout ma paisa xaina",
        "expected": "उसको account ma पैसा छैन",
        "purpose": "accout -> account (ED-1 insertion)",
    },
    {
        "probe_id": "english_with_colloquial",
        "category": "typo_probe",
        "input": "maile transcation gareko tiye",
        "expected": "मैले transaction गरेको थिएँ",
        "purpose": "typo recovery composes with colloquial cues",
    },
    {
        "probe_id": "romanized_nepali_unique",
        "category": "typo_probe",
        "input": "maile garekoo",
        "expected": "मैले गरेको",
        "purpose": "garekoo -> gareko (unique ED-1 surface-lexicon match)",
    },
    {
        "probe_id": "three_typos_one_sentence",
        "category": "typo_probe",
        "input": "transcation balnce accout",
        "expected": "transaction balance account",
        "purpose": "all three required English typo examples recover together",
    },
    {
        "probe_id": "short_words_protected",
        "category": "typo_probe",
        "input": "ma xa ka ko ni ta",
        "expected": "ma छ का को नि त",
        "purpose": "short Nepali words are never falsely corrected",
    },
    {
        "probe_id": "ambiguous_tie_untouched",
        "category": "typo_probe",
        "input": "mero acount check gara",
        "expected": "मेरो acount check गर",
        "purpose": "ambiguous ED-1 English tie (account/amount) stays untouched",
    },
)

SAMPLED_SLICES = ("gold", "labeled_real_subset", "noop_subset", "typo_probes")


@dataclass(frozen=True)
class _RuleProxy:
    """Minimal replacement-like object exposing the rule for v3 accumulators."""

    rule: str


def _sha256(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display(path: Path) -> str:
    """Return a repo-relative POSIX path when possible."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _environment() -> dict[str, Any]:
    """Return reproducibility environment metadata."""
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "os": platform.system(),
        "os_release": platform.release(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_count": os.cpu_count(),
    }


@contextmanager
def _without_local_translator() -> Iterator[None]:
    """Force gloss fallback while measuring Output 1 (no GPU model load)."""
    previous = os.environ.get(MODEL_DIR_ENV)
    os.environ[MODEL_DIR_ENV] = str(ROOT / "models" / "__disabled_for_o1_benchmark__")
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(MODEL_DIR_ENV, None)
        else:
            os.environ[MODEL_DIR_ENV] = previous


def _coverage_rule(rule: str) -> str:
    """Map inspection token rules onto the v3 benchmark coverage rule names."""
    if rule in {"surface_lexicon", "colloquial_surface", "colloquial_phrase", "pvd"}:
        return "pvd"
    if rule == "numeric_suffix":
        return "english_wordlist"
    if rule in {
        "context",
        "corpus_context",
        "english_wordlist",
        "below_threshold",
        "pvd_miss",
    }:
        return rule
    return "pvd_miss"


def _evaluate_rows(
    rows: list[dict[str, Any]],
    *,
    typo_recovery: bool,
    wordlist: frozenset[str],
) -> dict[str, Any]:
    """Evaluate one typo setting over rows with any expected outputs."""
    overall = v3._Acc()
    by_category: dict[str, v3._Acc] = {}
    corrections_total = 0
    rows_changed = 0
    for row in rows:
        category = str(row["category"])
        data = inspect_text(str(row["input"]), typo_recovery=typo_recovery)
        corrections = data["typo_corrections"]
        corrections_total += len(corrections)
        if corrections:
            rows_changed += 1
        proxies = [
            _RuleProxy(_coverage_rule(str(token["rule"])))
            for token in data["tokens"]
            if token["script"] == "latin"
        ]
        all_latin = category in {"english_heavy", "real_english_heavy"}
        kwargs = {
            "expected": row.get("expected"),
            "raw_input": str(row["input"]),
            "actual": str(data["output"]),
            "replacements": proxies,
            "unresolved": data["unresolved"],
            "wordlist": wordlist,
            "all_latin_english": all_latin,
        }
        v3._accumulate_row(overall, **kwargs)
        acc = by_category.setdefault(category, v3._Acc())
        v3._accumulate_row(acc, **kwargs)
    payload = v3._finalize(overall)
    payload["by_category"] = {
        category: v3._finalize(by_category[category]) for category in sorted(by_category)
    }
    payload["typo_corrections_applied"] = corrections_total
    payload["rows_with_typo_corrections"] = rows_changed
    return payload


def _typo_corrected_text(text: str) -> tuple[str, list[TypoCorrection]]:
    """Apply the deterministic typo layer to a raw text while preserving spacing."""
    tokens = tokenize(text)
    if not tokens:
        return text, []
    pieces: list[str] = []
    cursor = 0
    corrections: list[TypoCorrection] = []
    for token in tokens:
        pieces.append(text[cursor : token.start])
        cursor = token.end
        correction: TypoCorrection | None = None
        if token.script == "latin":
            correction = correct_typo(token.text)
        if correction is not None:
            pieces.append(correction.corrected)
            corrections.append(correction)
        else:
            pieces.append(token.text)
    pieces.append(text[cursor:])
    return "".join(pieces), corrections


def _evaluate_core_rows(
    rows: list[dict[str, Any]],
    *,
    typo_recovery: bool,
    wordlist: frozenset[str],
) -> dict[str, Any]:
    """Evaluate core v4 normalize() with or without the typo pre-pass."""
    overall = v3._Acc()
    by_category: dict[str, v3._Acc] = {}
    corrections_total = 0
    rows_changed = 0
    for row in rows:
        category = str(row["category"])
        raw_input = str(row["input"])
        if typo_recovery:
            corrected_text, corrections = _typo_corrected_text(raw_input)
        else:
            corrected_text, corrections = raw_input, []
        corrections_total += len(corrections)
        if corrections:
            rows_changed += 1
        result = normalize(corrected_text)
        all_latin = category in {"english_heavy", "real_english_heavy"}
        kwargs = {
            "expected": row.get("expected"),
            "raw_input": raw_input,
            "actual": result.text,
            "replacements": result.replacements,
            "unresolved": result.unresolved,
            "wordlist": wordlist,
            "all_latin_english": all_latin,
        }
        v3._accumulate_row(overall, **kwargs)  # type: ignore[arg-type]
        acc = by_category.setdefault(category, v3._Acc())
        v3._accumulate_row(acc, **kwargs)  # type: ignore[arg-type]
    payload = v3._finalize(overall)
    payload["by_category"] = {
        category: v3._finalize(by_category[category]) for category in sorted(by_category)
    }
    payload["typo_corrections_applied"] = corrections_total
    payload["rows_with_typo_corrections"] = rows_changed
    return payload


def _probe_details() -> list[dict[str, Any]]:
    """Return per-probe baseline vs typo-tolerant Output-1 details."""
    details: list[dict[str, Any]] = []
    for probe in TYPO_PROBES:
        row: dict[str, Any] = {
            "probe_id": probe["probe_id"],
            "input": probe["input"],
            "expected": probe["expected"],
            "purpose": probe["purpose"],
        }
        for label, enabled in (("baseline", False), ("typo_tolerant", True)):
            data = inspect_text(probe["input"], typo_recovery=enabled)
            row[label] = {
                "output": data["output"],
                "exact_match": data["output"] == probe["expected"],
                "typo_corrections": data["typo_corrections"],
                "unresolved": data["unresolved"],
            }
        details.append(row)
    return details


def _measure_typo_latency(
    sentences: list[str],
    *,
    runs: int,
) -> dict[str, Any]:
    """Measure the typo-correction layer alone in ms/100 chars."""
    if runs < 1:
        raise ValueError("latency_runs must be >= 1")
    warmed = sentences[: min(100, len(sentences))]
    for sentence in warmed:
        for token in tokenize(sentence):
            if token.script == "latin":
                correct_typo(token.text)
    per_100: list[float] = []
    for _ in range(runs):
        for sentence in sentences:
            latin_tokens = [
                token.text for token in tokenize(sentence) if token.script == "latin"
            ]
            started = time.perf_counter()
            for token_text in latin_tokens:
                correct_typo(token_text)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            per_100.append(elapsed_ms * 100.0 / max(len(sentence), 1))
    summary = v2._summarize_latency(per_100)
    return {
        "method": {
            "fixture": "tests/fixtures/benchmark_1000.txt",
            "sentences": len(sentences),
            "warmup_sentences": len(warmed),
            "runs": runs,
            "measured": (
                "correct_typo() over Latin tokens only "
                "(length-bucketed single-delete index)"
            ),
        },
        "ms_per_100_chars": summary,
        "under_2ms_per_100_chars": summary["mean"] < 2.0,
    }


def _safety_checks() -> dict[str, Any]:
    """Run targeted negative safety checks against the real shipped indexes."""
    short_enabled = inspect_text("ma xa ka ko ni ta", typo_recovery=True)
    short_disabled = inspect_text("ma xa ka ko ni ta", typo_recovery=False)
    tie_enabled = inspect_text("mero acount check gara", typo_recovery=True)
    tie_disabled = inspect_text("mero acount check gara", typo_recovery=False)
    return {
        "short_words_no_corrections": short_enabled["typo_corrections"] == [],
        "short_words_output_unchanged": short_enabled["output"] == short_disabled["output"],
        "ambiguous_tie_no_corrections": tie_enabled["typo_corrections"] == [],
        "ambiguous_tie_output_unchanged": tie_enabled["output"] == tie_disabled["output"],
        "exact_surface_protected": all(
            correct_typo(token) is None for token in ("garek", "xain", "gareko", "khata")
        ),
        "exact_english_protected": all(
            correct_typo(token) is None for token in ("account", "balance", "transaction")
        ),
    }


def _load_base_report_summary(path: Path) -> dict[str, Any]:
    """Read a few reference metrics from the untouched v4 report, if present."""
    if not path.exists():
        return {"path": _display(path), "available": False, "sha256": None}
    payload = json.loads(path.read_text(encoding="utf-8"))
    variants = payload.get("variants", {}) if isinstance(payload, dict) else {}
    v4_default = variants.get("v4_default", {}) if isinstance(variants, dict) else {}
    gold = v4_default.get("gold", {}) if isinstance(v4_default, dict) else {}
    labeled = (
        v4_default.get("labeled_real_subset", {}) if isinstance(v4_default, dict) else {}
    )
    return {
        "path": _display(path),
        "available": True,
        "sha256": _sha256(path),
        "modified_by_this_script": False,
        "v4_default_gold_token_accuracy": gold.get("token_accuracy"),
        "v4_default_gold_sentence_exact_match_rate": gold.get(
            "sentence_exact_match_rate"
        ),
        "v4_default_gold_fnr": gold.get("false_normalization_rate"),
        "v4_default_labeled_real_token_accuracy": labeled.get("token_accuracy"),
        "v4_default_labeled_real_sentence_exact_match_rate": labeled.get(
            "sentence_exact_match_rate"
        ),
        "v4_default_labeled_real_fnr": labeled.get("false_normalization_rate"),
    }


def _delta_entry(
    baseline: dict[str, Any],
    typo_tolerant: dict[str, Any],
) -> dict[str, Any]:
    """Compute rounded metric deltas between baseline and typo-tolerant output."""
    def _metric(payload: dict[str, Any], key: str) -> float | None:
        value = payload.get(key)
        return float(value) if isinstance(value, (int, float)) else None

    def _diff(before: float | None, after: float | None) -> float | None:
        if before is None or after is None:
            return None
        return round(after - before, 6)

    base_acc = _metric(baseline, "token_accuracy")
    typo_acc = _metric(typo_tolerant, "token_accuracy")
    base_em = _metric(baseline, "sentence_exact_match_rate")
    typo_em = _metric(typo_tolerant, "sentence_exact_match_rate")
    base_fnr = float(baseline["false_normalization_rate"])
    typo_fnr = float(typo_tolerant["false_normalization_rate"])
    return {
        "baseline_fnr": base_fnr,
        "typo_fnr": typo_fnr,
        "fnr_delta": round(typo_fnr - base_fnr, 6),
        "baseline_token_accuracy": base_acc,
        "typo_token_accuracy": typo_acc,
        "token_accuracy_delta": _diff(base_acc, typo_acc),
        "baseline_sentence_exact_match_rate": base_em,
        "typo_sentence_exact_match_rate": typo_em,
        "sentence_exact_match_delta": _diff(base_em, typo_em),
        "typo_corrections_applied": typo_tolerant["typo_corrections_applied"],
        "rows_with_typo_corrections": typo_tolerant["rows_with_typo_corrections"],
    }


def build_report(
    *,
    gold_path: Path = DEFAULT_GOLD,
    heldout_path: Path = DEFAULT_HELDOUT_REAL,
    benchmark_path: Path = DEFAULT_BENCHMARK,
    wordlist_path: Path = DEFAULT_WORDLIST,
    base_report_path: Path = DEFAULT_BASE_REPORT,
    latency_runs: int = 3,
) -> dict[str, Any]:
    """Build the separate typo-tolerant delta report payload."""
    if latency_runs < 1:
        raise ValueError("latency_runs must be >= 1")
    gold_rows: list[dict[str, Any]] = [dict(row) for row in v2.load_gold(gold_path)]
    heldout_rows = v3.load_heldout_real(heldout_path)
    labeled_rows: list[dict[str, Any]] = [
        dict(row) for row in heldout_rows if row["category"] in v3.REAL_LABELED_CATEGORIES
    ]
    noop_rows: list[dict[str, Any]] = [
        dict(row) for row in heldout_rows if row["category"] in v3.REAL_NOOP_CATEGORIES
    ]
    probe_rows: list[dict[str, Any]] = [dict(probe) for probe in TYPO_PROBES]
    sentences = [
        line.strip()
        for line in benchmark_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not sentences:
        raise ValueError(f"{benchmark_path}: benchmark fixture is empty")
    wordlist = v2.load_wordlist(wordlist_path)

    slices: dict[str, list[dict[str, Any]]] = {
        "gold": gold_rows,
        "labeled_real_subset": labeled_rows,
        "noop_subset": noop_rows,
        "typo_probes": probe_rows,
    }
    with _without_local_translator():
        baseline = {
            name: _evaluate_rows(rows, typo_recovery=False, wordlist=wordlist)
            for name, rows in slices.items()
        }
        typo_tolerant = {
            name: _evaluate_rows(rows, typo_recovery=True, wordlist=wordlist)
            for name, rows in slices.items()
        }
        probe_details = _probe_details()
        safety = _safety_checks()

    core_baseline = {
        name: _evaluate_core_rows(slices[name], typo_recovery=False, wordlist=wordlist)
        for name in ("gold", "labeled_real_subset", "noop_subset")
    }
    core_typo = {
        name: _evaluate_core_rows(slices[name], typo_recovery=True, wordlist=wordlist)
        for name in ("gold", "labeled_real_subset", "noop_subset")
    }
    core_delta = {
        name: _delta_entry(core_baseline[name], core_typo[name])
        for name in ("gold", "labeled_real_subset", "noop_subset")
    }
    base_summary = _load_base_report_summary(base_report_path)
    frozen_checks = {
        "gold_token_accuracy": (
            core_baseline["gold"].get("token_accuracy")
            == base_summary.get("v4_default_gold_token_accuracy")
        ),
        "gold_sentence_exact_match_rate": (
            core_baseline["gold"].get("sentence_exact_match_rate")
            == base_summary.get("v4_default_gold_sentence_exact_match_rate")
        ),
        "gold_fnr": (
            core_baseline["gold"]["false_normalization_rate"]
            == base_summary.get("v4_default_gold_fnr")
        ),
        "labeled_real_token_accuracy": (
            core_baseline["labeled_real_subset"].get("token_accuracy")
            == base_summary.get("v4_default_labeled_real_token_accuracy")
        ),
        "labeled_real_sentence_exact_match_rate": (
            core_baseline["labeled_real_subset"].get("sentence_exact_match_rate")
            == base_summary.get("v4_default_labeled_real_sentence_exact_match_rate")
        ),
        "labeled_real_fnr": (
            core_baseline["labeled_real_subset"]["false_normalization_rate"]
            == base_summary.get("v4_default_labeled_real_fnr")
        ),
    }
    core_v4 = {
        "basis": "core normalize() v4 default with typo pre-pass (isolates typo layer)",
        "baseline": core_baseline,
        "typo_tolerant": core_typo,
        "delta": core_delta,
        "matches_frozen_v4_report_baseline": frozen_checks,
        "all_match_frozen_v4_report_baseline": all(frozen_checks.values()),
        "typo_fnr_remains_zero": all(
            core_typo[name]["false_normalization_rate"] == 0.0
            for name in ("gold", "labeled_real_subset", "noop_subset")
        ),
    }

    delta = {
        name: _delta_entry(baseline[name], typo_tolerant[name])
        for name in SAMPLED_SLICES
    }
    probe_improved = sum(
        1
        for row in probe_details
        if not row["baseline"]["exact_match"] and row["typo_tolerant"]["exact_match"]
    )
    probe_unchanged = sum(
        1
        for row in probe_details
        if row["baseline"]["output"] == row["typo_tolerant"]["output"]
    )
    fnr_remains_zero = all(
        typo_tolerant[name]["false_normalization_rate"] == 0.0 for name in SAMPLED_SLICES
    ) and all(
        core_typo[name]["false_normalization_rate"] == 0.0
        for name in ("gold", "labeled_real_subset", "noop_subset")
    )

    return {
        "report_version": "4.0-typo-delta",
        "package_version": nepglish_norm.__version__,
        "generated_by": "scripts/benchmark_typo_v4.py",
        "purpose": (
            "Separate D41 typo-tolerant Output-1 delta report. Compares the UI "
            "inspection layer with typo_recovery=false vs true on frozen fixtures "
            "and explicit synthetic probes. Never writes or modifies "
            "benchmarks/v4_report.json."
        ),
        "environment": _environment(),
        "inputs": {
            "gold_eval": {
                "path": _display(gold_path),
                "rows": len(gold_rows),
                "sha256": _sha256(gold_path),
            },
            "heldout_real": {
                "path": _display(heldout_path),
                "rows": len(heldout_rows),
                "labeled_real_subset_rows": len(labeled_rows),
                "noop_subset_rows": len(noop_rows),
                "sha256": _sha256(heldout_path),
            },
            "benchmark_sentences": {
                "path": _display(benchmark_path),
                "sentences": len(sentences),
                "sha256": _sha256(benchmark_path),
            },
            "reference_english_wordlist": {
                "path": _display(wordlist_path),
                "words": len(wordlist),
                "sha256": _sha256(wordlist_path),
            },
            "typo_probes": {
                "origin": "synthetic diagnostic probes (not corpus data)",
                "rows": len(TYPO_PROBES),
            },
        },
        "definitions": {
            "baseline": "inspect_text(..., typo_recovery=False) Output 1 (other UI cues unchanged)",
            "typo_tolerant": "inspect_text(..., typo_recovery=True) Output 1",
            "core_v4": (
                "core normalize() v4 default with the same typo pre-pass; its baseline must "
                "reproduce the frozen v4 report metrics exactly"
            ),
            "false_normalization_rate": (
                "reference English tokens missing from actual Latin multiset / total reference "
                "English tokens (same definition as v3/v4)"
            ),
            "typo_recovery": (
                "deterministic bounded Damerau-Levenshtein-1 recovery; English min length 5 "
                "in english_wordlist.txt, Romanized Nepali min length 5 in "
                "surface_lexicon_v4.json; exact matches and ambiguous ties untouched"
            ),
        },
        "typo_layer": {
            "engine": "deterministic_damerau_levenshtein_1",
            "min_length": 5,
            "english_source": _display(
                ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
            ),
            "romanized_source": _display(
                ROOT / "nepglish_norm" / "data" / "surface_lexicon_v4.json"
            ),
            "ambiguous_ties": "left untouched (unique transposition tie-break over substitution)",
            "output2_translation": "gloss fallback forced for measurement; Output 1 only",
        },
        "base_v4_report": base_summary,
        "baseline": baseline,
        "typo_tolerant": typo_tolerant,
        "delta": delta,
        "core_v4": core_v4,
        "probes": probe_details,
        "probe_summary": {
            "total": len(probe_details),
            "improved_exact_match": probe_improved,
            "unchanged_output": probe_unchanged,
        },
        "latency_typo_layer": _measure_typo_latency(sentences, runs=latency_runs),
        "safety_checks": safety,
        "fnr_remains_zero": fnr_remains_zero,
        "notes": [
            "benchmarks/v4_report.json is read-only for this script; its SHA-256 is recorded.",
            "Synthetic probes are diagnostic fixtures, not human-labeled corpus data.",
            "Core normalize() defaults, PVD/assets, and v4 benchmark fixtures are unchanged.",
        ],
    }


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="benchmark_typo_v4.py",
        description="Build the separate D41 typo-tolerant Output-1 delta report.",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--heldout", type=Path, default=DEFAULT_HELDOUT_REAL)
    parser.add_argument("--benchmark", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--wordlist", type=Path, default=DEFAULT_WORDLIST)
    parser.add_argument("--base-report", type=Path, default=DEFAULT_BASE_REPORT)
    parser.add_argument("--latency-runs", type=int, default=3)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Build and write the report atomically, returning a process exit code."""
    args = _build_parser().parse_args(argv)
    out_path: Path = args.out
    report = build_report(
        gold_path=args.gold,
        heldout_path=args.heldout,
        benchmark_path=args.benchmark,
        wordlist_path=args.wordlist,
        base_report_path=args.base_report,
        latency_runs=args.latency_runs,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    temp_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temp_path.replace(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
