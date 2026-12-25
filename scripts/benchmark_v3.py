"""v3 evaluation harness for nepglish_norm (v0.3.0).

Builds ``benchmarks/v3_report.json`` alongside the frozen v1/v2 reports while
keeping the v2 accuracy/coverage/latency harness directly comparable:

- ``accuracy.default`` / ``accuracy.context_on`` / ``coverage.gold_eval`` /
  ``latency`` / ``threshold_sweep`` use the same definitions and fixtures as v2.
- ``accuracy.variants`` evaluates five configurations on the held-out gold
  fixture (70 rows): seed PVD default, seed + curated context, seed + corpus
  context, real-corpus PVD (``data/pvd_corpus_v3.json``) default, and
  real-corpus PVD + corpus context.
- ``real_corpus_evaluation`` evaluates the same variants on the frozen,
  never-trained-on real held-out sample (``tests/fixtures/heldout_real_v3.jsonl``,
  111 rows): expected-output accuracy for clean Devanagari (40) and pure
  English-heavy (11) rows, plus coverage/English-FNR readiness for Latin (40)
  and mixed (20) rows where ``expected`` is null.
- ``d20_collision_audit`` audits the six D20 collision phonetic codes
  (M, HN, GRN, GRKO, PNI, MLE) in real held-out sentences: corpus PVD
  candidates, seed PVD candidates, and per-token decisions under seed default,
  corpus PVD default, and corpus PVD + corpus context.
- ``speech`` embeds ``benchmarks/speech_v3.json`` (produced by
  ``scripts/eval_speech_v3.py``) with its SHA-256.
- ``comparison_v1_v2_v3`` and ``delta_v2_v3`` summarize changes across versions.

The shipped default remains the SYNTHETIC seed PVD with context scoring off;
real-corpus assets are additive and independently evaluated. The real held-out
rows are never used to build the PVD/context/wordlist assets.

Usage::

    python scripts/benchmark_v3.py

Writes ``benchmarks/v3_report.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nepglish_norm  # noqa: E402
from nepglish_norm import normalize  # noqa: E402
from nepglish_norm.normalize import CONFIDENCE_THRESHOLD  # noqa: E402
from nepglish_norm.phonetic_code import phonetic_code  # noqa: E402
from nepglish_norm.tokenizer import tokenize  # noqa: E402
from nepglish_norm.variant_dictionary import VariantDictionary  # noqa: E402
from scripts import benchmark_v2 as v2  # noqa: E402

DEFAULT_GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
DEFAULT_BENCHMARK = ROOT / "tests" / "fixtures" / "benchmark_1000.txt"
DEFAULT_MIXED_50 = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
DEFAULT_HELDOUT_REAL = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
DEFAULT_HELDOUT_META = ROOT / "tests" / "fixtures" / "heldout_real_v3.metadata.json"
DEFAULT_WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
DEFAULT_SEED_PVD = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"
DEFAULT_CORPUS_PVD = ROOT / "data" / "pvd_corpus_v3.json"
DEFAULT_WORDLIST_ADDITIONS = ROOT / "data" / "wordlist_additions_v3.tsv"
DEFAULT_CONTEXT_MODEL = ROOT / "nepglish_norm" / "data" / "context_bigrams_v3.json"
DEFAULT_SPEECH_REPORT = ROOT / "benchmarks" / "speech_v3.json"
DEFAULT_V1_REPORT = ROOT / "benchmarks" / "v1_baseline.json"
DEFAULT_V2_REPORT = ROOT / "benchmarks" / "v2_report.json"
DEFAULT_OUT = ROOT / "benchmarks" / "v3_report.json"

DEFAULT_THRESHOLDS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]
D20_CODES = ("M", "HN", "GRN", "GRKO", "PNI", "MLE")
REAL_CATEGORIES = ("real_devanagari", "real_english_heavy", "real_latin", "real_mixed")
REAL_NOOP_CATEGORIES = frozenset({"real_devanagari", "real_english_heavy"})
REAL_LABELED_CATEGORIES = frozenset({"real_latin", "real_mixed"})
AUDIT_VARIANTS = (
    "seed_default",
    "seed_corpus_context",
    "corpus_pvd_default",
    "corpus_pvd_corpus_context",
)


@dataclass(frozen=True)
class VariantSpec:
    """One PVD/context configuration evaluated by the v3 harness."""

    name: str
    pvd_key: str  # "seed" or "corpus"
    context_disambiguate: bool
    corpus_context: bool
    description: str


VARIANTS: tuple[VariantSpec, ...] = (
    VariantSpec(
        "seed_default",
        "seed",
        False,
        False,
        "v2-compatible default: synthetic seed PVD, threshold 0.70, context scoring off",
    ),
    VariantSpec(
        "seed_context",
        "seed",
        True,
        False,
        "seed PVD + opt-in curated context cue tie-breaker",
    ),
    VariantSpec(
        "seed_corpus_context",
        "seed",
        False,
        True,
        "seed PVD + opt-in real-corpus bigram/surface context scorer",
    ),
    VariantSpec(
        "corpus_pvd_default",
        "corpus",
        False,
        False,
        "real-corpus PVD (32,212 entries), threshold 0.70, context scoring off",
    ),
    VariantSpec(
        "corpus_pvd_corpus_context",
        "corpus",
        False,
        True,
        "real-corpus PVD + opt-in real-corpus bigram/surface context scorer",
    ),
)


@dataclass
class _Acc:
    """Micro-averaged evaluation counts for one slice."""

    rows: int = 0
    expected_rows: int = 0
    exact_rows: int = 0
    ref_tokens: int = 0
    matched_tokens: int = 0
    ref_chars: int = 0
    char_edits: int = 0
    word_edits: int = 0
    ref_english_tokens: int = 0
    missing_english_tokens: int = 0
    total_latin: int = 0
    english_guarded: int = 0
    pvd_resolved: int = 0
    context_resolved: int = 0
    unresolved_below: int = 0
    unresolved_miss: int = 0
    unresolved_tokens: Counter[str] = field(default_factory=Counter[str])
    error_pairs: Counter[tuple[str | None, str | None]] = field(
        default_factory=Counter[tuple[str | None, str | None]]
    )


def _alignment_errors(
    ref: list[str], hyp: list[str]
) -> list[tuple[str | None, str | None]]:
    """Return aligned (ref, hyp) error pairs from token-level edit alignment."""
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
    pairs: list[tuple[str | None, str | None]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + 1:
            pairs.append((ref[i - 1], hyp[j - 1]))
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            pairs.append((ref[i - 1], None))
            i -= 1
        else:
            pairs.append((None, hyp[j - 1]))
            j -= 1
    return pairs


@lru_cache(maxsize=1)
def _legacy_seed_pvd() -> VariantDictionary:
    """Load the frozen synthetic seed PVD for v3-compatible legacy variants."""
    return VariantDictionary.load(DEFAULT_SEED_PVD)


def _display(path: Path) -> str:
    """Return a repo-relative POSIX path string when possible."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _sha256(path: Path) -> str:
    """Return the hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_heldout_real(path: Path) -> list[dict[str, Any]]:
    """Load the frozen held-out real fixture (``expected`` may be null)."""
    rows: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError(f"{path}:{line_number}: row must be a JSON object")
        category = str(payload.get("category", ""))
        if category not in REAL_CATEGORIES:
            raise ValueError(f"{path}:{line_number}: unknown real category {category!r}")
        expected = payload.get("expected")
        if expected is not None and not isinstance(expected, str):
            raise ValueError(f"{path}:{line_number}: expected must be string or null")
        rows.append(
            {
                "row_id": str(payload.get("row_id", f"row{line_number}")),
                "input": str(payload.get("input", "")),
                "expected": expected,
                "category": category,
                "source": str(payload.get("source", "")),
                "license": str(payload.get("license", "")),
                "origin": str(payload.get("origin", "")),
            }
        )
    if not rows:
        raise ValueError(f"{path}: held-out real fixture is empty")
    return rows


def _load_tsv_stats(path: Path) -> dict[str, Any]:
    """Summarize the wordlist additions TSV (count, columns, sha) for provenance."""
    if not path.exists():
        return {"available": False}
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    data_rows = [line for line in lines if not line.startswith("#")]
    columns: list[str] = []
    for line in lines:
        if line.startswith("# Columns:"):
            columns = [item.strip() for item in line.split(":", 1)[1].split("<TAB>")]
            break
    return {
        "available": True,
        "path": _display(path),
        "sha256": _sha256(path),
        "columns": columns,
        "rows": len(data_rows),
    }


def _finalize(acc: _Acc) -> dict[str, Any]:
    """Convert accumulated counts into rounded metrics."""
    unresolved_total = acc.unresolved_below + acc.unresolved_miss
    non_english = acc.total_latin - acc.english_guarded
    raw_cov = acc.pvd_resolved / acc.total_latin if acc.total_latin else 0.0
    honest_cov = acc.pvd_resolved / non_english if non_english else 0.0
    payload: dict[str, Any] = {
        "rows": acc.rows,
        "expected_rows": acc.expected_rows,
        "expected_available": acc.ref_tokens > 0,
        "false_normalization_rate": round(
            acc.missing_english_tokens / acc.ref_english_tokens, 6
        )
        if acc.ref_english_tokens
        else 0.0,
        "reference_english_tokens": acc.ref_english_tokens,
        "missing_english_tokens": acc.missing_english_tokens,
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
    if acc.ref_tokens:
        payload.update(
            {
                "token_accuracy": round(acc.matched_tokens / acc.ref_tokens, 6),
                "sentence_exact_match_rate": round(
                    acc.exact_rows / acc.expected_rows, 6
                )
                if acc.expected_rows
                else 0.0,
                "cer": round(acc.char_edits / acc.ref_chars, 6) if acc.ref_chars else 0.0,
                "wer": round(acc.word_edits / acc.ref_tokens, 6),
                "reference_tokens": acc.ref_tokens,
                "reference_chars": acc.ref_chars,
            }
        )
    if unresolved_total:
        payload["top_unresolved_latin"] = [
            {"token": token, "count": count}
            for token, count in acc.unresolved_tokens.most_common(12)
        ]
    if acc.error_pairs:
        top_errors = sorted(
            acc.error_pairs.items(), key=lambda item: (-item[1], str(item[0]))
        )[:12]
        payload["top_error_tokens"] = [
            {
                "expected_token": expected_token if expected_token is not None else "<extra>",
                "actual_token": actual_token if actual_token is not None else "<missing>",
                "count": count,
            }
            for (expected_token, actual_token), count in top_errors
        ]
    return payload


def _accumulate_row(
    acc: _Acc,
    *,
    expected: str | None,
    raw_input: str,
    actual: str,
    replacements: Any,
    unresolved: Any,
    wordlist: frozenset[str],
    all_latin_english: bool,
) -> None:
    """Accumulate one row's metrics and coverage into ``acc``."""
    acc.rows += 1
    if expected is not None:
        acc.expected_rows += 1
        ref_toks = v2.eval_tokens(expected)
        hyp_toks = v2.eval_tokens(actual)
        matches, subs, dels, ins = v2._token_edit_stats(ref_toks, hyp_toks)
        acc.ref_tokens += len(ref_toks)
        acc.matched_tokens += matches
        acc.word_edits += subs + dels + ins
        acc.ref_chars += len(expected)
        acc.char_edits += v2.char_distance(expected, actual)
        acc.exact_rows += 1 if actual == expected else 0
        for ref_tok, hyp_tok in _alignment_errors(ref_toks, hyp_toks):
            acc.error_pairs[(ref_tok, hyp_tok)] += 1
        ref_eng = Counter(
            v2._eng_key(tok)
            for tok in ref_toks
            if v2.LATIN_ALPHA_RE.search(tok)
            and (all_latin_english or v2._eng_key(tok) in wordlist)
        )
    else:
        ref_eng = Counter(
            v2._eng_key(tok)
            for tok in v2.eval_tokens(raw_input)
            if v2.LATIN_ALPHA_RE.search(tok) and v2._eng_key(tok) in wordlist
        )
    actual_latin = Counter(
        v2._eng_key(tok) for tok in v2.eval_tokens(actual) if v2.LATIN_ALPHA_RE.search(tok)
    )
    for key, count in ref_eng.items():
        acc.ref_english_tokens += count
        missing = max(0, count - actual_latin.get(key, 0))
        acc.missing_english_tokens += missing
    for replacement in replacements:
        acc.total_latin += 1
        rule = replacement.rule
        if rule == "english_wordlist":
            acc.english_guarded += 1
        elif rule == "pvd":
            acc.pvd_resolved += 1
        elif rule in {"context", "corpus_context"}:
            acc.context_resolved += 1
        elif rule == "below_threshold":
            acc.unresolved_below += 1
        else:
            acc.unresolved_miss += 1
    for token in unresolved:
        acc.unresolved_tokens[str(token).lower()] += 1


