"""Calibrate the real-corpus PVD and ship it as the v0.4.0 default PVD.

``data/pvd_corpus_v3.json`` was built with ``min_count=1``: 3,759 of its 9,685
codes are single-candidate codes that automatically receive weight 1.0, even
for tiny evidence totals. This script produces a calibrated derivative
(``nepglish_norm/data/pvd_v4.json``):

- drop candidates with count < MIN_CANDIDATE_COUNT (default 2);
- drop singleton codes whose total evidence is < MIN_SINGLETON_TOTAL (default 50);
- cap each code at MAX_CANDIDATES (15);
- smooth remaining candidate shares toward uniform with SMOOTHING_K pseudo-counts
  and renormalize so weights still sum to 1.0 within each code.

Weights remain normalized frequency shares (not calibrated probabilities); the
calibration only prevents low-evidence singleton codes from clearing the 0.70
confidence threshold. Provenance (parent SHA-256, source, license, parameters,
before/after statistics) is embedded in the output JSON. Deterministic: sorted
codes/candidates, no timestamps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "data" / "pvd_corpus_v3.json"
DEFAULT_OUT = ROOT / "nepglish_norm" / "data" / "pvd_v4.json"

VERSION = "4.0"
MIN_CANDIDATE_COUNT = 2
MIN_SINGLETON_TOTAL = 50
MAX_CANDIDATES = 15
SMOOTHING_K = 10.0
WEIGHT_DECIMALS = 6
CONFIDENCE_THRESHOLD = 0.70


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _entries_stats(entries: dict[str, list[list[Any]]]) -> dict[str, Any]:
    entries_count = 0
    singleton_codes = 0
    confident_codes = 0
    confident_singletons = 0
    for items in entries.values():
        entries_count += len(items)
        if len(items) == 1:
            singleton_codes += 1
        if items and float(items[0][1]) >= CONFIDENCE_THRESHOLD:
            confident_codes += 1
            if len(items) == 1:
                confident_singletons += 1
    code_count = len(entries)
    return {
        "codes": code_count,
        "entries": entries_count,
        "singleton_codes": singleton_codes,
        "confident_codes": confident_codes,
        "confident_singletons": confident_singletons,
        "confident_codes_excluding_singletons": confident_codes - confident_singletons,
        "confident_code_coverage": round(confident_codes / code_count, 6) if code_count else 0.0,
        "confident_code_coverage_excluding_singletons": round(
            (confident_codes - confident_singletons) / code_count, 6
        )
        if code_count
        else 0.0,
    }


def calibrate(
    entries: dict[str, list[Any]],
    *,
    min_candidate_count: int = MIN_CANDIDATE_COUNT,
    min_singleton_total: int = MIN_SINGLETON_TOTAL,
    max_candidates: int = MAX_CANDIDATES,
    smoothing_k: float = SMOOTHING_K,
) -> tuple[dict[str, list[list[Any]]], dict[str, int]]:
    """Return calibrated entries and drop/smoothing counters."""
    calibrated: dict[str, list[list[Any]]] = {}
    dropped_low_candidates = 0
    dropped_low_singletons = 0
    smoothed_codes = 0
    for code in sorted(entries):
        raw_items = entries[code]
        if not isinstance(raw_items, list):
            continue
        candidates: list[tuple[str, int]] = []
        for item in raw_items:
            if not (isinstance(item, list) and len(item) >= 2):
                continue
            word = str(item[0])
            count = int(item[2]) if len(item) >= 3 and isinstance(item[2], (int, float)) else 1
            if count < min_candidate_count:
                dropped_low_candidates += 1
                continue
            candidates.append((word, count))
        candidates = candidates[:max_candidates]
        if not candidates:
            continue
        total = sum(count for _, count in candidates)
        if len(candidates) == 1 and total < min_singleton_total:
            dropped_low_singletons += 1
            continue
        m = len(candidates)
        if m > 1:
            smoothed_codes += 1
        weights = {
            word: (count + smoothing_k / m) / (total + smoothing_k) for word, count in candidates
        }
        weight_sum = sum(weights.values())
        ordered = sorted(
            ((word, weights[word] / weight_sum, count) for word, count in candidates),
            key=lambda item: (-item[1], item[0]),
        )
        rounded_values = [round(weight, WEIGHT_DECIMALS) for _, weight, _ in ordered]
        residual = round(1.0 - sum(rounded_values), WEIGHT_DECIMALS)
        rounded_values[0] = round(rounded_values[0] + residual, WEIGHT_DECIMALS)
        rounded_pairs = [
            (word, rounded_values[index], count)
            for index, (word, _weight, count) in enumerate(ordered)
        ]
        rounded_pairs.sort(key=lambda item: (-item[1], item[0]))
        calibrated[code] = [[word, value, count] for word, value, count in rounded_pairs]
    counters = {
        "dropped_candidates_below_min_count": dropped_low_candidates,
        "dropped_low_evidence_singleton_codes": dropped_low_singletons,
        "codes_with_uniform_smoothing": smoothed_codes,
    }
    return calibrated, counters


def build_payload(
    input_path: Path,
    *,
    min_candidate_count: int = MIN_CANDIDATE_COUNT,
    min_singleton_total: int = MIN_SINGLETON_TOTAL,
    max_candidates: int = MAX_CANDIDATES,
    smoothing_k: float = SMOOTHING_K,
) -> dict[str, Any]:
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), dict):
        raise ValueError(f"{input_path}: invalid PVD JSON")
    raw_entries = {
        str(code): items for code, items in payload["entries"].items() if isinstance(items, list)
    }
    calibrated, counters = calibrate(
        raw_entries,
        min_candidate_count=min_candidate_count,
        min_singleton_total=min_singleton_total,
        max_candidates=max_candidates,
        smoothing_k=smoothing_k,
    )
    parent_source = str(payload.get("source", ""))
    parent_license = str(payload.get("license", ""))
    return {
        "version": VERSION,
        "generated_by": "scripts/calibrate_pvd_v4.py",
        "source": (
            "Calibrated real-corpus PVD v4.0 (default): derivative of data/pvd_corpus_v3.json "
            "with low-evidence singletons/candidates filtered and smoothed weights; "
            "definitions re-use the parent v3.0 definitions "
            "(seed PVD remains available as synthetic prior, not default). "
            f"Parent source: {parent_source}"
        ),
        "license": parent_license or "CC BY-SA 4.0 (derived frequency data)",
        "is_calibrated_corpus_pvd": True,
        "calibration": {
            "parent_path": _display(input_path),
            "parent_sha256": _sha256(input_path),
            "parent_version": payload.get("version"),
            "min_candidate_count": min_candidate_count,
            "min_singleton_total": min_singleton_total,
            "max_candidates": max_candidates,
            "smoothing_k": smoothing_k,
            "weight_decimals": WEIGHT_DECIMALS,
            "confidence_threshold": CONFIDENCE_THRESHOLD,
            "note": (
                "Weights are normalized frequency shares after uniform smoothing; this is not "
                "a calibrated probability. Singleton codes with total evidence below "
                "min_singleton_total are dropped so they cannot auto-resolve at weight 1.0."
            ),
        },
        "stats": {
            "before": _entries_stats(
                {
                    code: [list(item) for item in items if isinstance(item, list)]
                    for code, items in raw_entries.items()
                }
            ),
            "after": _entries_stats(calibrated),
            "changes": counters,
        },
        "entries": calibrated,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="calibrate_pvd_v4.py",
        description="Calibrate the real-corpus PVD (drop weak singletons, smooth weights).",
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-candidate-count", type=int, default=MIN_CANDIDATE_COUNT)
    parser.add_argument("--min-singleton-total", type=int, default=MIN_SINGLETON_TOTAL)
    parser.add_argument("--max-candidates", type=int, default=MAX_CANDIDATES)
    parser.add_argument("--smoothing-k", type=float, default=SMOOTHING_K)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    try:
        if args.min_candidate_count < 1 or args.min_singleton_total < 0 or args.max_candidates < 1:
            raise ValueError("invalid calibration parameters")
        if args.smoothing_k < 0:
            raise ValueError("--smoothing-k must be >= 0")
        payload = build_payload(
            Path(args.input),
            min_candidate_count=int(args.min_candidate_count),
            min_singleton_total=int(args.min_singleton_total),
            max_candidates=int(args.max_candidates),
            smoothing_k=float(args.smoothing_k),
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    stats = payload["stats"]
    sys.stdout.write(
        f"Calibrated PVD: {stats['before']['codes']} -> {stats['after']['codes']} codes; "
        f"entries {stats['before']['entries']} -> {stats['after']['entries']}; "
        f"confident {stats['before']['confident_codes']} -> {stats['after']['confident_codes']} "
        f"(singletons {stats['after']['singleton_codes']}) -> {args.out}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
