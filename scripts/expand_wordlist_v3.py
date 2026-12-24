"""Expand the English guard from observed false-positive English tokens (v0.3.0).

Scans the bounded real-corpus intake (excluding the SHA-256 holdout rows) for
Latin tokens that are not currently in the English wordlist, have an observed
conversion to Devanagari under the seed PVD and/or the real-corpus PVD
(``data/pvd_corpus_v3.json``), and are attested English words (FrequencyWords
en_50k, CC-BY-SA-4.0). A curated allowlist of clearly-English observed false
positives is written to ``data/wordlist_additions_v3.tsv`` with per-token
provenance, and missing tokens are appended to
``nepglish_norm/data/english_wordlist.txt``.

Only tokens in the curated allowlist are added; the script asserts each one is
actually observed in the real corpus and convertible (so no invented entries).
Reproducible: no timestamps, sorted output, idempotent wordlist updates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.tokenizer import tokenize
from nepglish_norm.variant_dictionary import DEFAULT_SEED_PATH, VariantDictionary

ROOT = Path(__file__).resolve().parent.parent
RAW_CORPUS = ROOT / "data" / "raw" / "corpus"
WORDLIST_PATH = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
CORPUS_PVD_PATH = ROOT / "data" / "pvd_corpus_v3.json"
ADDITIONS_PATH = ROOT / "data" / "wordlist_additions_v3.tsv"

# Curated from the observed converted-token table in the real corpus (training
# split only) after reviewing against FrequencyWords ranks and shuddha output.
# Each token is verified by the script to be observed and convertible.
CURATED_OBSERVED_FALSE_POSITIVES: tuple[str, ...] = (
    "add",
    "beauty",
    "bless",
    "bro",
    "comment",
    "copy",
    "cricket",
    "dr",
    "east",
    "fail",
    "fake",
    "famous",
    "fan",
    "hats",
    "heaven",
    "india",
    "indian",
    "km",
    "korean",
    "leader",
    "legend",
    "log",
    "lots",
    "match",
    "media",
    "minister",
    "mr",
    "prank",
    "protest",
    "rip",
    "rs",
    "rupees",
    "series",
    "shop",
    "super",
    "touching",
    "tour",
    "type",
    "videos",
    "view",
    "views",
    "vibe",
    "vocal",
    "west",
    "wishes",
    "wow",
    "youth",
    "youtube",
)


def _english_ranks(path: Path) -> dict[str, int]:
    """Return token -> frequency rank from FrequencyWords en_50k (alpha only)."""
    ranks: dict[str, int] = {}
    for rank, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        parts = line.split()
        if len(parts) == 2 and parts[0].isascii() and parts[0].isalpha():
            ranks.setdefault(parts[0].lower(), rank)
    return ranks


def _scan_observed(
    sample_path: Path, seed_pvd: VariantDictionary, corpus_pvd: VariantDictionary
) -> tuple[Counter[str], dict[str, Counter[str]], dict[str, Counter[str]]]:
    """Scan real Latin/mixed rows (train only) for token counts and conversions."""
    token_counts: Counter[str] = Counter()
    seed_conversions: dict[str, Counter[str]] = {}
    corpus_conversions: dict[str, Counter[str]] = {}
    with sample_path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            script = str(row.get("script", ""))
            if script not in {"latin", "mixed"}:
                continue
            text = str(row.get("text", ""))
            key = f"{row.get('row_group')}:{row.get('row_index')}:{text}"
            if hashlib.sha256(key.encode("utf-8")).hexdigest().startswith("00"):
                continue
            for token in tokenize(text):
                if token.script != "latin":
                    continue
                low = token.text.lower().replace("\u2019", "'")
                if not (low.isascii() and low.isalpha() and 2 <= len(low) <= 24):
                    continue
                token_counts[low] += 1
                code = phonetic_code(low)
                if not code:
                    continue
                for pvd, store in ((seed_pvd, seed_conversions), (corpus_pvd, corpus_conversions)):
                    candidates = pvd.lookup(code)
                    if candidates and candidates[0][1] >= 0.70:
                        bucket = store.setdefault(low, Counter())
                        bucket[candidates[0][0]] += 1
    return token_counts, seed_conversions, corpus_conversions


def main(argv: list[str] | None = None) -> int:
    """Validate curated additions against real corpus observations and update files."""
    parser = argparse.ArgumentParser(
        prog="expand_wordlist_v3.py",
        description="Expand the English guard from observed real-corpus false positives.",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_CORPUS)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST_PATH)
    parser.add_argument("--corpus-pvd", type=Path, default=CORPUS_PVD_PATH)
    parser.add_argument("--additions-out", type=Path, default=ADDITIONS_PATH)
    args = parser.parse_args(argv)
    raw_dir = Path(args.raw_dir)
    try:
        ranks = _english_ranks(raw_dir / "en_50k.txt")
        seed_pvd = VariantDictionary.load(DEFAULT_SEED_PATH)
        corpus_pvd = VariantDictionary.load(Path(args.corpus_pvd))
        token_counts, seed_conv, corpus_conv = _scan_observed(
            raw_dir / "nepali_corpus_sample.jsonl", seed_pvd, corpus_pvd
        )
        wordlist_path = Path(args.wordlist)
        lines = wordlist_path.read_text(encoding="utf-8").splitlines()
        header = [line for line in lines if line.startswith("#")]
        existing = {
            line.strip().lower() for line in lines if line.strip() and not line.startswith("#")
        }
        rows: list[tuple[str, int, int, int, str, str]] = []
        missing: list[str] = []
        for token in CURATED_OBSERVED_FALSE_POSITIVES:
            total = token_counts.get(token, 0)
            seed_bucket = seed_conv.get(token, Counter())
            corpus_bucket = corpus_conv.get(token, Counter())
            seed_count = sum(seed_bucket.values())
            corpus_count = sum(corpus_bucket.values())
            observed = max(seed_count, corpus_count)
            if observed <= 0 or total <= 0:
                raise ValueError(
                    f"curated token {token!r} was not observed as converted in real corpus"
                )
            top_seed = seed_bucket.most_common(1)[0][0] if seed_bucket else "-"
            top_corpus = corpus_bucket.most_common(1)[0][0] if corpus_bucket else "-"
            observed_dev = top_seed if top_seed != "-" else top_corpus
            rank = ranks.get(token, 0)
            if rank == 0:
                raise ValueError(f"curated token {token!r} is not in FrequencyWords en_50k")
            rows.append(
                (
                    token,
                    observed,
                    total,
                    rank,
                    observed_dev,
                    f"seed={seed_count};corpus_pvd={corpus_count};converted_to={top_seed}|{top_corpus}",
                )
            )
            if token not in existing:
                missing.append(token)
        additions_path = Path(args.additions_out)
        additions_path.parent.mkdir(parents=True, exist_ok=True)
        out_lines = [
            "# nepglish_norm v0.3.0 English guard additions from observed real-corpus "
            "false positives",
            "# Provenance: Boredoom17/Nepali-Corpus bounded intake (YouTube comments "
            "CC BY 4.0, Wikipedia CC BY-SA 4.0, IRIISNEPAL MIT); English membership "
            "checked against hermitdave/FrequencyWords en_50k (CC-BY-SA-4.0); SHA-256 "
            "holdout rows excluded.",
            "# Columns: token<TAB>observed_converted_count<TAB>total_observed_count"
            "<TAB>frequency_rank<TAB>observed_devanagari<TAB>conversion_rules",
        ]
        for token, observed, total, rank, observed_dev, rules in sorted(rows):
            out_lines.append(f"{token}\t{observed}\t{total}\t{rank}\t{observed_dev}\t{rules}")
        additions_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")
        if missing:
            new_words = sorted(existing | set(missing))
            new_header = []
            for line in header:
                if line.startswith("#   Cutoff:"):
                    new_header.append(
                        "#   Cutoff: frequency rank 1000 for the base; "
                        f"v3 total {len(new_words):,} words."
                    )
                elif line.startswith("#   Growable:"):
                    new_header.append(
                        "#   v3 addition batch: observed false-positive English tokens "
                        "from real corpus"
                    )
                    new_header.append("#         (provenance: data/wordlist_additions_v3.tsv).")
                    new_header.append(line)
                else:
                    new_header.append(line)
            wordlist_path.write_text(
                "\n".join(new_header) + "\n\n" + "\n".join(new_words) + "\n",
                encoding="utf-8",
                newline="\n",
            )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(
        f"Validated {len(rows)} observed false-positive English tokens; "
        f"added {len(missing)} new tokens; wrote {additions_path}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