def _run_variant(
    rows: list[dict[str, Any]],
    *,
    spec: VariantSpec,
    threshold: float,
    wordlist: frozenset[str],
    corpus_pvd: VariantDictionary,
) -> dict[str, Any]:
    """Evaluate one variant over gold-like rows (``expected`` may be None)."""
    pvd = corpus_pvd if spec.pvd_key == "corpus" else _legacy_seed_pvd()
    overall = _Acc()
    by_category: dict[str, _Acc] = {}
    for row in rows:
        category = str(row["category"])
        result = normalize(
            str(row["input"]),
            pvd=pvd,
            confidence_threshold=threshold,
            context_disambiguate=spec.context_disambiguate,
            corpus_context=spec.corpus_context,
            use_surface_lexicon=False,
        )
        all_latin = category in {"english_heavy", "real_english_heavy"}
        _accumulate_row(
            overall,
            expected=row.get("expected"),
            raw_input=str(row["input"]),
            actual=result.text,
            replacements=result.replacements,
            unresolved=result.unresolved,
            wordlist=wordlist,
            all_latin_english=all_latin,
        )
        acc = by_category.setdefault(category, _Acc())
        _accumulate_row(
            acc,
            expected=row.get("expected"),
            raw_input=str(row["input"]),
            actual=result.text,
            replacements=result.replacements,
            unresolved=result.unresolved,
            wordlist=wordlist,
            all_latin_english=all_latin,
        )
    payload = _finalize(overall)
    payload["by_category"] = {
        category: _finalize(by_category[category]) for category in sorted(by_category)
    }
    return payload


