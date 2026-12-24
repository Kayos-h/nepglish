"""Train the lightweight real-corpus bigram/surface context model (v0.3.0).

Reads the bounded real corpus (excluding SHA-256 holdout rows) and learns, for
the D20 collision codes (M, HN, GRN, GRKO, PNI, MLE):

- real Devanagari left/right neighbour counts for each canonical candidate,
  including attached-postposition evidence (prev + मा tokens such as घरमा);
- real Romanized surface evidence: token spelling -> shuddha-converted
  canonical word, kept only when the converted word is validated by the Brihat
  dictionary or observed Devanagari frequency.

Writes ``nepglish_norm/data/context_bigrams_v3.json`` (shipped opt-in data with
provenance/license metadata). Deterministic; no timestamps.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import shuddha

from nepglish_norm.normalize import _is_english_word
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.tokenizer import tokenize

ROOT = Path(__file__).resolve().parent.parent
RAW_CORPUS = ROOT / "data" / "raw" / "corpus"
CORPUS_PVD = ROOT / "data" / "pvd_corpus_v3.json"
DEFAULT_OUT = ROOT / "nepglish_norm" / "data" / "context_bigrams_v3.json"

D20_CODES = ("M", "HN", "GRN", "GRKO", "PNI", "MLE")
MIN_DEV_VALIDATION = 5
TOP_NEIGHBORS = 120
TOP_ATTACHED = 300
HOLDOUT_PREFIX = "00"
DEVA_RE = re.compile(r"[\u0900-\u097f]+")


def _is_holdout(key: str) -> bool:
    return hashlib.sha256(key.encode("utf-8")).hexdigest().startswith(HOLDOUT_PREFIX)


def _load_brihat_words(path: Path) -> frozenset[str]:
    raw = gzip.open(path, "rt", encoding="utf-8").read()
    entries = json.loads(raw)
    words: set[str] = set()
    if not isinstance(entries, list):
        raise ValueError("Brihat dictionary JSON root must be a list")
    for item in entries:
        if isinstance(item, dict):
            word = str(item.get("word", "")).strip()
            if word and DEVA_RE.fullmatch(word):
                words.add(word)
    return frozenset(words)


def _load_candidates(pvd_path: Path) -> dict[str, set[str]]:
    raw = json.loads(pvd_path.read_text(encoding="utf-8"))
    entries = raw.get("entries")
    if not isinstance(entries, dict):
        raise ValueError("corpus PVD has no entries object")
    candidates: dict[str, set[str]] = {}
    for code in D20_CODES:
        bucket = entries.get(code, [])
        words: set[str] = set()
        if isinstance(bucket, list):
            for entry in bucket:
                if isinstance(entry, list) and entry and isinstance(entry[0], str):
                    words.add(entry[0])
        candidates[code] = words
    return candidates


def _convert_roman(token: str) -> str | None:
    try:
        converted = shuddha.roman_to_unicode(token).strip()
    except Exception:
        return None
    if converted and DEVA_RE.fullmatch(converted):
        return converted
    return None


def train(
    sample_path: Path,
    slr_path: Path,
    brihat_path: Path,
    pvd_path: Path,
) -> dict[str, Any]:
    """Train the context bigram/surface model payload."""
    brihat_words = _load_brihat_words(brihat_path)
    candidates_by_code = _load_candidates(pvd_path)
    all_candidates = {word for words in candidates_by_code.values() for word in words}
    dev_counts: Counter[str] = Counter()
    left_counts: dict[str, Counter[str]] = {word: Counter() for word in all_candidates}
    right_counts: dict[str, Counter[str]] = {word: Counter() for word in all_candidates}
    left_totals: Counter[str] = Counter()
    right_totals: Counter[str] = Counter()
    roman_counts: dict[str, Counter[str]] = {code: Counter() for code in D20_CODES}

    def consume_tokens(text: str) -> None:
        tokens = tokenize(text)
        dev_sequence: list[str] = []
        for token in tokens:
            if token.script == "devanagari":
                dev_counts[token.text] += 1
                dev_sequence.append(token.text)
        for index in range(len(dev_sequence) - 1):
            prev_word = dev_sequence[index]
            cur_word = dev_sequence[index + 1]
            if cur_word in all_candidates:
                left_counts[cur_word][prev_word] += 1
                left_totals[cur_word] += 1
            if prev_word in all_candidates:
                right_counts[prev_word][cur_word] += 1
                right_totals[prev_word] += 1

    with sample_path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            text = str(row.get("text", ""))
            script = str(row.get("script", ""))
            key = f"{row.get('row_group')}:{row.get('row_index')}:{text}"
            if _is_holdout(key):
                continue
            if script in {"devanagari", "mixed"}:
                consume_tokens(text)
            if script in {"latin", "mixed"}:
                for token in tokenize(text):
                    if token.script != "latin":
                        continue
                    low = token.text.lower().replace("\u2019", "'")
                    if not (low.isascii() and low.isalpha() and 2 <= len(low) <= 24):
                        continue
                    if _is_english_word(token.text):
                        continue
                    code = phonetic_code(low)
                    if code in roman_counts:
                        roman_counts[code][low] += 1
    with slr_path.open(encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            parts = raw_line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            text = parts[2]
            if _is_holdout(f"slr54:{line_number}:{text}"):
                continue
            consume_tokens(text)

    def acceptable(word: str) -> bool:
        return bool(DEVA_RE.fullmatch(word)) and (
            word in brihat_words or dev_counts.get(word, 0) >= MIN_DEV_VALIDATION
        )

    # Attached-postposition evidence for मा: prev + मा tokens in real Devanagari.
    attached_prev: Counter[str] = Counter()
    for word, count in dev_counts.items():
        if len(word) > 2 and word.endswith("मा"):
            prefix = word[: -len("मा")]
            if prefix:
                attached_prev[prefix] += count

    codes_payload: dict[str, Any] = {}
    for code in D20_CODES:
        candidate_payload: dict[str, Any] = {}
        for word in sorted(candidates_by_code[code]):
            left_top = dict(
                sorted(left_counts[word].items(), key=lambda pair: (-pair[1], pair[0]))[
                    :TOP_NEIGHBORS
                ]
            )
            right_top = dict(
                sorted(right_counts[word].items(), key=lambda pair: (-pair[1], pair[0]))[
                    :TOP_NEIGHBORS
                ]
            )
            attached_top: dict[str, int] = {}
            if word == "मा":
                attached_top = dict(
                    sorted(attached_prev.items(), key=lambda pair: (-pair[1], pair[0]))[
                        :TOP_ATTACHED
                    ]
                )
            candidate_payload[word] = {
                "total": dev_counts.get(word, 0),
                "left_total": left_totals[word],
                "right_total": right_totals[word],
                "left": left_top,
                "right": right_top,
                "attached_prev": attached_top,
            }
        surface_for_code: dict[str, dict[str, int]] = {}
        for surface_token, token_count in sorted(roman_counts[code].items()):
            converted = _convert_roman(surface_token)
            if converted is None or not acceptable(converted):
                continue
            if converted not in candidates_by_code[code]:
                continue
            surface_for_code[surface_token] = {converted: token_count}
        codes_payload[code] = {
            "candidates": candidate_payload,
            "surface": surface_for_code,
        }
    return {
        "version": "1.0",
        "source": (
            "Real corpus v0.3.0 bigram/surface context model (corpus-derived): "
            "trained deterministically from Boredoom17/Nepali-Corpus row groups "
            "50/53/55-58 (IRIISNEPAL formal MIT, Nepali Wikipedia CC BY-SA 4.0, "
            "YouTube comments CC BY 4.0) + OpenSLR SLR54 utt_spk_text.tsv "
            "(CC BY-SA 4.0, Google); Roman surface mapping via shuddha 0.1.1 "
            "validated against Brihat Sabdakosh JSON (MIT) or observed Devanagari "
            "frequency; SHA-256 prefix 00 holdout rows excluded."
        ),
        "license": "CC BY-SA 4.0 (derived statistics; see README/PROVENANCE.md)",
        "codes": codes_payload,
    }


def main(argv: list[str] | None = None) -> int:
    """Train the context model and write the shipped JSON."""
    parser = argparse.ArgumentParser(
        prog="train_context_bigrams_v3.py",
        description="Train the real-corpus bigram/surface context model for D20 codes.",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_CORPUS)
    parser.add_argument("--corpus-pvd", type=Path, default=CORPUS_PVD)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    raw_dir = Path(args.raw_dir)
    try:
        payload = train(
            raw_dir / "nepali_corpus_sample.jsonl",
            raw_dir / "slr54_utt_spk_text.tsv",
            raw_dir / "brihat_sabdakosh.json.gz",
            Path(args.corpus_pvd),
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    surface_size = sum(len(code["surface"]) for code in payload["codes"].values())
    sys.stdout.write(
        f"Wrote context bigram model ({len(payload['codes'])} codes, "
        f"{surface_size} surface mappings) to {out_path}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
