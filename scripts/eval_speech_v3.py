"""Speech/voice normalization evaluation for v0.3.0 (D29).

Evaluates the text side of the speech bridge with honest, separated sections:

1. ``post_asr`` on real SLR143 transcripts (675 rows, CC BY-NC-SA 4.0) and the
   SLR54 held-out transcript split: measures how much ``post_asr_normalize``
   changes raw transcripts (CER/WER drift vs raw, exact/idempotence rates),
   English FNR, and issue counts before/after (double spaces, tabs/newlines,
   spaces before ASCII punctuation, full-width punctuation, ZWJ/ZWNJ, repeated
   combining marks, leading/trailing whitespace). ``।`` spacing is intentionally
   left as a single space (see DECISIONS D29).
2. ``synthetic_asr_noise``: a deterministic, clearly synthetic corruption over
   SLR143 rows that are already clean under ``post_asr``; measures raw-noise
   CER/WER vs the untouched reference and after ``post_asr_normalize``.
3. ``pre_tts`` on the held-out gold mixed/English rows, the 50-sentence mixed
   fixture, and the held-out real Latin/mixed sample (when present): English
   FNR, PVD resolution coverage (T/E/R/U), idempotence, and symbol leftovers,
   plus a small labeled feature-probe set (times, ₹, digits, emoji, Preeti, ZWJ,
   contractions).
4. ``readiness_pairs``: 36+ SLR transcripts before/after ``post_asr`` and
   code-mixed sentences before/after ``pre_tts``.
5. ``audio_checks``: checks for local ASR/TTS tooling (whisper, faster-whisper,
   piper, espeak-ng). No runtime is installed here, so the audio round-trip is
   skipped and reported as not performed; no audio metrics are claimed.

All evaluation metrics use the same fixed evaluator tokenizer as
``scripts/benchmark_v2.py``. Synthetic noise is labeled as synthetic; the real
SLR transcripts are never modified on disk.

Usage::

    python scripts/eval_speech_v3.py

Writes ``benchmarks/speech_v3.json``. Sections whose raw inputs are absent are
reported as ``performed: false`` with a reason instead of failing.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import platform
import re
import shutil
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from nepglish_norm.normalize import normalize
from nepglish_norm.speech_norm import post_asr_normalize, pre_tts_normalize
from nepglish_norm.variant_dictionary import VariantDictionary

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
DEFAULT_MIXED_50 = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
DEFAULT_WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
DEFAULT_SLR143_DIR = ROOT / "data" / "raw" / "speech" / "slr143"
DEFAULT_SLR54 = ROOT / "data" / "raw" / "corpus" / "slr54_utt_spk_text.tsv"
DEFAULT_HELDOUT = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
DEFAULT_OUT = ROOT / "benchmarks" / "speech_v3.json"

EVAL_TOKEN_RE = re.compile(r"[\u0900-\u097f]+|[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)*|[^\s]")
LATIN_ALPHA_RE = re.compile(r"[A-Za-z]")
FULLWIDTH_PUNCT_RE = re.compile("[\uff0c\u3002\uff01\uff1f\uff1b\uff1a\uff61]")
SPACE_BEFORE_ASCII_PUNCT_RE = re.compile(r"\s+[,.!?;:]")
COMBINING_MARK_RE = re.compile(
    r"[\u0900-\u0903\u093a-\u093c\u093e-\u094c\u094e-\u094f\u0951-\u0957\u0962-\u0963]"
)
REPEATED_COMBINING_RE = re.compile(
    r"([\u0900-\u0903\u093a-\u093c\u093e-\u094c\u094e-\u094f\u0951-\u0957\u0962-\u0963])\1"
)
ASCII_DIGIT_RE = re.compile(r"[0-9]")
DEVA_DIGIT_RE = re.compile(r"[\u0966-\u096f]")

AUDIO_TOOL_NAMES = ("whisper", "faster-whisper", "faster_whisper", "piper", "espeak-ng", "espeak")
SYNTHETIC_NOISE_ROWS = 100
READINESS_MIN_PAIRS = 36

# Labeled synthetic feature probes (not corpus sentences): each exercises one
# speech-preprocessing feature and carries its hand-verified expected output.
FEATURE_PROBES: list[tuple[str, str, str]] = [
    ("aaja 10:30 baje meeting cha 😊", "आज १० बजे ३० मिनेट meeting छ", "time+emoji"),
    ("mero balance ₹5000 cha", "मेरो balance रुपैयाँ ५००० छ", "rupee+digits"),
    ("call me at 10:00 baje", "call me at १० बजे", "whole-hour time + English"),
    ("mero naam ramro cha\n\nthik cha", "मेरो नाम राम्रो छ ठीक छ", "whitespace/newlines+thik"),
    ("d]/f] gfd ;Ltf xf]", "मेरो नाम सीता हो", "Preeti"),
    ("गर्\u200dयो mero naam", "गर्यो मेरो नाम", "ZWJ"),
    ("I don't know mero naam", "I don't know मेरो नाम", "contraction"),
    ("mero phone 5000 ho", "मेरो phone ५००० हो", "digits"),
]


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


def eval_tokens(text: str) -> list[str]:
    """Tokenize text for evaluation metrics (same unit as benchmark_v2)."""
    return EVAL_TOKEN_RE.findall(text)


def char_distance(ref: str, hyp: str) -> int:
    """Return character-level Levenshtein distance between ref and hyp."""
    if ref == hyp:
        return 0
    if not ref:
        return len(hyp)
    if not hyp:
        return len(ref)
    previous = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        current = [i]
        for j, hc in enumerate(hyp, 1):
            cost = 0 if rc == hc else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def token_edit_distance(ref: list[str], hyp: list[str]) -> int:
    """Return token-level Levenshtein distance between ref and hyp."""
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
    return dp[n][m]


def _eng_key(token: str) -> str:
    """Lowercase token key with curly apostrophe normalized to straight."""
    return token.lower().replace("\u2019", "'")


def load_wordlist(path: Path) -> frozenset[str]:
    """Load lowercase reference English tokens from the wordlist file."""
    words: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        word = line.strip().lower()
        if word and not word.startswith("#"):
            words.add(word)
    return frozenset(words)


def load_gold(path: Path) -> list[dict[str, str]]:
    """Load gold JSONL rows (input/expected/category)."""
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        rows.append(
            {
                "input": str(payload["input"]),
                "expected": str(payload["expected"]),
                "category": str(payload["category"]),
            }
        )
    return rows


def load_jsonl_rows(path: Path) -> list[dict[str, str]]:
    """Load a JSONL fixture as string-valued dictionaries."""
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        payload = json.loads(line)
        rows.append({str(key): str(value) for key, value in payload.items()})
    return rows


def load_lines(path: Path) -> list[str]:
    """Load stripped non-empty lines."""
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _symbol_count(text: str) -> int:
    """Count emoji/symbol/currency/math/modifier characters in text."""
    return sum(1 for ch in text if unicodedata.category(ch) in {"So", "Sk", "Sm", "Sc"})


def _issue_flags(text: str) -> dict[str, bool]:
    """Compute per-row text issue flags before/after normalization."""
    return {
        "leading_or_trailing_whitespace": text != text.strip(),
        "double_spaces": "  " in text,
        "tab_or_newline": bool(re.search(r"[\t\r\n]", text)),
        "space_before_ascii_punct": bool(SPACE_BEFORE_ASCII_PUNCT_RE.search(text)),
        "space_before_danda": " ।" in text,
        "danda_double_space": "  ।" in text,
        "fullwidth_punct": bool(FULLWIDTH_PUNCT_RE.search(text)),
        "zwj": "\u200d" in text,
        "zwnj": "\u200c" in text,
        "bom_or_replacement": "\ufeff" in text or "\ufffd" in text,
        "repeated_combining": bool(REPEATED_COMBINING_RE.search(text)),
        "ascii_digits": bool(ASCII_DIGIT_RE.search(text)),
        "devanagari_digits": bool(DEVA_DIGIT_RE.search(text)),
        "symbol_chars": _symbol_count(text) > 0,
    }


def _count_issues(texts: list[str]) -> dict[str, int]:
    """Count rows with each issue flag across a list of texts."""
    totals: Counter[str] = Counter()
    for text in texts:
        for key, flagged in _issue_flags(text).items():
            if flagged:
                totals[key] += 1
    return dict(sorted(totals.items()))


def _english_reference_tokens(
    raw_text: str, wordlist: frozenset[str], *, all_latin: bool = False
) -> Counter[str]:
    """Return the multiset of reference English tokens in raw_text."""
    tokens = eval_tokens(raw_text)
    return Counter(
        _eng_key(tok)
        for tok in tokens
        if LATIN_ALPHA_RE.search(tok) and (all_latin or _eng_key(tok) in wordlist)
    )


def _english_fnr(ref_eng: Counter[str], actual_text: str) -> tuple[int, int, list[str]]:
    """Return (missing, total, missing_tokens) English FNR counts."""
    actual_latin = Counter(
        _eng_key(tok) for tok in eval_tokens(actual_text) if LATIN_ALPHA_RE.search(tok)
    )
    missing = 0
    missing_tokens: list[str] = []
    for key, count in ref_eng.items():
        gap = max(0, count - actual_latin.get(key, 0))
        if gap:
            missing += gap
            missing_tokens.append(key)
    return missing, sum(ref_eng.values()), missing_tokens


def _coverage_from_pre_tts(
    rows: list[tuple[str, str]], *, corpus_context: bool = False
) -> dict[str, Any]:
    """Compute PVD/English coverage for pre-TTS normalization over (label, text) rows."""
    total_latin = 0
    english_guarded = 0
    pvd_resolved = 0
    context_resolved = 0
    unresolved_below = 0
    unresolved_miss = 0
    unresolved_tokens: Counter[str] = Counter()
    idempotent = 0
    symbol_rows = 0
    symbol_rows_after = 0
    for _, text in rows:
        result = pre_tts_normalize(text, corpus_context=corpus_context)
        for replacement in result.replacements:
            total_latin += 1
            rule = replacement.rule
            if rule == "english_wordlist":
                english_guarded += 1
            elif rule == "pvd":
                pvd_resolved += 1
            elif rule in {"context", "corpus_context"}:
                context_resolved += 1
            elif rule == "below_threshold":
                unresolved_below += 1
            else:
                unresolved_miss += 1
        for token in result.unresolved:
            unresolved_tokens[token.lower()] += 1
        if pre_tts_normalize(result.text, corpus_context=corpus_context).text == result.text:
            idempotent += 1
        if _symbol_count(text) > 0:
            symbol_rows += 1
        if _symbol_count(result.text) > 0:
            symbol_rows_after += 1
    unresolved_total = unresolved_below + unresolved_miss
    non_english = total_latin - english_guarded
    return {
        "performed": True,
        "rows": len(rows),
        "total_latin": total_latin,
        "english_guarded": english_guarded,
        "pvd_resolved": pvd_resolved,
        "context_resolved": context_resolved,
        "unresolved_total": unresolved_total,
        "unresolved_below_threshold": unresolved_below,
        "unresolved_pvd_miss": unresolved_miss,
        "raw_coverage": round(pvd_resolved / total_latin, 6) if total_latin else 0.0,
        "honest_coverage": round(pvd_resolved / non_english, 6) if non_english else 0.0,
        "rows_with_symbol_chars_before": symbol_rows,
        "rows_with_symbol_chars_after": symbol_rows_after,
        "idempotence_rate": round(idempotent / len(rows), 6) if rows else 0.0,
        "top_unresolved_latin": [
            {"token": token, "count": count}
            for token, count in unresolved_tokens.most_common(12)
        ],
    }


def _post_asr_summary(
    rows: list[tuple[str, str]], wordlist: frozenset[str]
) -> dict[str, Any]:
    """Summarize post_asr_normalize behavior over (id, sentence) rows."""
    if not rows:
        return {"performed": False, "rows": 0}
    exact_unchanged = 0
    idempotent = 0
    ref_chars = 0
    char_edits = 0
    ref_tokens = 0
    token_edits = 0
    matched_tokens = 0
    ref_eng_total = 0
    eng_missing = 0
    before_texts: list[str] = []
    after_texts: list[str] = []
    for _, sentence in rows:
        result = post_asr_normalize(sentence)
        cleaned = result.text
        before_texts.append(sentence)
        after_texts.append(cleaned)
        if cleaned == sentence:
            exact_unchanged += 1
        if post_asr_normalize(cleaned).text == cleaned:
            idempotent += 1
        ref_chars += len(sentence)
        char_edits += char_distance(sentence, cleaned)
        ref_toks = eval_tokens(sentence)
        hyp_toks = eval_tokens(cleaned)
        ref_tokens += len(ref_toks)
        edits = token_edit_distance(ref_toks, hyp_toks)
        token_edits += edits
        matched_tokens += max(0, len(ref_toks) - edits)
        ref_eng = _english_reference_tokens(sentence, wordlist)
        missing, total, _ = _english_fnr(ref_eng, cleaned)
        ref_eng_total += total
        eng_missing += missing
    return {
        "performed": True,
        "rows": len(rows),
        "reference_chars": ref_chars,
        "normalized_chars": sum(len(t) for t in after_texts),
        "exact_unchanged_rows": exact_unchanged,
        "exact_unchanged_rate": round(exact_unchanged / len(rows), 6),
        "changed_rows": len(rows) - exact_unchanged,
        "idempotence_rate": round(idempotent / len(rows), 6),
        "cer_raw_vs_normalized": round(char_edits / ref_chars, 6) if ref_chars else 0.0,
        "wer_raw_vs_normalized": round(token_edits / ref_tokens, 6) if ref_tokens else 0.0,
        "token_accuracy_raw_vs_normalized": round(matched_tokens / ref_tokens, 6)
        if ref_tokens
        else 0.0,
        "false_normalization_rate": round(eng_missing / ref_eng_total, 6)
        if ref_eng_total
        else 0.0,
        "reference_english_tokens": ref_eng_total,
        "issues_before": _count_issues(before_texts),
        "issues_after": _count_issues(after_texts),
    }


def load_slr143(directory: Path) -> dict[str, list[tuple[str, str]]]:
    """Load SLR143 transcript rows grouped by speaker file."""
    grouped: dict[str, list[tuple[str, str]]] = {}
    for name, speaker in (("MaleVoice.tsv", "male"), ("FemaleVoice.tsv", "female")):
        path = directory / name
        rows: list[tuple[str, str]] = []
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            parts = raw_line.split("\t", 1)
            if len(parts) != 2:
                continue
            audio_id, sentence = parts[0].strip(), parts[1].strip()
            if audio_id == "audio_id" and sentence == "sentence":
                continue
            if audio_id and sentence:
                rows.append((audio_id, sentence))
        grouped[speaker] = rows
    return grouped


def load_slr54_holdout(path: Path) -> list[tuple[str, str]]:
    """Load SLR54 held-out rows using the same SHA-256 holdout predicate as training."""
    rows: list[tuple[str, str]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            parts = raw_line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            text = parts[2]
            key = f"slr54:{line_number}:{text}"
            if hashlib.sha256(key.encode("utf-8")).hexdigest().startswith("00"):
                rows.append((parts[0], text))
    return rows


def _synthetic_noise(text: str) -> str:
    """Apply deterministic synthetic ASR-style corruption (whitespace/BOM/ZWJ/dupe matra)."""
    noisy = "  " + text.replace(" ", "  ", 1) + " \t\n"
    noisy = "\ufeff" + noisy
    match = COMBINING_MARK_RE.search(noisy)
    if match:
        noisy = noisy[: match.start()] + match.group(0) + noisy[match.start() :]
    virama_index = noisy.find("\u094d")
    if virama_index != -1:
        noisy = noisy[: virama_index + 1] + "\u200d" + noisy[virama_index + 1 :]
    return noisy


def evaluate_synthetic_asr_noise(
    rows: list[tuple[str, str]], wordlist: frozenset[str], *, limit: int = SYNTHETIC_NOISE_ROWS
) -> dict[str, Any]:
    """Inject deterministic synthetic ASR noise into clean rows and measure recovery."""
    clean_targets = [text for _, text in rows if post_asr_normalize(text).text == text][:limit]
    if not clean_targets:
        return {"performed": False, "reason": "no clean SLR143 rows available"}
    noise_chars = 0
    clean_chars = 0
    ref_chars = 0
    ref_tokens = 0
    noise_char_edits = 0
    noise_token_edits = 0
    clean_char_edits = 0
    clean_token_edits = 0
    exact_recovered = 0
    idempotent = 0
    ref_eng_total = 0
    eng_missing = 0
    for text in clean_targets:
        noisy = _synthetic_noise(text)
        cleaned = post_asr_normalize(noisy).text
        noise_chars += len(noisy)
        clean_chars += len(cleaned)
        ref_chars += len(text)
        ref_toks = eval_tokens(text)
        ref_tokens += len(ref_toks)
        noisy_toks = eval_tokens(noisy)
        cleaned_toks = eval_tokens(cleaned)
        noise_char_edits += char_distance(text, noisy)
        clean_char_edits += char_distance(text, cleaned)
        noise_token_edits += token_edit_distance(ref_toks, noisy_toks)
        clean_token_edits += token_edit_distance(ref_toks, cleaned_toks)
        if cleaned == text:
            exact_recovered += 1
        if post_asr_normalize(cleaned).text == cleaned:
            idempotent += 1
        ref_eng = _english_reference_tokens(text, wordlist)
        missing, total, _ = _english_fnr(ref_eng, cleaned)
        ref_eng_total += total
        eng_missing += missing
    return {
        "performed": True,
        "label": "SYNTHETIC deterministic ASR-style noise (not real ASR output)",
        "rows": len(clean_targets),
        "reference_rows_already_clean_under_post_asr": True,
        "noise_recipe": (
            "leading+trailing spaces; duplicate first space; tab/newline suffix; BOM; "
            "duplicate first Devanagari combining mark; insert ZWJ after first virama"
        ),
        "raw_noise_cer_vs_reference": round(noise_char_edits / ref_chars, 6)
        if ref_chars
        else 0.0,
        "raw_noise_wer_vs_reference": round(noise_token_edits / ref_tokens, 6)
        if ref_tokens
        else 0.0,
        "normalized_cer_vs_reference": round(clean_char_edits / ref_chars, 6)
        if ref_chars
        else 0.0,
        "normalized_wer_vs_reference": round(clean_token_edits / ref_tokens, 6)
        if ref_tokens
        else 0.0,
        "exact_recovery_rate": round(exact_recovered / len(clean_targets), 6),
        "idempotence_rate": round(idempotent / len(clean_targets), 6),
        "false_normalization_rate": round(eng_missing / ref_eng_total, 6)
        if ref_eng_total
        else 0.0,
        "reference_english_tokens": ref_eng_total,
    }


def _evaluate_gold_pre_tts(
    gold_rows: list[dict[str, str]], wordlist: frozenset[str]
) -> dict[str, Any]:
    """Evaluate pre-TTS on gold mixed_chat + english_heavy rows against expected."""
    selected = [row for row in gold_rows if row["category"] in {"mixed_chat", "english_heavy"}]
    base_ref_tokens = 0
    base_matched_tokens = 0
    base_char_edits = 0
    base_ref_chars = 0
    ref_eng_total = 0
    eng_missing = 0
    idempotent = 0
    deva_digit_rows_after = 0
    base_digit_rows_before = 0
    for row in selected:
        source = row["input"]
        expected = row["expected"]
        base_result = normalize(source)
        base_toks = eval_tokens(base_result.text)
        exp_toks = eval_tokens(expected)
        edits = token_edit_distance(exp_toks, base_toks)
        base_ref_tokens += len(exp_toks)
        base_matched_tokens += max(0, len(exp_toks) - edits)
        base_ref_chars += len(expected)
        base_char_edits += char_distance(expected, base_result.text)
        speech = pre_tts_normalize(source)
        if pre_tts_normalize(speech.text).text == speech.text:
            idempotent += 1
        if ASCII_DIGIT_RE.search(source):
            base_digit_rows_before += 1
        if DEVA_DIGIT_RE.search(speech.text):
            deva_digit_rows_after += 1
        ref_eng = _english_reference_tokens(
            expected, wordlist, all_latin=row["category"] == "english_heavy"
        )
        missing, total, _ = _english_fnr(ref_eng, speech.text)
        ref_eng_total += total
        eng_missing += missing
    return {
        "performed": True,
        "rows": len(selected),
        "categories": ["mixed_chat", "english_heavy"],
        "base_normalize_token_accuracy_vs_expected": round(
            base_matched_tokens / base_ref_tokens, 6
        )
        if base_ref_tokens
        else 0.0,
        "base_normalize_cer_vs_expected": round(base_char_edits / base_ref_chars, 6)
        if base_ref_chars
        else 0.0,
        "pre_tts_false_normalization_rate": round(eng_missing / ref_eng_total, 6)
        if ref_eng_total
        else 0.0,
        "reference_english_tokens": ref_eng_total,
        "pre_tts_idempotence_rate": round(idempotent / len(selected), 6) if selected else 0.0,
        "rows_with_ascii_digits_before": base_digit_rows_before,
        "rows_with_devanagari_digits_after": deva_digit_rows_after,
        "note": (
            "pre_tts intentionally rewrites digits/times/symbols after base normalization, "
            "so token accuracy vs gold expected is reported for the base normalize() step "
            "while speech-specific changes are scored separately."
        ),
    }


def _pre_tts_fnr_rows(
    rows: list[tuple[str, str]], wordlist: frozenset[str]
) -> dict[str, Any]:
    """Compute English preservation FNR for pre-TTS over (label, text) rows."""
    ref_eng_total = 0
    eng_missing = 0
    missing_examples: list[dict[str, str]] = []
    for label, text in rows:
        ref_eng = _english_reference_tokens(text, wordlist)
        result = pre_tts_normalize(text)
        missing, total, missing_tokens = _english_fnr(ref_eng, result.text)
        ref_eng_total += total
        eng_missing += missing
        if missing_tokens and len(missing_examples) < 8:
            missing_examples.append({"id": label, "missing": ",".join(missing_tokens)})
    return {
        "reference_english_tokens": ref_eng_total,
        "missing_english_tokens": eng_missing,
        "false_normalization_rate": round(eng_missing / ref_eng_total, 6)
        if ref_eng_total
        else 0.0,
        "missing_examples": missing_examples,
    }


def check_audio_tools() -> dict[str, Any]:
    """Detect local ASR/TTS tooling; audio round-trip is not run in this evaluator."""
    checked: list[dict[str, Any]] = []
    available: list[str] = []
    for name in AUDIO_TOOL_NAMES:
        module_name = name.replace("-", "_")
        cli_path = shutil.which(name)
        module_ok = False
        if module_name.isidentifier():
            try:
                module_ok = importlib.util.find_spec(module_name) is not None
            except (ImportError, ValueError):
                module_ok = False
        checked.append({"name": name, "cli": cli_path, "python_module": module_ok})
        if cli_path is not None or module_ok:
            available.append(name)
    if available:
        reason = (
            "local ASR/TTS tooling detected ("
            + ", ".join(available)
            + "), but this lightweight evaluator does not invoke ASR/TTS inference; "
            "text-side metrics only"
        )
    else:
        reason = (
            "no local ASR/TTS runtime installed (checked: "
            + ", ".join(AUDIO_TOOL_NAMES)
            + "); audio round-trip skipped"
        )
    return {
        "performed": False,
        "reason": reason,
        "tools_checked": checked,
        "available_tools": available,
        "wav_inputs_present": (
            (ROOT / "data" / "raw" / "speech" / "slr143").exists()
            and any((ROOT / "data" / "raw" / "speech").glob("*.tgz"))
        ),
        "metrics_claimed": None,
    }


def _make_readiness_pairs(
    grouped: dict[str, list[tuple[str, str]]], *, limit: int = READINESS_MIN_PAIRS
) -> list[dict[str, Any]]:
    """Build before/after post-ASR pairs from SLR143 (changed rows first, then unchanged)."""
    changed: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []
    for speaker in ("male", "female"):
        for audio_id, sentence in grouped.get(speaker, []):
            cleaned = post_asr_normalize(sentence).text
            pair = {
                "id": f"slr143:{speaker}:{audio_id}",
                "source": "slr143",
                "speaker": speaker,
                "before": sentence,
                "after": cleaned,
                "changed": cleaned != sentence,
            }
            if cleaned != sentence and len(changed) < 18:
                changed.append(pair)
            elif cleaned == sentence and len(unchanged) < 24:
                unchanged.append(pair)
    pairs = changed + unchanged
    if len(pairs) < limit:
        seen = {pair["id"] for pair in pairs}
        for speaker in ("male", "female"):
            for audio_id, sentence in grouped.get(speaker, []):
                pair_id = f"slr143:{speaker}:{audio_id}"
                if pair_id in seen:
                    continue
                cleaned = post_asr_normalize(sentence).text
                pairs.append(
                    {
                        "id": pair_id,
                        "source": "slr143",
                        "speaker": speaker,
                        "before": sentence,
                        "after": cleaned,
                        "changed": cleaned != sentence,
                    }
                )
                seen.add(pair_id)
                if len(pairs) >= limit:
                    break
            if len(pairs) >= limit:
                break
    return pairs[: max(limit, 40)]


def _pre_tts_readiness_pairs(
    mixed_lines: list[str],
    gold_rows: list[dict[str, str]],
    heldout_rows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """Build code-mixed before/after pre-TTS pairs from fixture and held-out rows."""
    pairs: list[dict[str, Any]] = []
    for row in gold_rows:
        if row["category"] == "mixed_chat" and len(pairs) < 20:
            pairs.append(
                {
                    "id": f"gold:mixed_chat:{len(pairs) + 1:02d}",
                    "source": "tests/fixtures/gold_eval_v2.jsonl",
                    "before": row["input"],
                    "after": pre_tts_normalize(row["input"]).text,
                }
            )
    for index, line in enumerate(mixed_lines[:12], 1):
        pairs.append(
            {
                "id": f"mixed50:{index:02d}",
                "source": "tests/fixtures/mixed_sentences_50.txt",
                "before": line,
                "after": pre_tts_normalize(line).text,
            }
        )
    real_rows = [row for row in heldout_rows if row.get("category") in {"real_latin", "real_mixed"}]
    for index, row in enumerate(real_rows[:12], 1):
        pairs.append(
            {
                "id": f"heldout_real:{row.get('row_id', index)}",
                "source": "tests/fixtures/heldout_real_v3.jsonl",
                "before": row["input"],
                "after": pre_tts_normalize(row["input"]).text,
            }
        )
    return pairs


def _environment() -> dict[str, Any]:
    """Collect runtime environment metadata."""
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "os": platform.system(),
        "os_release": platform.release(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
    }


def _pvd_info(pvd_path: Path | None) -> dict[str, Any]:
    """Return metadata for the default (seed) PVD used by speech evaluation."""
    if pvd_path is None:
        return {"path": "default shipped seed PVD", "used": "default"}
    pvd = VariantDictionary.load(pvd_path)
    payload = json.loads(pvd_path.read_text(encoding="utf-8"))
    return {
        "path": _display(pvd_path),
        "entries": pvd.size(),
        "codes": len(payload.get("entries", {})) if isinstance(payload, dict) else 0,
        "sha256": _sha256(pvd_path),
        "source": str(payload.get("source", "")) if isinstance(payload, dict) else "",
        "license": str(payload.get("license", "")) if isinstance(payload, dict) else "",
        "used": "default seed PVD (real-corpus PVD is evaluated in scripts/benchmark_v3.py)",
    }


def build_report(
    *,
    gold_path: Path,
    mixed_50_path: Path,
    wordlist_path: Path,
    slr143_dir: Path,
    slr54_path: Path,
    heldout_path: Path,
) -> dict[str, Any]:
    """Run speech evaluations and return the report payload."""
    wordlist = load_wordlist(wordlist_path)
    gold_rows = load_gold(gold_path)
    mixed_lines = load_lines(mixed_50_path)
    heldout_rows: list[dict[str, str]] = []
    heldout_performed = False
    if heldout_path.exists():
        heldout_rows = load_jsonl_rows(heldout_path)
        heldout_performed = True

    inputs: dict[str, Any] = {
        "gold_eval": {"path": _display(gold_path), "rows": len(gold_rows)},
        "mixed_50": {"path": _display(mixed_50_path), "rows": len(mixed_lines)},
        "reference_english_wordlist": {
            "path": _display(wordlist_path),
            "words": len(wordlist),
            "sha256": _sha256(wordlist_path),
        },
        "heldout_real": (
            {
                "path": _display(heldout_path),
                "rows": len(heldout_rows),
                "sha256": _sha256(heldout_path),
                "never_used_to_build_pvd": True,
            }
            if heldout_performed
            else {"performed": False, "reason": f"missing {_display(heldout_path)}"}
        ),
    }

    # --- post-ASR on SLR143 ---
    slr143: dict[str, Any]
    readiness_pairs: list[dict[str, Any]] = []
    if slr143_dir.exists():
        grouped = load_slr143(slr143_dir)
        all_rows = grouped.get("male", []) + grouped.get("female", [])
        by_speaker = {
            speaker: _post_asr_summary(rows, wordlist) for speaker, rows in grouped.items()
        }
        slr143 = _post_asr_summary(all_rows, wordlist)
        slr143["by_speaker"] = by_speaker
        slr143["dataset"] = "OpenSLR SLR143 (Nepali TTS, male+female transcripts)"
        slr143["license"] = "CC BY-NC-SA 4.0"
        slr143["transcript_sha256"] = {
            speaker: _sha256(slr143_dir / name)
            for speaker, name in (("male", "MaleVoice.tsv"), ("female", "FemaleVoice.tsv"))
        }
        readiness_pairs = _make_readiness_pairs(grouped)
        noise = evaluate_synthetic_asr_noise(all_rows, wordlist)
        inputs["slr143"] = {
            "transcripts_dir": _display(slr143_dir),
            "rows": len(all_rows),
            "license": "CC BY-NC-SA 4.0",
        }
    else:
        slr143 = {
            "performed": False,
            "reason": f"missing SLR143 transcripts in {_display(slr143_dir)}",
        }
        noise = {
            "performed": False,
            "reason": "SLR143 transcripts not available",
        }
        inputs["slr143"] = {"transcripts_dir": _display(slr143_dir), "rows": 0}

    # --- post-ASR on SLR54 held-out split ---
    slr54: dict[str, Any]
    if slr54_path.exists():
        slr54_rows = load_slr54_holdout(slr54_path)
        slr54 = _post_asr_summary(slr54_rows, wordlist)
        slr54["dataset"] = "OpenSLR SLR54 held-out transcript split"
        slr54["license"] = "CC BY-SA 4.0 (Google, OpenSLR SLR54)"
        slr54["split"] = "deterministic SHA-256 prefix '00' holdout (never used in PVD training)"
        slr54["source_sha256"] = _sha256(slr54_path)
        inputs["slr54"] = {
            "path": _display(slr54_path),
            "holdout_rows": len(slr54_rows),
            "license": "CC BY-SA 4.0",
        }
    else:
        slr54 = {"performed": False, "reason": f"missing {_display(slr54_path)}"}
        inputs["slr54"] = {"performed": False, "reason": f"missing {_display(slr54_path)}"}

    # --- pre-TTS readiness ---
    gold_pre_tts = _evaluate_gold_pre_tts(gold_rows, wordlist)
    mixed_rows = [(f"mixed50:{i}", line) for i, line in enumerate(mixed_lines, 1)]
    mixed_coverage = _coverage_from_pre_tts(mixed_rows)
    mixed_coverage["false_normalization"] = _pre_tts_fnr_rows(mixed_rows, wordlist)

    real_code_rows = [
        (str(row.get("row_id", index)), row["input"])
        for index, row in enumerate(heldout_rows, 1)
        if row.get("category") in {"real_latin", "real_mixed"}
    ]
    if heldout_performed and real_code_rows:
        real_coverage = _coverage_from_pre_tts(real_code_rows)
        real_coverage["false_normalization"] = _pre_tts_fnr_rows(real_code_rows, wordlist)
        real_coverage["categories"] = ["real_latin", "real_mixed"]
        real_coverage["dataset"] = "held-out real corpus sample (never used to build PVD)"
    else:
        real_coverage = {
            "performed": False,
            "reason": "held-out real fixture not available (tests/fixtures/heldout_real_v3.jsonl)",
        }

    probe_results: list[dict[str, Any]] = []
    for index, (source, expected, label) in enumerate(FEATURE_PROBES, 1):
        actual = pre_tts_normalize(source).text
        probe_results.append(
            {
                "id": f"probe:{index:02d}",
                "label": label,
                "before": source,
                "after": actual,
                "expected": expected,
                "passed": actual == expected,
                "idempotent": pre_tts_normalize(actual).text == actual,
            }
        )
    probes_passed = sum(1 for probe in probe_results if bool(probe["passed"]))

    pre_tts_pairs = _pre_tts_readiness_pairs(mixed_lines, gold_rows, heldout_rows)

    report: dict[str, Any] = {
        "report_version": "1.0",
        "generated_by": "scripts/eval_speech_v3.py",
        "environment": _environment(),
        "inputs": inputs,
        "definitions": {
            "eval_tokenizer": EVAL_TOKEN_RE.pattern,
            "cer": "character Levenshtein distance / reference characters (micro)",
            "wer": "evaluation-token edit distance (S+D+I) / reference tokens (micro)",
            "false_normalization_rate": (
                "reference English tokens (Latin tokens in reference wordlist; all Latin "
                "tokens for english_heavy rows) missing from actual Latin multiset / total"
            ),
            "post_asr_drift": (
                "CER/WER between raw transcript and post_asr_normalize(raw); lower is more "
                "conservative. Raw transcripts are the reference."
            ),
            "pre_tts_coverage": (
                "T=Latin tokens, E=English-wordlist guarded, R=PVD resolved, U=unresolved; "
                "raw=R/T; honest=R/(T-E)"
            ),
            "honesty": (
                "SLR143 transcripts are real CC BY-NC-SA 4.0 data; synthetic ASR noise and "
                "feature probes are clearly labeled synthetic. No audio/ASR/TTS metrics are "
                "claimed because no local audio runtime is installed."
            ),
        },
        "audio_checks": check_audio_tools(),
        "post_asr": {
            "slr143": slr143,
            "slr54_holdout": slr54,
            "synthetic_asr_noise": noise,
        },
        "pre_tts": {
            "gold_mixed_english": gold_pre_tts,
            "mixed_50": mixed_coverage,
            "real_code_mixed_holdout": real_coverage,
            "feature_probes": probe_results,
            "feature_probes_passed": f"{probes_passed}/{len(probe_results)}",
            "pvd": _pvd_info(None),
        },
        "readiness_pairs": {
            "post_asr_slr": readiness_pairs,
            "post_asr_slr_count": len(readiness_pairs),
            "pre_tts": pre_tts_pairs,
            "pre_tts_count": len(pre_tts_pairs),
        },
    }
    report["summary"] = {
        "slr143_rows": slr143.get("rows", 0),
        "slr143_post_asr_drift_cer": slr143.get("cer_raw_vs_normalized"),
        "slr143_post_asr_fnr": slr143.get("false_normalization_rate"),
        "slr54_holdout_rows": slr54.get("rows", 0),
        "slr54_post_asr_drift_cer": slr54.get("cer_raw_vs_normalized"),
        "synthetic_noise_rows": noise.get("rows", 0),
        "synthetic_noise_normalized_cer": noise.get("normalized_cer_vs_reference"),
        "pre_tts_gold_fnr": gold_pre_tts.get("pre_tts_false_normalization_rate"),
        "pre_tts_real_latin_honest_coverage": real_coverage.get("honest_coverage"),
        "feature_probes_passed": f"{probes_passed}/{len(probe_results)}",
        "post_asr_pairs": len(readiness_pairs),
        "pre_tts_pairs": len(pre_tts_pairs),
        "audio_roundtrip_performed": False,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the speech evaluation CLI and return a process exit code."""
    parser = argparse.ArgumentParser(
        prog="eval_speech_v3.py",
        description="Speech/voice normalization evaluation (v0.3.0).",
    )
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--mixed-50", type=Path, default=DEFAULT_MIXED_50)
    parser.add_argument("--reference-wordlist", type=Path, default=DEFAULT_WORDLIST)
    parser.add_argument("--slr143-dir", type=Path, default=DEFAULT_SLR143_DIR)
    parser.add_argument("--slr54", type=Path, default=DEFAULT_SLR54)
    parser.add_argument("--heldout", type=Path, default=DEFAULT_HELDOUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    try:
        report = build_report(
            gold_path=Path(args.gold),
            mixed_50_path=Path(args.mixed_50),
            wordlist_path=Path(args.reference_wordlist),
            slr143_dir=Path(args.slr143_dir),
            slr54_path=Path(args.slr54),
            heldout_path=Path(args.heldout),
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    summary = report["summary"]
    sys.stdout.write(
        f"Speech evaluation complete: SLR143 rows={summary['slr143_rows']} "
        f"drift_CER={summary['slr143_post_asr_drift_cer']} "
        f"SLR54_holdout={summary['slr54_holdout_rows']} "
        f"noise_normalized_CER={summary['synthetic_noise_normalized_cer']} "
        f"probes={summary['feature_probes_passed']} -> {out_path}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
