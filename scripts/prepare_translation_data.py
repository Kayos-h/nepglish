"""Prepare bounded Nepali-English parallel data for LoRA fine-tuning.

Sources:
  * OPUS-100 en-ne (Helsinki-NLP/opus-100, accessible mirror; dataset card
    license listed as "unknown" — local non-commercial research use only, raw
    files gitignored): validation + test splits (2,000 + 2,000 rows) plus a
    deterministic stride sample of the train split.
  * Curated domain pairs (banking/chat/shop ledger) from
    data/translation_domain_pairs.tsv (MIT/CC0 authored for this project).

Held-out guard: any pair whose source or target matches an input/expected text
from Real53 (tests/fixtures/heldout_real_v3.jsonl) or gold_eval_v2
(tests/fixtures/gold_eval_v2.jsonl) is excluded and the overlap count is
asserted to be zero; those fixtures are never used for training.

Run:
    python scripts/prepare_translation_data.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq  # type: ignore[import-untyped]
from huggingface_hub import HfApi, hf_hub_download

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "translation"
DERIVED_DIR = ROOT / "data" / "derived"
DEFAULT_DOMAIN_PAIRS = ROOT / "data" / "translation_domain_pairs.tsv"
DEFAULT_OUTPUT = DERIVED_DIR / "translation_train.tsv"
DEFAULT_MANIFEST = DERIVED_DIR / "translation_train_manifest.json"

OPUS_REPO = "Helsinki-NLP/opus-100"
OPUS_CONFIG = "en-ne"
OPUS_FILES = {
    "validation": "en-ne/validation-00000-of-00001.parquet",
    "test": "en-ne/test-00000-of-00001.parquet",
    "train": "en-ne/train-00000-of-00001.parquet",
}
REAL53_PATH = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
GOLD_PATH = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
TRAIN_STRIDE = 100
MAX_TRAIN_PAIRS = 3000
MIN_CHARS = 2
MAX_CHARS = 200


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _count_rows(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def _is_clean_pair(source: str, target: str) -> bool:
    """Conservative quality/length filter for official parallel data."""
    source = source.strip()
    target = target.strip()
    if not (MIN_CHARS <= len(source) <= MAX_CHARS and MIN_CHARS <= len(target) <= MAX_CHARS):
        return False
    if source == target:
        return False
    if not any(char.isalpha() for char in source):
        return False
    if not any("a" <= char.lower() <= "z" for char in target):
        return False
    bad_tokens = ("http://", "https://", "www.", "<", ">", "{", "}", "|", "\\", "@")
    if any(token in source or token in target for token in bad_tokens):
        return False
    if "%1" in source or "%1" in target:
        return False
    return True


def _heldout_texts() -> set[str]:
    """Collect Real53 + gold_eval_v2 inputs/expected as exact held-out strings."""
    texts: set[str] = set()
    for path in (REAL53_PATH, GOLD_PATH):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                continue
            for key in ("input", "expected", "text"):
                value = payload.get(key)
                if isinstance(value, str):
                    texts.add(value.strip())
    return texts


def _load_opus_split(path: Path) -> list[tuple[str, str]]:
    """Load (Nepali source, English target) pairs from an OPUS-100 parquet file."""
    table = pq.read_table(path)
    rows = table.to_pylist()
    pairs: list[tuple[str, str]] = []
    for row in rows:
        translation = row.get("translation") if isinstance(row, dict) else None
        if not isinstance(translation, dict):
            continue
        source = translation.get("ne")
        target = translation.get("en")
        if isinstance(source, str) and isinstance(target, str):
            pairs.append((source.strip(), target.strip()))
    return pairs


def _download_opus() -> tuple[dict[str, Path], dict[str, Any]]:
    """Download bounded OPUS-100 en-ne files into data/raw/translation."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    info = HfApi().dataset_info(OPUS_REPO)
    revision = str(info.sha)
    local_paths: dict[str, Path] = {}
    file_records: list[dict[str, Any]] = []
    for split, filename in OPUS_FILES.items():
        local_name = f"opus100_{OPUS_CONFIG}_{split}.parquet"
        destination = RAW_DIR / local_name
        if not destination.exists():
            cached = hf_hub_download(
                OPUS_REPO, filename, repo_type="dataset", revision=revision
            )
            shutil.copyfile(cached, destination)
        local_paths[split] = destination
        file_records.append(
            {
                "split": split,
                "repo_file": filename,
                "url": (
                    f"https://huggingface.co/datasets/{OPUS_REPO}/resolve/"
                    f"{revision}/{filename}"
                ),
                "local_path": str(destination.relative_to(ROOT)),
                "bytes": destination.stat().st_size,
                "sha256": _sha256(destination),
            }
        )
    intake = {
        "repo": OPUS_REPO,
        "config": OPUS_CONFIG,
        "revision": revision,
        "license": (
            "dataset card lists 'unknown' (OPUS-derived; local non-commercial "
            "research use only)"
        ),
        "files": file_records,
    }
    (RAW_DIR / "opus100_intake_manifest.json").write_text(
        json.dumps(intake, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return local_paths, intake


def _load_domain_pairs(path: Path) -> list[tuple[str, str]]:
    """Load curated domain pairs from a two-column TSV."""
    pairs: list[tuple[str, str]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 2:
            raise ValueError(f"invalid domain TSV line {line_number}: expected 2 columns")
        source, target = parts[0].strip(), parts[1].strip()
        if source and target:
            pairs.append((source, target))
    return pairs


def _collect_pairs(
    *,
    domain_pairs_path: Path,
    max_opus_train: int = MAX_TRAIN_PAIRS,
    train_stride: int = TRAIN_STRIDE,
) -> tuple[list[tuple[str, str, str]], dict[str, Any]]:
    """Build the deduplicated, held-out-safe training pair list + manifest."""
    opus_paths, intake = _download_opus()
    heldout = _heldout_texts()
    domain_pairs = _load_domain_pairs(domain_pairs_path)
    candidates: list[tuple[str, str, str]] = [
        (source, target, "domain_curated") for source, target in domain_pairs
    ]

    validation_pairs = _load_opus_split(opus_paths["validation"])
    test_pairs = _load_opus_split(opus_paths["test"])
    train_all = _load_opus_split(opus_paths["train"])
    train_sample = train_all[::train_stride][: max(0, max_opus_train)]

    for label, pairs in (
        ("opus_validation", validation_pairs),
        ("opus_test", test_pairs),
        ("opus_train_sample", train_sample),
    ):
        for source, target in pairs:
            if _is_clean_pair(source, target):
                candidates.append((source, target, label))

    seen: set[tuple[str, str]] = set()
    final_pairs: list[tuple[str, str, str]] = []
    dropped_heldout = 0
    dropped_duplicates = 0
    dropped_unclean = 0
    dataset_counts: dict[str, int] = {}
    for source, target, origin in candidates:
        if not _is_clean_pair(source, target):
            dropped_unclean += 1
            continue
        if source in heldout or target in heldout:
            dropped_heldout += 1
            continue
        key = (source, target)
        if key in seen:
            dropped_duplicates += 1
            continue
        seen.add(key)
        final_pairs.append((source, target, origin))
        dataset_counts[origin] = dataset_counts.get(origin, 0) + 1

    manifest: dict[str, Any] = {
        "generated_by": "scripts/prepare_translation_data.py",
        "output_pairs": len(final_pairs),
        "dataset_counts": dataset_counts,
        "sources": {
            "opus100": intake,
            "domain_curated": {
                "path": str(domain_pairs_path.relative_to(ROOT)),
                "rows": len(domain_pairs),
                "license": "MIT/CC0 (authored for this project)",
                "sha256": _sha256(domain_pairs_path),
            },
        },
        "filters": {
            "min_chars": MIN_CHARS,
            "max_chars": MAX_CHARS,
            "train_stride": train_stride,
            "max_opus_train_sample": max_opus_train,
            "dropped_heldout_overlap": dropped_heldout,
            "dropped_duplicates": dropped_duplicates,
            "dropped_unclean": dropped_unclean,
            "heldout_real53_rows": _count_rows(REAL53_PATH),
            "heldout_gold_rows": _count_rows(GOLD_PATH),
            "heldout_fixtures_used_for_training": False,
        },
    }
    return final_pairs, manifest


def write_training_data(
    *,
    domain_pairs_path: Path = DEFAULT_DOMAIN_PAIRS,
    output_path: Path = DEFAULT_OUTPUT,
    manifest_path: Path = DEFAULT_MANIFEST,
    max_opus_train: int = MAX_TRAIN_PAIRS,
    train_stride: int = TRAIN_STRIDE,
) -> dict[str, Any]:
    """Create the training TSV and manifest; return the manifest."""
    pairs, manifest = _collect_pairs(
        domain_pairs_path=domain_pairs_path,
        max_opus_train=max_opus_train,
        train_stride=train_stride,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["source\ttarget\torigin"]
    for source, target, origin in pairs:
        lines.append(f"{source}\t{target}\t{origin}")
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest["output_file"] = str(output_path.relative_to(ROOT))
    manifest["output_sha256"] = _sha256(output_path)
    manifest["output_bytes"] = output_path.stat().st_size
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prepare_translation_data.py",
        description="Prepare bounded OPUS-100 + curated domain pairs for NLLB LoRA.",
    )
    parser.add_argument("--domain-pairs", type=Path, default=DEFAULT_DOMAIN_PAIRS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--max-opus-train", type=int, default=MAX_TRAIN_PAIRS)
    parser.add_argument("--train-stride", type=int, default=TRAIN_STRIDE)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    manifest = write_training_data(
        domain_pairs_path=Path(args.domain_pairs),
        output_path=Path(args.output),
        manifest_path=Path(args.manifest),
        max_opus_train=int(args.max_opus_train),
        train_stride=int(args.train_stride),
    )
    sys.stdout.write(
        f"translation training pairs: {manifest['output_pairs']} -> {manifest['output_file']}\n"
        f"datasets: {manifest['dataset_counts']}\n"
        f"heldout overlap dropped: {manifest['filters']['dropped_heldout_overlap']}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
