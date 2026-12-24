"""Build real-corpus PVD pair rows and a held-out real evaluation sample (v0.3.0).

Reads the bounded corpus intake in ``data/raw/corpus/``:
- ``nepali_corpus_sample.jsonl`` (Boredoom17/Nepali-Corpus row groups 50, 53, 55-58)
- ``slr54_utt_spk_text.tsv`` (OpenSLR SLR54 spoken transcripts)
- ``brihat_sabdakosh.json.gz`` (canonical Devanagari headwords, MIT)

and writes:
- ``data/derived/corpus_pairs_v3.tsv``: ``romanized<TAB>devanagari<TAB>count``
  evidence rows for ``scripts/build_pvd_from_corpus.py``. Evidence combines
  (a) Devanagari token frequencies from the real corpus, keyed by
  ``phonetic_code(word)``, and (b) Romanized token frequencies mapped through
  ``shuddha.roman_to_unicode`` and validated against the Brihat dictionary or
  observed Devanagari frequency (this bridges cross-script code mismatches such
  as मलाई MLI vs malai MLE). The representative Romanized spelling per code is
  the most frequent observed Romanized token with that code.
- ``data/derived/corpus_pair_stats.json``: counts, exclusion/holdout stats,
  and detailed evidence for the D20 collision codes M, HN, GRN, GRKO, PNI, MLE.
- ``data/derived/heldout_real_v3.jsonl``: deterministic held-out real sample
  (100+ sentences) never used in the PVD evidence; rows are selected only from
  inputs whose SHA-256 starts with ``00`` and excluded from all training counts.

Deterministic: no timestamps or random choices. Raw corpus files stay
gitignored; this script does not execute downloaded content.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shuddha

from nepglish_norm.normalize import _is_english_word
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti
from nepglish_norm.tokenizer import tokenize
from nepglish_norm.unicode_repair import repair_unicode

ROOT = Path(__file__).resolve().parent.parent
RAW_CORPUS = ROOT / "data" / "raw" / "corpus"
DERIVED = ROOT / "data" / "derived"

DEVA_RE = re.compile(r"[\u0900-\u097f]+")
HOLDOUT_PREFIX = "00"
MIN_ROMAN_COUNT = 2
MIN_DEV_EVIDENCE_COUNT = 5
MAX_CANDIDATES_PER_CODE = 15
COLLISION_CODES = ("M", "HN", "GRN", "GRKO", "PNI", "MLE")


@dataclass(frozen=True)
class CorpusRow:
    """One source row of the bounded corpus intake."""

    key: str
    text: str
    script: str
    source: str
    license: str
    origin: str


def is_holdout_key(key: str) -> bool:
    """Return True when the deterministic SHA-256 holdout predicate selects key."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest().startswith(HOLDOUT_PREFIX)


def load_brihat_words(path: Path) -> frozenset[str]:
    """Load single-token Devanagari headwords from the Brihat dictionary gz."""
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


