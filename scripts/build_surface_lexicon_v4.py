"""Build the shipped v0.4.0 surface lexicon (``surface_lexicon_v4.json``).

The v1-v3 pipeline looks up candidates only by ``phonetic_code``, which
necessarily collapses different Romanized spellings (e.g. ``lai``/``le``,
``ta``/``tatha``, ``geet``/``git``/``ghata``, ``tyo``/``thiyo``). This builder
adds an exact-spelling surface layer, trained on the non-holdout training rows
of the bounded real-corpus intake, with three ordered sources:

1. Hand-curated overrides (``scripts/surface_overrides_v4.tsv``, MIT).
2. Exact seed variants from ``scripts/seed_words.tsv``. A variant mapped to a
   single seed word is resolved at weight 1.0; ambiguous seed variants (``ma``,
   ``pani``, ...) keep their seed prior distribution and stay below threshold.
3. ``shuddha.roman_to_unicode`` conversion of observed training Latin tokens,
   accepted only if the Devanagari result is validated (Brihat headword or
   observed Devanagari frequency >= 5). Canonical spelling is normalized with
   standard seed forms (edit distance 1, same phonetic code) and a small
   explicit map/suffix rule; conversions dwarfed by a better-attested corpus
   PVD candidate are corrected or skipped so the code fallback handles them.

Provenance and input hashes are embedded in the output JSON. Deterministic: no
timestamps, sorted keys, holdout rows excluded via the SHA-256 prefix-00
predicate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import shuddha

from nepglish_norm.phonetic_code import phonetic_code

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_corpus_pairs_v3 import collect_corpus, load_brihat_words  # noqa: E402

RAW_CORPUS = ROOT / "data" / "raw" / "corpus"
DEFAULT_OVERRIDES = ROOT / "scripts" / "surface_overrides_v4.tsv"
DEFAULT_SEED_WORDS = ROOT / "scripts" / "seed_words.tsv"
DEFAULT_SEED_PVD = ROOT / "nepglish_norm" / "data" / "seed_pvd.json"
DEFAULT_CORPUS_PVD = ROOT / "data" / "pvd_corpus_v3.json"
DEFAULT_BRIHAT = RAW_CORPUS / "brihat_sabdakosh.json.gz"
DEFAULT_OUT = ROOT / "nepglish_norm" / "data" / "surface_lexicon_v4.json"

VERSION = "1.0"
MIN_SURFACE_ROMAN = 2
MIN_DEV_VALIDATION = 5
MAX_RELATIVE_DEVIATION = 5
MAX_DOMINANCE_RATIO = 10
DOMINANCE_DEV_CEILING = 20
DEVA_MIN = "\u0900"
DEVA_MAX = "\u097f"

CANONICAL_EXACT: dict[str, str] = {
    "अरु": "अरू",
    "ठिक": "ठीक",
    "ठिकै": "ठीकै",
    "येस्तो": "यस्तो",
    "येस्तै": "यस्तै",
    "जत्ति": "जति",
}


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


def _is_deva_word(text: str) -> bool:
    return bool(text) and all(DEVA_MIN <= ch <= DEVA_MAX for ch in text)


def levenshtein(a: str, b: str) -> int:
    """Return character edit distance between a and b."""
    if a == b:
        return 0
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def canonicalize(word: str) -> str:
    """Apply standard-spelling normalization to a Roman-derived Devanagari word."""
    if word in CANONICAL_EXACT:
        return CANONICAL_EXACT[word]
    if word.endswith("हरु"):
        return word[:-3] + "हरू"
    return word


def convert_roman(token: str) -> str | None:
    """Convert a Roman token via shuddha, returning a single Devanagari token."""
    try:
        converted = shuddha.roman_to_unicode(token).strip()
    except Exception:
        return None
    if _is_deva_word(converted):
        return converted
    return None


def load_overrides(path: Path) -> dict[str, str]:
    """Read curated token->Devanagari overrides TSV."""
    overrides: dict[str, str] = {}
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 4:
            raise ValueError(f"{path}:{line_number}: expected 4 tab-separated columns")
        token, word, reason, source = (part.strip() for part in parts)
        if not token or not word or not _is_deva_word(word) or not reason or not source:
            raise ValueError(f"{path}:{line_number}: invalid override row")
        low = token.lower()
        if low in overrides and overrides[low] != word:
            raise ValueError(f"{path}:{line_number}: conflicting override for {low!r}")
        overrides[low] = word
    return overrides


def load_seed_variants(path: Path) -> dict[str, list[tuple[str, int]]]:
    """Return Roman variant -> [(canonical_word, count), ...] from seed_words.tsv."""
    variants: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 4:
            raise ValueError(f"{path}:{line_number}: expected 4 tab-separated columns")
        devanagari, romanized, count_text, _category = (part.strip() for part in parts)
        count = int(count_text)
        for variant in romanized.split("|"):
            low = variant.strip().lower()
            if low:
                variants[low].append((devanagari, count))
    return variants


def load_pvd_entries(path: Path) -> dict[str, list[Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), dict):
        raise ValueError(f"{path}: invalid PVD JSON")
    entries = payload["entries"]
    return {str(code): list(items) for code, items in entries.items() if isinstance(items, list)}


def build_surface(
    *,
    roman_counts: Counter[str],
    dev_counts: Counter[str],
    brihat_words: frozenset[str],
    seed_variants: dict[str, list[tuple[str, int]]],
    overrides: dict[str, str],
    corpus_entries: dict[str, list[Any]],
    min_roman: int = MIN_SURFACE_ROMAN,
) -> tuple[dict[str, list[list[Any]]], dict[str, int]]:
    """Build deterministic surface token -> [[word, weight, count], ...] entries."""
    surface: dict[str, list[list[Any]]] = {}
    stats = Counter({"overrides": 0, "seed_unique": 0, "seed_ambiguous": 0, "corpus_shuddha": 0})
    for token, word in sorted(overrides.items()):
        surface[token] = [[word, 1.0, 1000]]
        stats["overrides"] += 1

    for token, pairs in sorted(seed_variants.items()):
        if token in surface:
            continue
        words = {word for word, _ in pairs}
        if len(words) == 1:
            word, count = pairs[0]
            surface[token] = [[word, 1.0, count]]
            stats["seed_unique"] += 1
        else:
            counts: Counter[str] = Counter()
            for word, count in pairs:
                counts[word] += count
            total = sum(counts.values())
            ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            surface[token] = [[w, round(c / total, 6), c] for w, c in ordered]
            stats["seed_ambiguous"] += 1

    top_by_code: dict[str, tuple[str, float, int]] = {}
    for code, items in corpus_entries.items():
        if items:
            first = items[0]
            if isinstance(first, list) and len(first) >= 2:
                top_by_code[code] = (
                    str(first[0]),
                    float(first[1]),
                    int(first[2]) if len(first) > 2 else 0,
                )

    seed_by_code: dict[str, set[str]] = defaultdict(set)
    for token, pairs in seed_variants.items():
        del token
        for word, _ in pairs:
            seed_by_code[phonetic_code(word)].add(word)

    for token in sorted(roman_counts):
        freq = roman_counts[token]
        if token in surface or freq < min_roman:
            continue
        if not (token.isascii() and token.isalpha() and 2 <= len(token) <= 24):
            continue
        converted = convert_roman(token)
        if converted is None:
            continue
        code = phonetic_code(token)
        seed_candidates = seed_by_code.get(code, set())
        if converted not in seed_candidates:
            close_seed = [word for word in seed_candidates if levenshtein(converted, word) <= 1]
            if len(close_seed) == 1:
                converted = close_seed[0]
        converted = canonicalize(converted)
        top = top_by_code.get(code)
        if top is not None:
            top_word, _top_weight, top_count = top
            converted_dev = dev_counts.get(converted, 0)
            top_dev = dev_counts.get(top_word, 0)
            top_word_c = canonicalize(top_word)
            if (
                top_word_c != converted
                and levenshtein(converted, top_word_c) <= 1
                and top_dev >= MAX_RELATIVE_DEVIATION * max(converted_dev, 1)
            ):
                converted = top_word_c
            elif (
                top_dev > MAX_DOMINANCE_RATIO * max(converted_dev, 1)
                and converted_dev < DOMINANCE_DEV_CEILING
            ):
                continue
        if not (converted in brihat_words or dev_counts.get(converted, 0) >= MIN_DEV_VALIDATION):
            continue
        surface[token] = [[converted, 1.0, freq]]
        stats["corpus_shuddha"] += 1
    return surface, dict(stats)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build_surface_lexicon_v4.py",
        description="Build the v0.4.0 exact-spelling surface lexicon from training corpus data.",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_CORPUS)
    parser.add_argument("--overrides", type=Path, default=DEFAULT_OVERRIDES)
    parser.add_argument("--seed-words", type=Path, default=DEFAULT_SEED_WORDS)
    parser.add_argument("--seed-pvd", type=Path, default=DEFAULT_SEED_PVD)
    parser.add_argument("--corpus-pvd", type=Path, default=DEFAULT_CORPUS_PVD)
    parser.add_argument("--brihat", type=Path, default=DEFAULT_BRIHAT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-roman", type=int, default=MIN_SURFACE_ROMAN)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    raw_dir = Path(args.raw_dir)
    try:
        if args.min_roman < 1:
            raise ValueError("--min-roman must be >= 1")
        brihat_words = load_brihat_words(Path(args.brihat))
        dev_counts, roman_counts, _holdout_rows, corpus_stats = collect_corpus(
            raw_dir / "nepali_corpus_sample.jsonl",
            raw_dir / "slr54_utt_spk_text.tsv",
            brihat_words,
        )
        seed_variants = load_seed_variants(Path(args.seed_words))
        overrides = load_overrides(Path(args.overrides))
        corpus_entries = load_pvd_entries(Path(args.corpus_pvd))
        surface, build_stats = build_surface(
            roman_counts=roman_counts,
            dev_counts=dev_counts,
            brihat_words=brihat_words,
            seed_variants=seed_variants,
            overrides=overrides,
            corpus_entries=corpus_entries,
            min_roman=int(args.min_roman),
        )
        payload: dict[str, Any] = {
            "version": VERSION,
            "generated_by": "scripts/build_surface_lexicon_v4.py",
            "source": (
                "Real-corpus exact-spelling surface lexicon v0.4.0: curated overrides + "
                "seed variant mappings + shuddha conversions of non-holdout training "
                "corpus Romanized tokens validated against Brihat/Devanagari frequencies"
            ),
            "license": (
                "CC BY-SA 4.0 derived statistics; curated overrides and seed words MIT; "
                "source corpora attribution in data/raw/PROVENANCE.md"
            ),
            "method": {
                "min_surface_roman": int(args.min_roman),
                "min_dev_validation": MIN_DEV_VALIDATION,
                "canonical_exact": CANONICAL_EXACT,
                "plural_suffix_rule": "हरु -> हरू",
                "relative_deviation_threshold": MAX_RELATIVE_DEVIATION,
                "dominance_ratio": MAX_DOMINANCE_RATIO,
                "dominance_dev_ceiling": DOMINANCE_DEV_CEILING,
                "holdout_excluded": True,
            },
            "counts": {
                "tokens": len(surface),
                **build_stats,
                "seed_variant_types": len(seed_variants),
                "training_rows": corpus_stats["train_rows"],
                "training_roman_tokens": corpus_stats["roman_tokens_total"],
                "training_dev_tokens": corpus_stats["dev_tokens_total"],
            },
            "inputs": {
                "overrides": {
                    "path": _display(Path(args.overrides)),
                    "sha256": _sha256(Path(args.overrides)),
                },
                "seed_words": {
                    "path": _display(Path(args.seed_words)),
                    "sha256": _sha256(Path(args.seed_words)),
                },
                "seed_pvd": {
                    "path": _display(Path(args.seed_pvd)),
                    "sha256": _sha256(Path(args.seed_pvd)),
                },
                "corpus_pvd_v3": {
                    "path": _display(Path(args.corpus_pvd)),
                    "sha256": _sha256(Path(args.corpus_pvd)),
                },
                "brihat": {
                    "path": _display(Path(args.brihat)),
                    "sha256": _sha256(Path(args.brihat)),
                },
                "corpus_rows_total": corpus_stats["rows_total"],
                "holdout_rows_excluded": corpus_stats["holdout_rows"],
            },
            "entries": surface,
        }
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(f"Wrote {len(surface)} surface entries ({dict(build_stats)}) -> {args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
