"""v0.4.0 benchmark: surface lexicon + calibrated PVD + expanded guard vs legacy.

Runs the same evaluation harness as v2/v3 (gold fixture ``gold_eval_v2.jsonl``,
mixed-50 coverage, 1000-sentence latency fixture, frozen real labeled held-out
subset) across nine variants: the five legacy v3 configurations (pinned to the
synthetic seed / corpus v3 PVD with surface lexicon off) and four v4
configurations (v4 default, curated context, corpus context, both).

Writes ``benchmarks/v4_report.json`` (separate from frozen v1/v2/v3 reports).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nepglish_norm  # noqa: E402
from nepglish_norm import normalize  # noqa: E402
from nepglish_norm.bigram_context import load_bigram_model  # noqa: E402
from nepglish_norm.normalize import CONFIDENCE_THRESHOLD, DEFAULT_PVD_PATH  # noqa: E402
from nepglish_norm.surface_lexicon import DEFAULT_SURFACE_PATH, load_surface_lexicon  # noqa: E402
from nepglish_norm.variant_dictionary import VariantDictionary  # noqa: E402
from scripts import benchmark_v2 as v2  # noqa: E402
from scripts import benchmark_v3 as v3  # noqa: E402

DEFAULT_GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
DEFAULT_BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
DEFAULT_MIXED_50 = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
DEFAULT_HELDOUT_REAL = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
DEFAULT_WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
DEFAULT_SEED_PVD = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"
DEFAULT_CORPUS_V3_PVD = ROOT / "data" / "pvd_corpus_v3.json"
DEFAULT_ADDITIONS_V4 = ROOT / "data" / "wordlist_additions_v4.tsv"
DEFAULT_SPEECH_REPORT = ROOT / "benchmarks" / "speech_v4.json"
DEFAULT_V3_REPORT = ROOT / "benchmarks" / "v3_report.json"
DEFAULT_OUT = ROOT / "benchmarks" / "v4_report.json"
DEFAULT_THRESHOLDS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]


@dataclass(frozen=True)
class VariantSpecV4:
    name: str
    pvd_key: str  # "seed", "corpus_v3", or "v4_default"
    surface: bool
    curated_context: bool
    corpus_context: bool
    description: str


VARIANTS_V4: tuple[VariantSpecV4, ...] = (
    VariantSpecV4(
        "seed_legacy_default",
        "seed",
        False,
        False,
        False,
        "legacy v3 default: synthetic seed PVD, surface lexicon off, context off",
    ),
    VariantSpecV4(
        "seed_legacy_curated",
        "seed",
        False,
        True,
        False,
        "legacy seed PVD + curated context",
    ),
    VariantSpecV4(
        "seed_legacy_corpus_context",
        "seed",
        False,
        False,
        True,
        "legacy seed PVD + corpus context",
    ),
    VariantSpecV4(
        "corpus_v3_legacy_default",
        "corpus_v3",
        False,
        False,
        False,
        "legacy corpus PVD v3 default",
    ),
    VariantSpecV4(
        "corpus_v3_legacy_corpus_context",
        "corpus_v3",
        False,
        False,
        True,
        "legacy corpus PVD v3 + corpus context",
    ),
    VariantSpecV4(
        "v4_default",
        "v4_default",
        True,
        False,
        False,
        "v4 default: exact-spelling surface lexicon + calibrated corpus PVD v4 "
        "fallback, context off",
    ),
    VariantSpecV4(
        "v4_curated_context",
        "v4_default",
        True,
        True,
        False,
        "v4 default + curated context tie-breaker",
    ),
    VariantSpecV4(
        "v4_corpus_context",
        "v4_default",
        True,
        False,
        True,
        "v4 default + corpus bigram/surface context scorer",
    ),
    VariantSpecV4(
        "v4_both_context",
        "v4_default",
        True,
        True,
        True,
        "v4 default + curated context + corpus context",
    ),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _environment() -> dict[str, Any]:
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


def _run_custom(
    rows: list[dict[str, Any]],
    *,
    spec: VariantSpecV4,
    threshold: float,
    wordlist: frozenset[str],
    pvds: dict[str, VariantDictionary],
) -> dict[str, Any]:
    overall = v3._Acc()
    by_category: dict[str, v3._Acc] = {}
    pvd = pvds.get(spec.pvd_key) if spec.pvd_key != "v4_default" else None
    for row in rows:
        category = str(row["category"])
        result = normalize(
            str(row["input"]),
            pvd=pvd,
            confidence_threshold=threshold,
            context_disambiguate=spec.curated_context,
            corpus_context=spec.corpus_context,
            use_surface_lexicon=spec.surface,
        )
        all_latin = category in {"english_heavy", "real_english_heavy"}
        overall_kwargs = {
            "expected": row.get("expected"),
            "raw_input": str(row["input"]),
            "actual": result.text,
            "replacements": result.replacements,
            "unresolved": result.unresolved,
            "wordlist": wordlist,
            "all_latin_english": all_latin,
        }
        v3._accumulate_row(overall, **overall_kwargs)  # type: ignore[arg-type]
        acc = by_category.setdefault(category, v3._Acc())
        v3._accumulate_row(acc, **overall_kwargs)  # type: ignore[arg-type]
    payload = v3._finalize(overall)
    payload["by_category"] = {
        category: v3._finalize(by_category[category]) for category in sorted(by_category)
    }
    return payload


def _run_subset(
    rows: list[dict[str, Any]],
    *,
    threshold: float,
    wordlist: frozenset[str],
    pvds: dict[str, VariantDictionary],
) -> dict[str, dict[str, Any]]:
    return {
        spec.name: _run_custom(
            rows, spec=spec, threshold=threshold, wordlist=wordlist, pvds=pvds
        )
        for spec in VARIANTS_V4
    }


def _threshold_sweep(
    gold_rows: list[dict[str, Any]],
    real_rows: list[dict[str, Any]],
    thresholds: list[float],
    *,
    wordlist: frozenset[str],
    pvds: dict[str, VariantDictionary],
) -> list[dict[str, Any]]:
    spec = next(item for item in VARIANTS_V4 if item.name == "v4_default")
    sweep: list[dict[str, Any]] = []
    for threshold in thresholds:
        gold_metrics = _run_custom(
            gold_rows, spec=spec, threshold=threshold, wordlist=wordlist, pvds=pvds
        )
        real_metrics = _run_custom(
            real_rows, spec=spec, threshold=threshold, wordlist=wordlist, pvds=pvds
        )
        sweep.append(
            {
                "threshold": threshold,
                "gold_token_accuracy": gold_metrics["token_accuracy"],
                "gold_sentence_em": gold_metrics["sentence_exact_match_rate"],
                "gold_cer": gold_metrics["cer"],
                "gold_wer": gold_metrics["wer"],
                "gold_fnr": gold_metrics["false_normalization_rate"],
                "gold_honest_coverage": gold_metrics["coverage"]["honest_coverage"],
                "gold_unresolved": gold_metrics["coverage"]["unresolved_total"],
                "real_token_accuracy": real_metrics["token_accuracy"],
                "real_sentence_em": real_metrics["sentence_exact_match_rate"],
                "real_cer": real_metrics["cer"],
                "real_wer": real_metrics["wer"],
                "real_fnr": real_metrics["false_normalization_rate"],
                "real_honest_coverage": real_metrics["coverage"]["honest_coverage"],
                "real_unresolved": real_metrics["coverage"]["unresolved_total"],
            }
        )
    return sweep


def _measure_latency(
    sentences: list[str],
    *,
    spec: VariantSpecV4,
    runs: int,
    pvds: dict[str, VariantDictionary],
) -> dict[str, Any]:
    pvd = pvds.get(spec.pvd_key) if spec.pvd_key != "v4_default" else None
    warmup = sentences[: min(100, len(sentences))]
    for sentence in warmup:
        normalize(
            sentence,
            pvd=pvd,
            context_disambiguate=spec.curated_context,
            corpus_context=spec.corpus_context,
            use_surface_lexicon=spec.surface,
        )
    per_100: list[float] = []
    per_sent: list[float] = []
    batch: list[float] = []
    for _ in range(runs):
        start_batch = time.perf_counter()
        for sentence in sentences:
            start = time.perf_counter()
            normalize(
                sentence,
                pvd=pvd,
                context_disambiguate=spec.curated_context,
                corpus_context=spec.corpus_context,
                use_surface_lexicon=spec.surface,
            )
            elapsed = (time.perf_counter() - start) * 1000.0
            per_100.append(elapsed * 100.0 / max(len(sentence), 1))
            per_sent.append(elapsed)
        batch.append((time.perf_counter() - start_batch) * 1000.0)
    return {
        "variant": spec.name,
        "ms_per_100_chars": v2._summarize_latency(per_100),
        "ms_per_sentence": v2._summarize_latency(per_sent),
        "batch_mean_ms": round(sum(batch) / len(batch), 3),
    }


def _pvd_stats(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("entries", {})
    codes = list(entries) if isinstance(entries, dict) else []
    pvd = VariantDictionary.load(path)
    entries_count = 0
    confident = 0
    singleton_codes = 0
    confident_singletons = 0
    for code in codes:
        items = entries.get(code, [])
        if isinstance(items, list):
            entries_count += len(items)
            if len(items) == 1:
                singleton_codes += 1
        candidates = pvd.lookup(code)
        if candidates and candidates[0][1] >= CONFIDENCE_THRESHOLD:
            confident += 1
            if isinstance(items, list) and len(items) == 1:
                confident_singletons += 1
    return {
        "path": v3._display(path),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
        "version": raw.get("version"),
        "source": raw.get("source"),
        "license": raw.get("license"),
        "codes": len(codes),
        "entries": entries_count,
        "confident_codes": confident,
        "singleton_codes": singleton_codes,
        "confident_singletons": confident_singletons,
        "confident_codes_excluding_singletons": confident - confident_singletons,
        "confident_code_coverage": round(confident / len(codes), 6) if codes else 0.0,
        "confident_code_coverage_excluding_singletons": round(
            (confident - confident_singletons) / len(codes), 6
        )
        if codes
        else 0.0,
    }


def build_report(
    *,
    gold_path: Path,
    benchmark_path: Path,
    mixed_50_path: Path,
    heldout_path: Path,
    wordlist_path: Path,
    seed_pvd_path: Path,
    corpus_v3_pvd_path: Path,
    speech_report_path: Path,
    v3_report_path: Path,
    thresholds: list[float],
    default_threshold: float,
    latency_runs: int,
) -> dict[str, Any]:
    if latency_runs < 1:
        raise ValueError("latency_runs must be >= 1")
    gold_rows = [dict(row) for row in v2.load_gold(gold_path)]
    mixed_rows: list[dict[str, Any]] = [
        {"input": line, "expected": None, "category": "mixed_50"}
        for line in mixed_50_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    heldout_rows = v3.load_heldout_real(heldout_path)
    heldout_labeled = [
        row for row in heldout_rows if row["category"] in v3.REAL_LABELED_CATEGORIES
    ]
    heldout_noop = [row for row in heldout_rows if row["category"] in v3.REAL_NOOP_CATEGORIES]
    benchmark_sentences = [
        line.strip()
        for line in benchmark_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not benchmark_sentences:
        raise ValueError(f"{benchmark_path}: benchmark fixture is empty")
    wordlist = v2.load_wordlist(wordlist_path)
    pvds: dict[str, VariantDictionary] = {
        "seed": VariantDictionary.load(seed_pvd_path),
        "corpus_v3": VariantDictionary.load(corpus_v3_pvd_path),
    }

    gold_variants = _run_subset(
        gold_rows, threshold=default_threshold, wordlist=wordlist, pvds=pvds
    )
    mixed_variants = _run_subset(
        mixed_rows, threshold=default_threshold, wordlist=wordlist, pvds=pvds
    )
    real_variants = _run_subset(
        heldout_labeled, threshold=default_threshold, wordlist=wordlist, pvds=pvds
    )
    noop_variants = _run_subset(
        heldout_noop, threshold=default_threshold, wordlist=wordlist, pvds=pvds
    )
    sweep = _threshold_sweep(
        gold_rows, heldout_labeled, thresholds, wordlist=wordlist, pvds=pvds
    )

    latency: dict[str, Any] = {}
    for name in ("seed_legacy_default", "v4_default", "v4_corpus_context", "v4_both_context"):
        spec = next(item for item in VARIANTS_V4 if item.name == name)
        latency[name] = _measure_latency(
            benchmark_sentences, spec=spec, runs=latency_runs, pvds=pvds
        )

    surface = load_surface_lexicon()
    surface_payload = json.loads(DEFAULT_SURFACE_PATH.read_text(encoding="utf-8"))
    additions = []
    if DEFAULT_ADDITIONS_V4.exists():
        lines = [
            line
            for line in DEFAULT_ADDITIONS_V4.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        ]
        additions = [line.split("\t") for line in lines]
    manual_additions = sum(1 for row in additions if len(row) >= 4 and row[3] == "manual_allowlist")

    report: dict[str, Any] = {
        "report_version": "4.0",
        "package_version": nepglish_norm.__version__,
        "generated_by": "scripts/benchmark_v4.py",
        "environment": _environment(),
        "inputs": {
            "gold_eval": {
                "path": v3._display(gold_path),
                "rows": len(gold_rows),
                "used_to_build_pvd": False,
            },
            "benchmark_sentences": {
                "path": v3._display(benchmark_path),
                "sentences": len(benchmark_sentences),
            },
            "mixed_50": {"path": v3._display(mixed_50_path), "rows": len(mixed_rows)},
            "heldout_real": {
                "path": v3._display(heldout_path),
                "rows": len(heldout_rows),
                "labeled_real_subset_rows": len(heldout_labeled),
                "noop_subset_rows": len(heldout_noop),
                "sha256": _sha256(heldout_path),
                "label_status": "assistant_drafted_pending_human_verification",
            },
            "reference_english_wordlist": {
                "path": v3._display(wordlist_path),
                "words": len(wordlist),
                "sha256": _sha256(wordlist_path),
            },
        },
        "definitions": {
            "eval_tokenizer": v2.EVAL_TOKEN_RE.pattern,
            "token_accuracy": "exact matched evaluation tokens / reference tokens (micro)",
            "sentence_exact_match_rate": "expected rows with actual == expected / expected rows",
            "cer": "character Levenshtein distance / reference characters (micro)",
            "wer": "evaluation-token edit distance (S+D+I) / reference tokens (micro)",
            "false_normalization_rate": (
                "reference English tokens missing from actual Latin multiset / total reference "
                "English tokens"
            ),
            "coverage": (
                "T=Latin tokens, E=English-wordlist guarded, R=resolved >= threshold, "
                "U=unresolved; raw=R/T; honest=R/(T-E)"
            ),
            "real_labeled": (
                "Headline real accuracy is on the 53 labeled Latin/mixed rows (draft-reference "
                "labels pending human verification); the 51 clean/English no-op rows are excluded "
                "from headline accuracy and reported separately."
            ),
        },
        "variants": {
            spec.name: {
                "pvd_key": spec.pvd_key,
                "surface_lexicon": spec.surface,
                "curated_context": spec.curated_context,
                "corpus_context": spec.corpus_context,
                "description": spec.description,
                "gold": gold_variants[spec.name],
                "mixed_50": mixed_variants[spec.name],
                "labeled_real_subset": real_variants[spec.name],
                "noop_subset": noop_variants[spec.name],
            }
            for spec in VARIANTS_V4
        },
        "default_pair": {
            "legacy": "seed_legacy_default",
            "v4": "v4_default",
            "labeled_real_subset": {
                "legacy": {
                    key: real_variants["seed_legacy_default"][key]
                    for key in (
                        "token_accuracy",
                        "sentence_exact_match_rate",
                        "cer",
                        "wer",
                        "false_normalization_rate",
                        "coverage",
                    )
                },
                "v4": {
                    key: real_variants["v4_default"][key]
                    for key in (
                        "token_accuracy",
                        "sentence_exact_match_rate",
                        "cer",
                        "wer",
                        "false_normalization_rate",
                        "coverage",
                    )
                },
            },
            "gold": {
                "legacy": {
                    key: gold_variants["seed_legacy_default"][key]
                    for key in (
                        "token_accuracy",
                        "sentence_exact_match_rate",
                        "cer",
                        "wer",
                        "false_normalization_rate",
                        "coverage",
                    )
                },
                "v4": {
                    key: gold_variants["v4_default"][key]
                    for key in (
                        "token_accuracy",
                        "sentence_exact_match_rate",
                        "cer",
                        "wer",
                        "false_normalization_rate",
                        "coverage",
                    )
                },
            },
        },
        "threshold_sweep_v4_default": sweep,
        "latency": latency,
        "assets": {
            "default_pvd_v4": _pvd_stats(DEFAULT_PVD_PATH),
            "seed_pvd_legacy": _pvd_stats(seed_pvd_path),
            "corpus_pvd_v3_legacy": _pvd_stats(corpus_v3_pvd_path),
            "surface_lexicon_v4": {
                "path": v3._display(DEFAULT_SURFACE_PATH),
                "sha256": _sha256(DEFAULT_SURFACE_PATH),
                "bytes": DEFAULT_SURFACE_PATH.stat().st_size,
                "version": surface_payload.get("version"),
                "source": surface_payload.get("source"),
                "license": surface_payload.get("license"),
                "tokens": surface.size(),
                "counts": surface_payload.get("counts", {}),
            },
            "wordlist_additions_v4": {
                "path": v3._display(DEFAULT_ADDITIONS_V4),
                "sha256": _sha256(DEFAULT_ADDITIONS_V4),
                "rows": len(additions),
                "manual_allowlist_rows": manual_additions,
                "auto_rows": len(additions) - manual_additions,
            },
            "context_bigrams_v3": {
                "path": v3._display(ROOT / "nepglish_norm" / "data" / "context_bigrams_v3.json"),
                "sha256": _sha256(ROOT / "nepglish_norm" / "data" / "context_bigrams_v3.json"),
                "codes": len(load_bigram_model().codes),
            },
        },
    }

    if speech_report_path.exists():
        speech_payload = json.loads(speech_report_path.read_text(encoding="utf-8"))
        report["speech"] = {
            "report_path": v3._display(speech_report_path),
            "sha256": _sha256(speech_report_path),
            "report": speech_payload,
        }
    else:
        report["speech"] = {
            "report_path": v3._display(speech_report_path),
            "available": False,
            "reason": "run scripts/eval_speech_v3.py --out benchmarks/speech_v4.json",
        }

    v3_loaded: dict[str, Any] | None = None
    if v3_report_path.exists():
        loaded = json.loads(v3_report_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            v3_loaded = loaded
    report["v3_report_sha256"] = _sha256(v3_report_path) if v3_loaded is not None else None
    if v3_loaded is not None:
        report["delta_v3_v4"] = {
            "labeled_real_subset_token_accuracy": {
                "v3": v3_loaded["real_corpus_evaluation"]["heldout_real"]["variants"][
                    "seed_default"
                ]["labeled_real_subset"]["token_accuracy"],
                "v4": real_variants["v4_default"]["token_accuracy"],
                "delta": round(
                    real_variants["v4_default"]["token_accuracy"]
                    - v3_loaded["real_corpus_evaluation"]["heldout_real"]["variants"][
                        "seed_default"
                    ]["labeled_real_subset"]["token_accuracy"],
                    6,
                ),
            },
            "labeled_real_subset_sentence_em": {
                "v3": v3_loaded["real_corpus_evaluation"]["heldout_real"]["variants"][
                    "seed_default"
                ]["labeled_real_subset"]["sentence_exact_match_rate"],
                "v4": real_variants["v4_default"]["sentence_exact_match_rate"],
                "delta": round(
                    real_variants["v4_default"]["sentence_exact_match_rate"]
                    - v3_loaded["real_corpus_evaluation"]["heldout_real"]["variants"][
                        "seed_default"
                    ]["labeled_real_subset"]["sentence_exact_match_rate"],
                    6,
                ),
            },
            "gold_token_accuracy": {
                "v3": v3_loaded["accuracy"]["default"]["token_accuracy"],
                "v4": gold_variants["v4_default"]["token_accuracy"],
                "delta": round(
                    gold_variants["v4_default"]["token_accuracy"]
                    - v3_loaded["accuracy"]["default"]["token_accuracy"],
                    6,
                ),
            },
        }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="benchmark_v4.py",
        description="v0.4.0 benchmark (surface lexicon + calibrated PVD + expanded guard).",
    )
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--benchmark-sentences", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--mixed-50", type=Path, default=DEFAULT_MIXED_50)
    parser.add_argument("--heldout-real", type=Path, default=DEFAULT_HELDOUT_REAL)
    parser.add_argument("--reference-wordlist", type=Path, default=DEFAULT_WORDLIST)
    parser.add_argument("--seed-pvd", type=Path, default=DEFAULT_SEED_PVD)
    parser.add_argument("--corpus-v3-pvd", type=Path, default=DEFAULT_CORPUS_V3_PVD)
    parser.add_argument("--speech-report", type=Path, default=DEFAULT_SPEECH_REPORT)
    parser.add_argument("--v3-report", type=Path, default=DEFAULT_V3_REPORT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--thresholds", default=",".join(f"{value:.2f}" for value in DEFAULT_THRESHOLDS)
    )
    parser.add_argument("--default-threshold", type=float, default=CONFIDENCE_THRESHOLD)
    parser.add_argument("--latency-runs", type=int, default=5)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    try:
        if args.latency_runs < 1:
            raise ValueError("--latency-runs must be >= 1")
        thresholds = [
            float(item.strip()) for item in str(args.thresholds).split(",") if item.strip()
        ]
        report = build_report(
            gold_path=Path(args.gold),
            benchmark_path=Path(args.benchmark_sentences),
            mixed_50_path=Path(args.mixed_50),
            heldout_path=Path(args.heldout_real),
            wordlist_path=Path(args.reference_wordlist),
            seed_pvd_path=Path(args.seed_pvd),
            corpus_v3_pvd_path=Path(args.corpus_v3_pvd),
            speech_report_path=Path(args.speech_report),
            v3_report_path=Path(args.v3_report),
            thresholds=thresholds,
            default_threshold=float(args.default_threshold),
            latency_runs=int(args.latency_runs),
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    default = report["variants"]["v4_default"]["labeled_real_subset"]
    legacy = report["variants"]["seed_legacy_default"]["labeled_real_subset"]
    sys.stdout.write(
        f"v4 benchmark complete: real53 v4_acc={default['token_accuracy']} "
        f"(legacy {legacy['token_accuracy']}) "
        f"gold v4={report['variants']['v4_default']['gold']['token_accuracy']} "
        f"-> {args.out}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