def _evaluate_all_variants(
    rows: list[dict[str, Any]],
    *,
    threshold: float,
    wordlist: frozenset[str],
    corpus_pvd: VariantDictionary,
) -> dict[str, Any]:
    """Evaluate every configured variant over rows."""
    return {
        spec.name: _run_variant(
            rows,
            spec=spec,
            threshold=threshold,
            wordlist=wordlist,
            corpus_pvd=corpus_pvd,
        )
        for spec in VARIANTS
    }


def _threshold_sweep(
    rows: list[dict[str, Any]],
    thresholds: list[float],
    *,
    wordlist: frozenset[str],
    corpus_pvd: VariantDictionary,
    pvd_key: str,
) -> list[dict[str, Any]]:
    """Sweep thresholds for a PVD configuration on gold rows."""
    spec = VariantSpec(
        f"{pvd_key}_sweep",
        pvd_key,
        False,
        False,
        "threshold sweep",
    )
    sweep: list[dict[str, Any]] = []
    for threshold in thresholds:
        metrics = _run_variant(
            rows,
            spec=spec,
            threshold=threshold,
            wordlist=wordlist,
            corpus_pvd=corpus_pvd,
        )
        cov = metrics["coverage"]
        sweep.append(
            {
                "threshold": threshold,
                "token_accuracy": metrics["token_accuracy"],
                "sentence_exact_match_rate": metrics["sentence_exact_match_rate"],
                "cer": metrics["cer"],
                "wer": metrics["wer"],
                "false_normalization_rate": metrics["false_normalization_rate"],
                "raw_coverage": cov["raw_coverage"],
                "honest_coverage": cov["honest_coverage"],
                "total_latin": cov["total_latin"],
                "english_guarded": cov["english_guarded"],
                "pvd_resolved": cov["pvd_resolved"],
                "unresolved_below_threshold": cov["unresolved_below_threshold"],
                "unresolved_pvd_miss": cov["unresolved_pvd_miss"],
            }
        )
    return sweep


def _measure_variant_latency(
    sentences: list[str],
    *,
    spec: VariantSpec,
    runs: int,
    corpus_pvd: VariantDictionary,
) -> dict[str, Any]:
    """Measure ms/100 chars and ms/sentence for one variant over sentences."""
    pvd = corpus_pvd if spec.pvd_key == "corpus" else _legacy_seed_pvd()
    warmup = sentences[: min(100, len(sentences))]
    for sentence in warmup:
        normalize(
            sentence,
            pvd=pvd,
            context_disambiguate=spec.context_disambiguate,
            corpus_context=spec.corpus_context,
            use_surface_lexicon=False,
        )
    per_100_ms: list[float] = []
    per_sentence_ms: list[float] = []
    per_run_means: list[float] = []
    batch_times: list[float] = []
    for _ in range(runs):
        run_values: list[float] = []
        batch_start = time.perf_counter()
        for sentence in sentences:
            start = time.perf_counter()
            normalize(
                sentence,
                pvd=pvd,
                context_disambiguate=spec.context_disambiguate,
                corpus_context=spec.corpus_context,
                use_surface_lexicon=False,
            )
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
            "runs": runs,
            "variant": spec.name,
            "description": spec.description,
        },
        "ms_per_100_chars": v2._summarize_latency(per_100_ms),
        "ms_per_sentence": v2._summarize_latency(per_sentence_ms),
        "per_run_mean_ms_per_100_chars": per_run_means,
        "batch_mean_ms": round(sum(batch_times) / len(batch_times), 3),
    }