def collect_corpus(
    sample_path: Path,
    slr_path: Path,
    brihat_words: frozenset[str],
    *,
    min_dev_evidence: int = MIN_DEV_EVIDENCE_COUNT,
) -> tuple[Counter[str], Counter[str], list[CorpusRow], dict[str, Any]]:
    """Read corpus rows, split train/holdout, and count Devanagari/Romanized tokens."""
    dev_counts: Counter[str] = Counter()
    roman_counts: Counter[str] = Counter()
    holdout_rows: list[CorpusRow] = []
    total_rows = 0
    train_rows = 0
    holdout_row_count = 0
    script_counts: Counter[str] = Counter()
    with sample_path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            total_rows += 1
            text = str(row.get("text", ""))
            script = str(row.get("script", ""))
            key = f"{row.get('row_group')}:{row.get('row_index')}:{text}"
            if is_holdout_key(key):
                holdout_row_count += 1
                holdout_rows.append(
                    CorpusRow(
                        key=key,
                        text=text,
                        script=script,
                        source=str(row.get("source", "")),
                        license=str(row.get("license", "")),
                        origin="boredoom17",
                    )
                )
                continue
            train_rows += 1
            script_counts[script] += 1
            for token in tokenize(text):
                if token.script == "devanagari":
                    dev_counts[token.text] += 1
                elif token.script == "latin" and script in {"latin", "mixed"}:
                    low = token.text.lower().replace("\u2019", "'")
                    if (
                        not _is_english_word(low)
                        and low.isascii()
                        and low.isalpha()
                        and 2 <= len(low) <= 24
                    ):
                        roman_counts[low] += 1
    slr_total = 0
    slr_holdout = 0
    with slr_path.open(encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            parts = raw_line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            text = parts[2]
            slr_total += 1
            key = f"slr54:{line_number}:{text}"
            if is_holdout_key(key):
                slr_holdout += 1
                holdout_rows.append(
                    CorpusRow(
                        key=key,
                        text=text,
                        script="devanagari",
                        source="slr54_utt_spk_text",
                        license="CC BY-SA 4.0 (Google, OpenSLR SLR54)",
                        origin="slr54",
                    )
                )
                continue
            for token in tokenize(text):
                if token.script == "devanagari":
                    dev_counts[token.text] += 1
    stats: dict[str, Any] = {
        "rows_total": total_rows + slr_total,
        "train_rows": train_rows + slr_total - slr_holdout,
        "holdout_rows": holdout_row_count + slr_holdout,
        "boredoom_rows": total_rows,
        "boredoom_train_rows": train_rows,
        "boredoom_holdout_rows": holdout_row_count,
        "slr54_rows": slr_total,
        "slr54_holdout_rows": slr_holdout,
        "script_counts_train": dict(script_counts),
        "dev_tokens_total": sum(dev_counts.values()),
        "dev_token_types": len(dev_counts),
        "roman_tokens_total": sum(roman_counts.values()),
        "roman_token_types": len(roman_counts),
        "brihat_word_count": len(brihat_words),
        "min_dev_evidence": min_dev_evidence,
    }
    return dev_counts, roman_counts, holdout_rows, stats


def acceptable_canonical(
    word: str,
    dev_counts: Counter[str],
    brihat_words: frozenset[str],
    min_dev_evidence: int,
) -> bool:
    """Return True if a Devanagari form is dictionary-validated or well-attested."""
    return bool(DEVA_RE.fullmatch(word)) and (
        word in brihat_words or dev_counts.get(word, 0) >= min_dev_evidence
    )


def convert_roman(token: str) -> str | None:
    """Convert one Romanized token with shuddha and return a single Devanagari token."""
    try:
        converted = shuddha.roman_to_unicode(token).strip()
    except Exception:
        return None
    if converted and DEVA_RE.fullmatch(converted):
        return converted
    return None


def build_pair_rows(
    dev_counts: Counter[str],
    roman_counts: Counter[str],
    brihat_words: frozenset[str],
    *,
    min_roman: int = MIN_ROMAN_COUNT,
    min_dev_evidence: int = MIN_DEV_EVIDENCE_COUNT,
    max_candidates: int = MAX_CANDIDATES_PER_CODE,
) -> tuple[list[tuple[str, str, int]], dict[str, Any]]:
    """Build (romanized_rep, devanagari, evidence_count) pair rows."""
    evidence: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    dev_contribution: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    roman_contribution: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    accepted_dev_words = 0
    for word, count in dev_counts.items():
        if count < min_dev_evidence or not acceptable_canonical(
            word, dev_counts, brihat_words, min_dev_evidence
        ):
            continue
        code = phonetic_code(word)
        evidence[code][word] += count
        dev_contribution[code][word] += count
        accepted_dev_words += 1
    roman_by_code: dict[str, Counter[str]] = defaultdict(Counter)
    accepted_roman_contributions = 0
    for token, count in roman_counts.items():
        if count < min_roman:
            continue
        code = phonetic_code(token)
        if not code:
            continue
        roman_by_code[code][token] += count
        converted = convert_roman(token)
        if converted is not None and acceptable_canonical(
            converted, dev_counts, brihat_words, min_dev_evidence
        ):
            evidence[code][converted] += count
            roman_contribution[code][converted] += count
            accepted_roman_contributions += count
    rows: list[tuple[str, str, int]] = []
    collision_details: dict[str, Any] = {}
    for code in sorted(evidence):
        reps = roman_by_code.get(code)
        if not reps:
            continue
        candidate_items = sorted(evidence[code].items(), key=lambda pair: (-pair[1], pair[0]))[
            :max_candidates
        ]
        if not candidate_items:
            continue
        rep_token = sorted(reps.items(), key=lambda pair: (-pair[1], pair[0]))[0][0]
        if not phonetic_code(rep_token):
            continue
        for word, count in candidate_items:
            if count > 0:
                rows.append((rep_token, word, int(count)))
        if code in COLLISION_CODES:
            total = sum(count for _, count in candidate_items)
            collision_details[code] = {
                "representative_roman": rep_token,
                "evidence_total": total,
                "candidates": [
                    {
                        "devanagari": word,
                        "evidence": count,
                        "share": round(count / total, 6) if total else 0.0,
                        "dev_evidence": dev_contribution[code].get(word, 0),
                        "roman_evidence": roman_contribution[code].get(word, 0),
                        "in_brihat": word in brihat_words,
                    }
                    for word, count in candidate_items
                ],
            }
    stats: dict[str, Any] = {
        "pair_rows": len(rows),
        "codes": len({phonetic_code(row[0]) for row in rows}),
        "accepted_dev_words": accepted_dev_words,
        "accepted_roman_contributions": accepted_roman_contributions,
        "min_roman": min_roman,
        "min_dev_evidence": min_dev_evidence,
        "max_candidates_per_code": max_candidates,
        "collision_details": collision_details,
    }
    return rows, stats


def load_common_english(path: Path) -> frozenset[str]:
    """Load lowercase English tokens from the bounded FrequencyWords en_50k intake."""
    words: set[str] = set()
    if not path.exists():
        return frozenset()
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts:
            words.add(parts[0].lower())
    return frozenset(words)


def select_heldout_rows(
    holdout_rows: list[CorpusRow],
    *,
    common_english: frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select a deterministic 100+ sentence held-out real evaluation sample.

    Beyond the fixed category quotas, deterministically gap-fill one held-out
    Latin/mixed row for any D20 collision code (M, HN, GRN, GRKO, PNI, MLE) not
    exercised by the base selection, so the real-sentence D20 audit covers all
    six codes. Gap rows come from the same SHA-256 holdout pool (never used for
    training) and always carry ``expected: null``.
    """
    eligible_clean_dev: list[CorpusRow] = []
    eligible_latin: list[CorpusRow] = []
    eligible_mixed: list[CorpusRow] = []
    eligible_english: list[CorpusRow] = []
    for row in sorted(holdout_rows, key=lambda item: item.key):
        text = row.text.strip()
        if not text or len(text) > 400:
            continue
        tokens = tokenize(text)
        if len(tokens) < 3:
            continue
        scripts = [token.script for token in tokens]
        if row.script == "devanagari":
            if (
                not is_preeti(text)
                and repair_unicode(text)[0] == text
                and all(script in {"devanagari", "punct", "digit"} for script in scripts)
                and sum(1 for s in scripts if s == "devanagari") >= 2
            ):
                eligible_clean_dev.append(row)
        elif row.script == "latin":
            latin_tokens = [token for token in tokens if token.script == "latin"]
            if len(latin_tokens) >= 4 and all(
                _is_english_word(token.text) for token in latin_tokens
            ):
                eligible_english.append(row)
            elif len(latin_tokens) >= 3:
                eligible_latin.append(row)
        elif row.script == "mixed":
            eligible_mixed.append(row)

    selected: list[dict[str, Any]] = []

    def add(rows: list[CorpusRow], category: str, limit: int, expected_text: bool) -> None:
        for row in rows[:limit]:
            selected.append(
                {
                    "input": row.text,
                    "expected": row.text if expected_text else None,
                    "category": category,
                    "source": row.source,
                    "license": row.license,
                    "origin": row.origin,
                    "row_id": hashlib.sha256(row.key.encode("utf-8")).hexdigest()[:16],
                }
            )

    add(eligible_clean_dev, "real_devanagari", 40, True)
    add(eligible_english, "real_english_heavy", 20, True)
    add(eligible_mixed, "real_mixed", 20, False)
    add(eligible_latin, "real_latin", 40, False)

    def latin_codes(text: str) -> set[str]:
        codes: set[str] = set()
        for token in tokenize(text):
            if token.script != "latin" or not token.text.isascii() or not token.text.isalpha():
                continue
            if _is_english_word(token.text):
                continue
            lowered = token.text.lower()
            if 2 <= len(lowered) <= 24:
                code = phonetic_code(lowered)
                if code in COLLISION_CODES:
                    codes.add(code)
        return codes

    def has_non_common_token(text: str, code: str) -> bool:
        for token in tokenize(text):
            if token.script != "latin" or not token.text.isascii() or not token.text.isalpha():
                continue
            lowered = token.text.lower()
            if not (2 <= len(lowered) <= 24) or phonetic_code(lowered) != code:
                continue
            if _is_english_word(token.text) or lowered in common_english:
                continue
            return True
        return False

    covered_codes: set[str] = set()
    selected_ids = {str(item["row_id"]) for item in selected}
    for item in selected:
        covered_codes |= latin_codes(str(item["input"]))
    gap_pool = sorted(eligible_latin + eligible_mixed, key=lambda item: item.key)
    gap_filled: list[str] = []
    for code in COLLISION_CODES:
        if code in covered_codes:
            continue
        for row in gap_pool:
            row_id = hashlib.sha256(row.key.encode("utf-8")).hexdigest()[:16]
            if row_id in selected_ids:
                continue
            codes = latin_codes(row.text)
            if code not in codes or not has_non_common_token(row.text, code):
                continue
            category = "real_latin" if row.script == "latin" else "real_mixed"
            selected.append(
                {
                    "input": row.text,
                    "expected": None,
                    "category": category,
                    "source": row.source,
                    "license": row.license,
                    "origin": row.origin,
                    "row_id": row_id,
                }
            )
            selected_ids.add(row_id)
            covered_codes |= codes
            gap_filled.append(code)
            break
    counts = Counter(str(item["category"]) for item in selected)
    available = {
        "real_devanagari": len(eligible_clean_dev),
        "real_english_heavy": len(eligible_english),
        "real_mixed": len(eligible_mixed),
        "real_latin": len(eligible_latin),
    }
    stats: dict[str, Any] = {
        "selected_total": len(selected),
        **{f"selected_{key}": counts.get(key, 0) for key in available},
        **{f"available_{key}": value for key, value in available.items()},
        "d20_gap_filled_codes": gap_filled,
        "d20_covered_codes": sorted(covered_codes),
    }
    return selected, stats


def main(argv: list[str] | None = None) -> int:
    """Run pair building and held-out selection; write derived files."""
    parser = argparse.ArgumentParser(
        prog="build_corpus_pairs_v3.py",
        description="Build real-corpus PVD pair TSV and held-out real sample.",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_CORPUS)
    parser.add_argument("--out-dir", type=Path, default=DERIVED)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    raw_dir = Path(args.raw_dir)
    out_dir = Path(args.out_dir)
    try:
        brihat_words = load_brihat_words(raw_dir / "brihat_sabdakosh.json.gz")
        dev_counts, roman_counts, holdout_rows, source_stats = collect_corpus(
            raw_dir / "nepali_corpus_sample.jsonl",
            raw_dir / "slr54_utt_spk_text.tsv",
            brihat_words,
        )
        rows, pair_stats = build_pair_rows(dev_counts, roman_counts, brihat_words)
        heldout_rows, heldout_stats = select_heldout_rows(
            holdout_rows,
            common_english=load_common_english(raw_dir / "en_50k.txt"),
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        pairs_path = out_dir / "corpus_pairs_v3.tsv"
        with pairs_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write("# v3 real-corpus PVD evidence rows: romanized<TAB>devanagari<TAB>count\n")
            handle.write(
                "# evidence = Devanagari corpus token frequency + shuddha-mapped "
                "Romanized token frequency\n"
            )
            handle.write("# held-out rows (SHA-256 prefix 00) excluded from all counts\n")
            for romanized, devanagari, count in rows:
                handle.write(f"{romanized}\t{devanagari}\t{count}\n")
        heldout_path = out_dir / "heldout_real_v3.jsonl"
        heldout_path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in heldout_rows) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        stats_payload = {
            **source_stats,
            **pair_stats,
            "heldout": heldout_stats,
            "pairs_sha256": hashlib.sha256(pairs_path.read_bytes()).hexdigest(),
            "heldout_sha256": hashlib.sha256(heldout_path.read_bytes()).hexdigest(),
        }
        stats_path = out_dir / "corpus_pair_stats.json"
        stats_path.write_text(
            json.dumps(stats_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(
        f"Wrote {len(rows)} pair rows across {pair_stats['codes']} codes; "
        f"heldout {len(heldout_rows)} rows -> {out_dir}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
