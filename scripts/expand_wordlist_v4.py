"""Expand the English guard with a v0.4.0 observed-English batch.

Reads the vetted candidate list ``scripts/wordlist_v4_candidates.txt`` and
verifies every token against the bounded real-corpus training split (SHA-256
holdout rows excluded) and FrequencyWords en_50k ranks. Writes per-token
provenance to ``data/wordlist_additions_v4.tsv`` and appends missing lowercase
tokens to ``nepglish_norm/data/english_wordlist.txt``.

The candidate list is reproducible from the training corpus with the documented
rule: lowercase ASCII alpha token length 4-20, observed in training rows at
least 10 times, FrequencyWords en_50k rank <= 25000, not a seed variant, not in
the Nepali blocklist, and shuddha conversion not a high-frequency Devanagari
form (>=20 observed occurrences), plus a curated allowlist of observed English
slang/brand/loan tokens. Every candidate must be observed in the real corpus;
no token is invented. Deterministic: sorted output, no timestamps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import shuddha

from nepglish_norm.tokenizer import tokenize

ROOT = Path(__file__).resolve().parent.parent
RAW_CORPUS = ROOT / "data" / "raw" / "corpus"
WORDLIST_PATH = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
CANDIDATES_PATH = ROOT / "scripts" / "wordlist_v4_candidates.txt"
ADDITIONS_PATH = ROOT / "data" / "wordlist_additions_v4.tsv"
HOLDOUT_PREFIX = "00"

MANUAL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "plz",
        "artist",
        "kitchen",
        "skip",
        "songs",
        "uploaded",
        "playlist",
        "pranks",
        "tiktok",
        "trending",
        "insta",
        "facebook",
        "positive",
        "language",
        "western",
        "musician",
        "natural",
        "vocalist",
        "style",
        "youtuber",
        "boxoffice",
        "album",
        "steel",
        "wheels",
        "vlog",
        "comedy",
        "singer",
        "acting",
        "lyrics",
        "awesome",
        "comments",
        "male",
        "female",
        "dont",
        "thats",
    }
)


def _english_ranks(path: Path) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for rank, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        parts = line.split()
        if len(parts) == 2 and parts[0].isascii() and parts[0].isalpha():
            ranks.setdefault(parts[0].lower(), rank)
    return ranks


def load_candidates(path: Path) -> list[str]:
    """Read candidate tokens (one per line, # comments ignored)."""
    tokens: list[str] = []
    seen: set[str] = set()
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if not (low.isascii() and low.isalpha() and 2 <= len(low) <= 24):
            raise ValueError(f"{path}:{line_number}: invalid candidate token {line!r}")
        if low in seen:
            raise ValueError(f"{path}:{line_number}: duplicate candidate token {low!r}")
        seen.add(low)
        tokens.append(low)
    if not tokens:
        raise ValueError(f"{path}: no candidate tokens")
    return sorted(tokens)


def scan_training_latin(sample_path: Path) -> tuple[Counter[str], int]:
    """Count all lowercase Latin tokens in training latin/mixed rows (holdout excluded)."""
    counts: Counter[str] = Counter()
    scanned_rows = 0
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
            if hashlib.sha256(key.encode("utf-8")).hexdigest().startswith(HOLDOUT_PREFIX):
                continue
            scanned_rows += 1
            for token in tokenize(text):
                if token.script != "latin":
                    continue
                low = token.text.lower().replace("\u2019", "'")
                if low.isascii() and low.isalpha() and 2 <= len(low) <= 24:
                    counts[low] += 1
    return counts, scanned_rows


def _shuddha_attempt(token: str) -> str:
    try:
        converted = shuddha.roman_to_unicode(token).strip()
    except Exception:
        return "-"
    if converted and all("\u0900" <= ch <= "\u097f" for ch in converted):
        return converted
    return "-"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="expand_wordlist_v4.py",
        description="Validate and apply the v0.4.0 observed-English guard batch.",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_CORPUS)
    parser.add_argument("--wordlist", type=Path, default=WORDLIST_PATH)
    parser.add_argument("--candidates", type=Path, default=CANDIDATES_PATH)
    parser.add_argument("--additions-out", type=Path, default=ADDITIONS_PATH)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else 2
    try:
        ranks = _english_ranks(Path(args.raw_dir) / "en_50k.txt")
        candidates = load_candidates(Path(args.candidates))
        observed, scanned_rows = scan_training_latin(
            Path(args.raw_dir) / "nepali_corpus_sample.jsonl"
        )
        rows: list[tuple[str, int, int, str, str]] = []
        for token in candidates:
            count = observed.get(token, 0)
            if count <= 0:
                raise ValueError(f"candidate token {token!r} was not observed in training corpus")
            rank = ranks.get(token, 0)
            if token not in MANUAL_ALLOWLIST:
                if count < 10:
                    raise ValueError(f"auto candidate {token!r} has count {count} < 10")
                if rank == 0 or rank > 25000:
                    raise ValueError(f"auto candidate {token!r} has rank {rank} outside 1..25000")
                if not (4 <= len(token) <= 20):
                    raise ValueError(f"auto candidate {token!r} length outside 4..20")
            rule = "manual_allowlist" if token in MANUAL_ALLOWLIST else "observed_english_candidate"
            rows.append((token, count, rank, rule, _shuddha_attempt(token)))
        additions_path = Path(args.additions_out)
        additions_path.parent.mkdir(parents=True, exist_ok=True)
        out_lines = [
            "# nepglish_norm v0.4.0 English guard additions from observed real-corpus "
            "English tokens",
            "# Provenance: Boredoom17/Nepali-Corpus bounded intake (YouTube comments CC BY 4.0, "
            "Wikipedia CC BY-SA 4.0, IRIISNEPAL MIT); English membership cross-checked against "
            "hermitdave/FrequencyWords en_50k (CC-BY-SA-4.0); SHA-256 holdout rows excluded.",
            "# Rule: auto candidates are lowercase ASCII alpha len 4-20, training count >= 10, "
            "en_50k rank <= 25000, not a seed variant, not in the Nepali blocklist, and shuddha "
            "conversion not high-frequency Devanagari; manual_allowlist entries are observed "
            "English slang/brand/loan tokens reviewed by this project.",
            "# Columns: token<TAB>observed_training_count<TAB>frequency_rank<TAB>rule"
            "<TAB>shuddha_attempt",
        ]
        for token, count, rank, rule, attempt in rows:
            out_lines.append(f"{token}\t{count}\t{rank}\t{rule}\t{attempt}")
        additions_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")

        wordlist_path = Path(args.wordlist)
        existing_lines = wordlist_path.read_text(encoding="utf-8").splitlines()
        existing = {
            line.strip().lower()
            for line in existing_lines
            if line.strip() and not line.startswith("#")
        }
        missing = sorted(set(token for token, *_ in rows) - existing)
        if missing:
            new_words = sorted(existing | set(missing))
            header = [
                "# nepglish_norm English wordlist (growable)",
                "#",
                "# Purpose: tokens in this list are treated as genuinely English by normalize()",
                "# and are never sent to phonetic_code()/the PVD. This guard prevents the",
                "# v->b and x->chh phonetic rules from corrupting English words (D5, D6).",
                "#",
                "# Provenance:",
                "#   Base: top 1000 alphabetic tokens ([a-z]+) by frequency from",
                "#         hermitdave/FrequencyWords content/2018/en/en_50k.txt",
                "#         (OpenSubtitles 2018 corpus), ranks 1-1000 after filtering.",
                "#         Content license: CC-BY-SA-4.0 (repository code: MIT).",
                "#         https://github.com/hermitdave/FrequencyWords",
                "#   Filtered out of the base: single-letter fragments (s, t, y, o),",
                "#         interjections/transcription noise, explicit profanity, proper",
                '#         names/abbreviations, and "ma" (Nepali मा / म collision).',
                "#   Supplement (v1 + v2, project-curated, MIT): finance/daily/tech",
                "#         domain terms plus common English contractions; curated by",
                "#         this project (not corpus-derived) and growable. Base data",
                "#         remains CC-BY-SA-4.0 from FrequencyWords; curated additions",
                "#         are released under MIT. The collection as a whole inherits",
                "#         CC-BY-SA-4.0 because it includes the base.",
                f"#   Cutoff: frequency rank 1000 for the base; v4 total {len(new_words):,} words.",
                "#   v3 addition batch: 48 observed false-positive English tokens from the",
                "#         real corpus (provenance: data/wordlist_additions_v3.tsv).",
                f"#   v4 addition batch: {len(rows)} observed English tokens from the real",
                "#         corpus training split (provenance: data/wordlist_additions_v4.tsv).",
                "#   Growable: append one lowercase word per line. Re-run coverage/benchmarks",
                "#   after large additions and record batches in DECISIONS.md.",
                "#",
                "# Format: one lowercase ASCII token per line (words and internal-",
                "# apostrophe contractions); lines starting with '#' and blank lines",
                "# are ignored by the loader.",
            ]
            wordlist_path.write_text(
                "\n".join(header) + "\n\n" + "\n".join(new_words) + "\n",
                encoding="utf-8",
                newline="\n",
            )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(
        f"Validated {len(rows)} v4 candidates against {scanned_rows} training rows; "
        f"added {len(missing)} new tokens; wrote {args.additions_out}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