def _raw_pvd_candidates(payload: dict[str, Any], code: str) -> list[dict[str, Any]]:
    """Return top raw candidates from a PVD JSON payload (word/weight/count)."""
    entries = payload.get("entries", {})
    if not isinstance(entries, dict):
        return []
    raw_list = entries.get(code)
    if not isinstance(raw_list, list):
        return []
    result: list[dict[str, Any]] = []
    for item in raw_list[:8]:
        if isinstance(item, list) and len(item) >= 2:
            candidate: dict[str, Any] = {"word": str(item[0]), "weight": item[1]}
            if len(item) >= 3 and isinstance(item[2], (int, float)):
                candidate["count"] = int(item[2])
            result.append(candidate)
        elif isinstance(item, dict):
            result.append(dict(item))
    return result


def _d20_audit(
    heldout_rows: list[dict[str, Any]],
    *,
    wordlist: frozenset[str],
    seed_pvd: VariantDictionary,
    corpus_pvd: VariantDictionary,
    seed_payload: dict[str, Any],
    corpus_payload: dict[str, Any],
    threshold: float,
) -> dict[str, Any]:
    """Audit the six D20 collision buckets on real held-out sentences."""
    audit: dict[str, Any] = {}
    specs = {spec.name: spec for spec in VARIANTS}
    stats: dict[str, dict[str, Any]] = {
        code: {
            "rows": 0,
            "occurrences": 0,
            "english_guarded_occurrences": 0,
            "variants": {
                name: {
                    "rules": Counter[str](),
                    "chosen": Counter[str](),
                }
                for name in AUDIT_VARIANTS
            },
            "examples": [],
        }
        for code in D20_CODES
    }
    for row in heldout_rows:
        source = str(row["input"])
        tokens = tokenize(source)
        matching: dict[str, list[str]] = {}
        for token in tokens:
            if token.script != "latin" or not token.text.isascii() or not token.text.isalpha():
                continue
            lowered = token.text.lower()
            if not (2 <= len(lowered) <= 24):
                continue
            code = phonetic_code(lowered)
            if code in D20_CODES:
                matching.setdefault(code, []).append(lowered)
        if not matching:
            continue
        results: dict[str, Any] = {}
        for name in AUDIT_VARIANTS:
            spec = specs[name]
            pvd = corpus_pvd if spec.pvd_key == "corpus" else _legacy_seed_pvd()
            results[name] = normalize(
                source,
                pvd=pvd,
                confidence_threshold=threshold,
                context_disambiguate=spec.context_disambiguate,
                corpus_context=spec.corpus_context,
                use_surface_lexicon=False,
            )
        for code, code_tokens in matching.items():
            data = stats[code]
            data["rows"] += 1
            data["occurrences"] += len(code_tokens)
            data["english_guarded_occurrences"] += sum(
                1 for token in code_tokens if token in wordlist
            )
            token_set = set(code_tokens)
            decisions: dict[str, list[dict[str, Any]]] = {}
            for name in AUDIT_VARIANTS:
                result = results[name]
                records = [
                    replacement
                    for replacement in result.replacements
                    if replacement.original.lower() in token_set
                ]
                variant_stats = data["variants"][name]
                for record in records:
                    variant_stats["rules"][record.rule] += 1
                    if record.chosen is not None:
                        variant_stats["chosen"][record.chosen] += 1
                decisions[name] = [
                    {
                        "original": record.original,
                        "chosen": record.chosen,
                        "rule": record.rule,
                        "confidence": round(float(record.confidence), 4),
                    }
                    for record in records
                ]
            example = {
                "row_id": row["row_id"],
                "category": row["category"],
                "input": source,
                "tokens": sorted(token_set),
                "outputs": {name: results[name].text for name in AUDIT_VARIANTS},
                "token_decisions": decisions,
                "variants_disagree": results["seed_default"].text
                != results["corpus_pvd_corpus_context"].text,
            }
            candidates: list[dict[str, Any]] = data["examples"]
            if len(candidates) < 12:
                candidates.append(example)
            elif example["variants_disagree"]:
                candidates[-1] = example
    for code in D20_CODES:
        data = stats[code]
        candidate_examples = sorted(
            data["examples"], key=lambda item: (not item["variants_disagree"],)
        )
        seed_top = seed_pvd.lookup(code)
        corpus_top = corpus_pvd.lookup(code)
        audit[code] = {
            "seed_top_candidates": [
                {"word": word, "weight": round(weight, 6)} for word, weight in seed_top[:6]
            ],
            "corpus_top_candidates": _raw_pvd_candidates(corpus_payload, code),
            "corpus_top_weight": round(float(corpus_top[0][1]), 6) if corpus_top else 0.0,
            "corpus_confident_at_threshold": bool(corpus_top)
            and corpus_top[0][1] >= threshold,
            "heldout_rows": data["rows"],
            "heldout_occurrences": data["occurrences"],
            "heldout_gap": data["rows"] == 0,
            "heldout_english_guarded_occurrences": data["english_guarded_occurrences"],
            "heldout_variant_rules": {
                name: {
                    "rules": dict(sorted(data["variants"][name]["rules"].items())),
                    "chosen": dict(data["variants"][name]["chosen"].most_common()),
                }
                for name in AUDIT_VARIANTS
            },
            "examples": candidate_examples[:4],
        }
    zero_buckets = [code for code in D20_CODES if audit[code]["heldout_rows"] == 0]
    return {
        "codes": list(D20_CODES),
        "audit_variants": list(AUDIT_VARIANTS),
        "threshold": threshold,
        "zero_occurrence_buckets": zero_buckets,
        "heldout_coverage_complete": not zero_buckets,
        "note": (
            "Real held-out sentences containing Latin tokens whose phonetic code is one "
            "of the six D20 collision codes. No expected canonical output is asserted for "
            "these lines; decisions are shown to audit collision behavior honestly. "
            "The frozen fixture gap-fills deterministic held-out Latin rows for GRN and "
            "MLE (non-English tokens not in the FrequencyWords en_50k list) so all six "
            "codes have at least one real-sentence example; any bucket still without "
            "rows sets heldout_gap=true and is listed in zero_occurrence_buckets."
        ),
        "buckets": audit,
    }


def _lookup(payload: dict[str, Any], path: list[str]) -> Any:
    """Return nested value at path or None."""
    current: Any = payload
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def _metric_paths() -> list[tuple[str, list[str]]]:
    """Metric paths shared by v1/v2/v3 comparison tables."""
    return [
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


def _build_comparison(
    v1_report: dict[str, Any] | None,
    v2_report: dict[str, Any] | None,
    v3_report: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build a v1/v2/v3 metric comparison table."""
    table: list[dict[str, Any]] = []
    for name, path in _metric_paths():
        row: dict[str, Any] = {"metric": name}
        for label, payload in (("v1", v1_report), ("v2", v2_report), ("v3", v3_report)):
            value = _lookup(payload, path) if payload is not None else None
            row[label] = value
        v1_val = row.get("v1")
        v2_val = row.get("v2")
        v3_val = row.get("v3")
        if isinstance(v2_val, (int, float)) and isinstance(v3_val, (int, float)):
            row["delta_v2_v3"] = round(float(v3_val) - float(v2_val), 6)
        if (
            isinstance(v1_val, (int, float))
            and isinstance(v2_val, (int, float))
            and isinstance(v3_val, (int, float))
        ):
            row["delta_v1_v3"] = round(float(v3_val) - float(v1_val), 6)
        table.append(row)
    for metric, path in (
        ("wordlist.reference_words", ["wordlist", "reference_words"]),
        ("pvd.size", ["pvd", "size"]),
    ):
        row = {"metric": metric}
        for label, payload in (("v1", v1_report), ("v2", v2_report), ("v3", v3_report)):
            row[label] = _lookup(payload, path) if payload is not None else None
        v1_val = row.get("v1")
        v2_val = row.get("v2")
        v3_val = row.get("v3")
        if isinstance(v2_val, (int, float)) and isinstance(v3_val, (int, float)):
            row["delta_v2_v3"] = round(float(v3_val) - float(v2_val), 6)
        if (
            isinstance(v1_val, (int, float))
            and isinstance(v2_val, (int, float))
            and isinstance(v3_val, (int, float))
        ):
            row["delta_v1_v3"] = round(float(v3_val) - float(v1_val), 6)
        table.append(row)
    return table


def build_report(
    *,
    gold_path: Path,
    benchmark_path: Path,
    mixed_50_path: Path,
    heldout_real_path: Path,
    wordlist_path: Path,
    seed_pvd_path: Path,
    corpus_pvd_path: Path,
    speech_report_path: Path,
    v1_report_path: Path,
    v2_report_path: Path,
    thresholds: list[float],
    default_threshold: float,
    latency_runs: int,
) -> dict[str, Any]:
    """Run the full v3 evaluation suite and return the report payload."""
    if latency_runs < 1:
        raise ValueError("latency_runs must be >= 1")
    gold_rows = v2.load_gold(gold_path)
    mixed_rows = [
        {"input": line, "expected": None, "category": "mixed_50"}
        for line in mixed_50_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    heldout_rows = load_heldout_real(heldout_real_path)
    benchmark_sentences = [
        line.strip()
        for line in benchmark_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not benchmark_sentences:
        raise ValueError(f"{benchmark_path}: benchmark fixture is empty")
    wordlist = v2.load_wordlist(wordlist_path)
    corpus_pvd = VariantDictionary.load(corpus_pvd_path)
    corpus_payload = json.loads(corpus_pvd_path.read_text(encoding="utf-8"))
    seed_payload = json.loads(seed_pvd_path.read_text(encoding="utf-8"))

    # --- v2-compatible gold evaluation + v3 variants ---
    gold_variants = _evaluate_all_variants(
        [dict(row) for row in gold_rows],
        threshold=default_threshold,
        wordlist=wordlist,
        corpus_pvd=corpus_pvd,
    )
    mixed_variants = _evaluate_all_variants(
        mixed_rows,
        threshold=default_threshold,
        wordlist=wordlist,
        corpus_pvd=corpus_pvd,
    )

    # --- real held-out sample evaluation ---
    heldout_noop = [
        row for row in heldout_rows if row["category"] in REAL_NOOP_CATEGORIES
    ]
    heldout_labeled = [
        row for row in heldout_rows if row["category"] in REAL_LABELED_CATEGORIES
    ]
    heldout_meta_path = heldout_real_path.with_suffix(".metadata.json")
    heldout_meta: dict[str, Any] | None = None
    if heldout_meta_path.exists():
        loaded_meta = json.loads(heldout_meta_path.read_text(encoding="utf-8"))
        if isinstance(loaded_meta, dict):
            heldout_meta = loaded_meta
    real_variants: dict[str, Any] = {}
    for spec in VARIANTS:
        noop_eval = _run_variant(
            heldout_noop,
            spec=spec,
            threshold=default_threshold,
            wordlist=wordlist,
            corpus_pvd=corpus_pvd,
        )
        labeled_eval = _run_variant(
            heldout_labeled,
            spec=spec,
            threshold=default_threshold,
            wordlist=wordlist,
            corpus_pvd=corpus_pvd,
        )
        all_eval = _run_variant(
            heldout_rows,
            spec=spec,
            threshold=default_threshold,
            wordlist=wordlist,
            corpus_pvd=corpus_pvd,
        )
        real_variants[spec.name] = {
            "description": spec.description,
            "labeled_real_subset": labeled_eval,
            "noop_subset": noop_eval,
            "all_rows": {
                "overall": {k: v for k, v in all_eval.items() if k != "by_category"},
                "by_category": all_eval["by_category"],
            },
        }
    label_status = (
        str(heldout_meta.get("label_status"))
        if heldout_meta is not None and heldout_meta.get("label_status")
        else "unlabeled"
    )
    label_provenance = (
        str(heldout_meta.get("label_provenance"))
        if heldout_meta is not None and heldout_meta.get("label_provenance")
        else ""
    )

    # --- D20 collision audit in real sentences ---
    d20 = _d20_audit(
        heldout_rows,
        wordlist=wordlist,
        seed_pvd=VariantDictionary.load(seed_pvd_path),
        corpus_pvd=corpus_pvd,
        seed_payload=seed_payload,
        corpus_payload=corpus_payload,
        threshold=default_threshold,
    )

    # --- threshold sweeps ---
    sweep_seed = _threshold_sweep(
        [dict(row) for row in gold_rows],
        thresholds,
        wordlist=wordlist,
        corpus_pvd=corpus_pvd,
        pvd_key="seed",
    )
    sweep_corpus = _threshold_sweep(
        [dict(row) for row in gold_rows],
        thresholds,
        wordlist=wordlist,
        corpus_pvd=corpus_pvd,
        pvd_key="corpus",
    )

    # --- latency ---
    default_spec = next(spec for spec in VARIANTS if spec.name == "seed_default")
    latency = v2.measure_latency(benchmark_sentences, runs=latency_runs)
    latency_default = _measure_variant_latency(
        benchmark_sentences,
        spec=default_spec,
        runs=latency_runs,
        corpus_pvd=corpus_pvd,
    )
    latency["variants"] = {
        "seed_default": {
            "ms_per_100_chars": latency_default["ms_per_100_chars"],
            "ms_per_sentence": latency_default["ms_per_sentence"],
            "batch_mean_ms": latency_default["batch_mean_ms"],
        }
    }
    for name in ("seed_context", "seed_corpus_context", "corpus_pvd_default"):
        spec = next(spec for spec in VARIANTS if spec.name == name)
        measured = _measure_variant_latency(
            benchmark_sentences,
            spec=spec,
            runs=latency_runs,
            corpus_pvd=corpus_pvd,
        )
        latency["variants"][name] = {
            "ms_per_100_chars": measured["ms_per_100_chars"],
            "ms_per_sentence": measured["ms_per_sentence"],
            "batch_mean_ms": measured["batch_mean_ms"],
        }

    # --- speech report ---
    speech: dict[str, Any]
    if speech_report_path.exists():
        speech_payload = json.loads(speech_report_path.read_text(encoding="utf-8"))
        speech = {
            "report_path": _display(speech_report_path),
            "sha256": _sha256(speech_report_path),
            "report": speech_payload,
        }
    else:
        speech = {
            "report_path": _display(speech_report_path),
            "available": False,
            "reason": "run scripts/eval_speech_v3.py to generate the speech report",
        }

    # --- PVD / wordlist metadata ---
    seed_pvd_obj = VariantDictionary.load(seed_pvd_path)
    seed_entries = seed_payload.get("entries", {})
    seed_codes = list(seed_entries.keys()) if isinstance(seed_entries, dict) else []
    seed_confident = 0
    for code in seed_codes:
        candidates = seed_pvd_obj.lookup(code)
        if candidates and candidates[0][1] >= CONFIDENCE_THRESHOLD:
            seed_confident += 1
    corpus_entries = corpus_payload.get("entries", {})
    corpus_codes = list(corpus_entries.keys()) if isinstance(corpus_entries, dict) else []
    corpus_confident = 0
    singleton_codes = 0
    singleton_confident = 0
    confident_excluding_singletons = 0
    for code in corpus_codes:
        candidates = corpus_pvd.lookup(code)
        raw_items = corpus_entries.get(code, []) if isinstance(corpus_entries, dict) else []
        is_singleton = isinstance(raw_items, list) and len(raw_items) == 1
        if is_singleton:
            singleton_codes += 1
        top_confident = bool(candidates) and candidates[0][1] >= CONFIDENCE_THRESHOLD
        if top_confident:
            corpus_confident += 1
            if is_singleton:
                singleton_confident += 1
            else:
                confident_excluding_singletons += 1
    corpus_provenance = corpus_payload.get("provenance", {})
    min_count = (
        corpus_provenance.get("min_count")
        if isinstance(corpus_provenance, dict)
        else None
    )
    pni_candidates = _raw_pvd_candidates(corpus_payload, "PNI")
    pni_note = ""
    if pni_candidates:
        top_word = pni_candidates[0]["word"]
        top_weight = pni_candidates[0]["weight"]
        pni_note = (
            f"PNI corpus top is {top_word} at share {top_weight} "
            f"(pani -> पनि majority frequency); in a water context such as "
            "'pani ko bottle' corpus_pvd_default can be confidently wrong. "
            "The seed PVD keeps pani unresolved by design; opt-in corpus_context "
            "corrects this case from neighbor evidence."
        )
    seed_info = {
        "path": _display(seed_pvd_path),
        "version": seed_payload.get("version"),
        "source": seed_payload.get("source"),
        "license": seed_payload.get("license"),
        "is_synthetic": "synthetic" in str(seed_payload.get("source", "")).lower(),
        "sha256": _sha256(seed_pvd_path),
        "size": seed_pvd_obj.size(),
        "codes": len(seed_codes),
        "confident_codes": seed_confident,
        "confident_code_coverage": round(seed_confident / len(seed_codes), 6)
        if seed_codes
        else 0.0,
        "default_in_package": True,
    }
    corpus_info = {
        "path": _display(corpus_pvd_path),
        "version": corpus_payload.get("version"),
        "source": corpus_payload.get("source"),
        "license": corpus_payload.get("license"),
        "is_synthetic": False,
        "sha256": _sha256(corpus_pvd_path),
        "size": corpus_pvd.size(),
        "codes": len(corpus_codes),
        "confident_codes": corpus_confident,
        "confident_code_coverage": round(corpus_confident / len(corpus_codes), 6)
        if corpus_codes
        else 0.0,
        "min_count": min_count,
        "singleton_codes": singleton_codes,
        "singleton_confident_codes": singleton_confident,
        "confident_codes_excluding_singletons": confident_excluding_singletons,
        "confident_code_coverage_excluding_singletons": round(
            confident_excluding_singletons / len(corpus_codes), 6
        )
        if corpus_codes
        else 0.0,
        "default_in_package": False,
        "confidence_caveat": (
            "confident_codes counts codes whose top weight >= 0.70. Weights are normalized "
            "frequency shares, not calibrated probabilities: single-candidate codes "
            "automatically receive weight 1.0, and high-frequency homographs can exceed "
            "0.70 (e.g. PNI). Read confident_code_coverage together with "
            "confident_code_coverage_excluding_singletons, singleton_codes and min_count; "
            "treat this PVD as corpus frequency evidence, not certainty."
        ),
        "homograph_notes": {"PNI": pni_note} if pni_note else {},
        "note": (
            "Real-corpus PVD is additive; the package default remains the synthetic seed "
            "PVD because the real-corpus PVD is evaluated separately here and does not "
            "universally beat the seed on the synthetic gold fixture."
        ),
    }
    default_gold = gold_variants["seed_default"]
    report: dict[str, Any] = {
        "report_version": "3.0",
        "package_version": nepglish_norm.__version__,
        "generated_by": "scripts/benchmark_v3.py",
        "environment": v2._environment(),
        "inputs": {
            "gold_eval": {
                "path": _display(gold_path),
                "rows": len(gold_rows),
                "categories": {
                    category: sum(1 for row in gold_rows if row["category"] == category)
                    for category in v2.CATEGORIES
                },
                "used_to_build_pvd": False,
            },
            "benchmark_sentences": {
                "path": _display(benchmark_path),
                "sentences": len(benchmark_sentences),
            },
            "mixed_50": {"path": _display(mixed_50_path), "rows": len(mixed_rows)},
            "heldout_real": {
                "path": _display(heldout_real_path),
                "rows": len(heldout_rows),
                "sha256": _sha256(heldout_real_path),
                "never_used_to_build_pvd": True,
                "categories": {
                    category: sum(1 for row in heldout_rows if row["category"] == category)
                    for category in REAL_CATEGORIES
                },
                "licenses": dict(
                    sorted(Counter(row["license"] for row in heldout_rows).items())
                ),
            },
            "reference_english_wordlist": {
                "path": _display(wordlist_path),
                "words": len(wordlist),
                "sha256": _sha256(wordlist_path),
            },
            "corpus_pvd_v3": {
                "path": _display(corpus_pvd_path),
                "sha256": _sha256(corpus_pvd_path),
                "license": corpus_payload.get("license"),
            },
            "seed_pvd": {
                "path": _display(seed_pvd_path),
                "sha256": _sha256(seed_pvd_path),
                "is_synthetic": seed_info["is_synthetic"],
            },
            "heldout_real_fixture_note": (
                "Frozen held-out real fixture; rows are excluded from all PVD, "
                "context-model and wordlist-additions training by the SHA-256 '00' "
                "holdout predicate. v3.1 removed 9 non-Nepali/non-English rows (Hindi, "
                "Urdu/Arabic, Bengali, Indonesian) and populated 'expected' for the 53 "
                "remaining Nepali/English Latin/mixed rows from assistant-drafted labels "
                "(label_status in metadata; human review pending); the 51 clean/English "
                "rows remain no-op expected==input and are excluded from headline accuracy."
            ),
        },
        "definitions": {
            "eval_tokenizer": v2.EVAL_TOKEN_RE.pattern,
            "token_accuracy": "exact matched evaluation tokens / reference tokens (micro)",
            "sentence_exact_match_rate": (
                "expected rows with actual == expected / expected rows"
            ),
            "cer": "character Levenshtein distance / reference characters (micro)",
            "wer": "evaluation-token edit distance (S+D+I) / reference tokens (micro)",
            "false_normalization_rate": (
                "reference English tokens (Latin tokens in reference wordlist; all Latin "
                "tokens for english_heavy/real_english_heavy rows) missing from actual "
                "Latin multiset / total reference English tokens"
            ),
            "coverage": (
                "T=Latin tokens, E=English-wordlist guarded, R=PVD resolved >= threshold, "
                "U=unresolved split below_threshold/pvd_miss; raw=R/T; honest=R/(T-E)"
            ),
            "latency": "per-sentence perf_counter timing; pooled percentiles over runs",
            "real_labeled": (
                "Headline real-heldout metrics are on the 53 labeled real Latin/mixed rows "
                "(Token Accuracy, Sentence EM, CER, WER, FNR, coverage T/E/R/U, honest "
                "coverage, unresolved counts, top error tokens); the 51 clean/English "
                "no-op rows are reported separately and excluded from headline accuracy. "
                "Labels are assistant-drafted pending human verification."
            ),
        },
        "accuracy": {
            "default": default_gold,
            "context_on": gold_variants["seed_context"],
            "corpus_context_on": gold_variants["seed_corpus_context"],
            "corpus_pvd_default": gold_variants["corpus_pvd_default"],
            "corpus_pvd_corpus_context": gold_variants["corpus_pvd_corpus_context"],
            "variants": gold_variants,
        },
        "coverage": {
            "gold_eval": default_gold["coverage"],
            "v1_mixed_50": mixed_variants["seed_default"]["coverage"],
            "variants_gold_eval": {
                name: payload["coverage"] for name, payload in gold_variants.items()
            },
            "variants_mixed_50": {
                name: payload["coverage"] for name, payload in mixed_variants.items()
            },
            "mixed_50_variants": mixed_variants,
        },
        "threshold_sweep": sweep_seed,
        "threshold_sweep_corpus_pvd": sweep_corpus,
        "latency": latency,
        "pvd": seed_info,
        "corpus_pvd": corpus_info,
        "wordlist": {
            "reference_path": _display(wordlist_path),
            "reference_words": len(wordlist),
            "sha256": _sha256(wordlist_path),
            "additions_v3": _load_tsv_stats(DEFAULT_WORDLIST_ADDITIONS),
        },
        "real_corpus_evaluation": {
            "heldout_real": {
                "fixture": _display(heldout_real_path),
                "rows": len(heldout_rows),
                "labeled_real_subset_rows": len(heldout_labeled),
                "noop_subset_rows": len(heldout_noop),
                "metadata_path": _display(heldout_meta_path) if heldout_meta else None,
                "metadata_sha256": _sha256(heldout_meta_path) if heldout_meta else None,
                "label_status": label_status,
                "label_provenance": label_provenance,
                "threshold": default_threshold,
                "variants": real_variants,
                "seed_remains_default": True,
                "headline_subset": "labeled_real_subset",
                "headline_description": (
                    "Accuracy metrics (Token Accuracy, Sentence EM, CER, WER, FNR, "
                    "coverage, unresolved, top error tokens) on the labeled real held-out "
                    "Latin/mixed subset only; the no-op clean/English rows are excluded."
                ),
                "noop_subset_is_noop": True,
                "noop_subset_role": (
                    "no-op preservation only (expected == input for clean Devanagari and "
                    "pure English-heavy rows); excluded from headline accuracy"
                ),
                "noop_subset_note": (
                    "For real_devanagari and real_english_heavy rows the frozen expected "
                    "text equals the input, so their accuracy 1.0 measures clean text "
                    "being left intact and English being preserved, NOT Romanized "
                    "disambiguation accuracy. They are reported separately as noop_subset."
                ),
                "decision_note": (
                    "The real-corpus PVD and corpus context scorer are evaluated additively "
                    "and remain opt-in. The shipped default stays the synthetic seed PVD "
                    "with context scoring off (see LIMITATIONS.md and DECISIONS.md D26-D28)."
                ),
            },
            "committed_assets": {
                name: {
                    "path": _display(path),
                    "sha256": _sha256(path),
                    "bytes": path.stat().st_size,
                }
                for name, path in (
                    ("pvd_corpus_v3", corpus_pvd_path),
                    ("wordlist_additions_v3", DEFAULT_WORDLIST_ADDITIONS),
                    ("context_bigrams_v3", DEFAULT_CONTEXT_MODEL),
                    ("heldout_real_fixture", heldout_real_path),
                )
                if path.exists()
            },
        },
        "d20_collision_audit": d20,
        "speech": speech,
    }

    v1_loaded: dict[str, Any] | None = None
    if v1_report_path.exists():
        loaded = json.loads(v1_report_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            v1_loaded = loaded
    v2_loaded: dict[str, Any] | None = None
    if v2_report_path.exists():
        loaded = json.loads(v2_report_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            v2_loaded = loaded
    report["v1_baseline"] = v1_loaded
    report["v1_v2_v3_comparison"] = _build_comparison(v1_loaded, v2_loaded, report)
    report["delta_v2_v3"] = {
        "note": (
            "v2 report is benchmarks/v2_report.json at commit 7cbe6ff; v3 default path "
            "uses the same harness/fixtures. Latency is machine-dependent and measured "
            "fresh in each run."
        ),
        "v2_report": _display(v2_report_path) if v2_loaded is not None else None,
        "v2_report_sha256": _sha256(v2_report_path) if v2_loaded is not None else None,
        "metrics": {
            row["metric"]: {
                "v2": row.get("v2"),
                "v3": row.get("v3"),
                "delta": row.get("delta_v2_v3"),
            }
            for row in report["v1_v2_v3_comparison"]
            if "delta_v2_v3" in row
        },
    }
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
    """Run the v3 benchmark CLI and return a process exit code."""
    parser = argparse.ArgumentParser(
        prog="benchmark_v3.py",
        description="v3 accuracy + coverage + real-corpus + D20 + speech benchmark.",
    )
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--benchmark-sentences", type=Path, default=DEFAULT_BENCHMARK)
    parser.add_argument("--mixed-50", type=Path, default=DEFAULT_MIXED_50)
    parser.add_argument("--heldout-real", type=Path, default=DEFAULT_HELDOUT_REAL)
    parser.add_argument("--reference-wordlist", type=Path, default=DEFAULT_WORDLIST)
    parser.add_argument("--seed-pvd", type=Path, default=DEFAULT_SEED_PVD)
    parser.add_argument("--corpus-pvd", type=Path, default=DEFAULT_CORPUS_PVD)
    parser.add_argument("--speech-report", type=Path, default=DEFAULT_SPEECH_REPORT)
    parser.add_argument("--v1-report", type=Path, default=DEFAULT_V1_REPORT)
    parser.add_argument("--v2-report", type=Path, default=DEFAULT_V2_REPORT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--thresholds",
        default=",".join(f"{value:.2f}" for value in DEFAULT_THRESHOLDS),
    )
    parser.add_argument("--default-threshold", type=float, default=CONFIDENCE_THRESHOLD)
    parser.add_argument("--latency-runs", type=int, default=5)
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
            heldout_real_path=Path(args.heldout_real),
            wordlist_path=Path(args.reference_wordlist),
            seed_pvd_path=Path(args.seed_pvd),
            corpus_pvd_path=Path(args.corpus_pvd),
            speech_report_path=Path(args.speech_report),
            v1_report_path=Path(args.v1_report),
            v2_report_path=Path(args.v2_report),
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
    default = report["accuracy"]["default"]
    sys.stdout.write(
        f"v3 benchmark complete: token_acc={default['token_accuracy']} "
        f"sentence_em={default['sentence_exact_match_rate']} "
        f"cer={default['cer']} fnr={default['false_normalization_rate']} "
        f"honest_cov={default['coverage']['honest_coverage']} "
        f"-> {args.out}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
