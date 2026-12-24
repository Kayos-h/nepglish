"""Opt-in real-corpus bigram/surface tie-breaker for D20 collision codes.

Loads ``nepglish_norm/data/context_bigrams_v3.json``, trained by
``scripts/train_context_bigrams_v3.py`` from real Devanagari/Romanized corpus
evidence. Only used when ``normalize(..., corpus_context=True)`` (default off)
for the collision codes M, HN, GRN, GRKO, PNI, MLE; candidates are always
intersected with the PVD candidates supplied to ``normalize``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "data" / "context_bigrams_v3.json"

SURFACE_WEIGHT = 0.5
BIGRAM_WEIGHT = 3.0
ATTACH_WEIGHT = 0.5
PRIOR_WEIGHT = 0.2
SURFACE_SMOOTHING = 0.5
MIN_BIGRAM_COUNT = 3
MIN_CANDIDATE_TOTAL = 500
MIN_MARGIN = 0.5
"""Scoring constants documented in DECISIONS.md (D28); tuned on corpus evidence."""


@dataclass(frozen=True)
class CandidateStats:
    """Real Devanagari context statistics for one canonical candidate."""

    total: int
    left_total: int
    right_total: int
    left: Mapping[str, int]
    right: Mapping[str, int]
    attached_prev: Mapping[str, int]


@dataclass(frozen=True)
class CodeModel:
    """Context model for one phonetic code."""

    candidates: Mapping[str, CandidateStats]
    surface: Mapping[str, Mapping[str, int]]


@dataclass(frozen=True)
class BigramModel:
    """Loaded context model with provenance metadata."""

    version: str
    source: str
    license: str
    codes: Mapping[str, CodeModel]


def _parse_int_map(value: Any, label: str) -> dict[str, int]:
    """Validate and copy a string->non-negative-int mapping."""
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    result: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str) or isinstance(count, bool) or not isinstance(count, int):
            raise ValueError(f"{label} must map strings to integers")
        if count < 0:
            raise ValueError(f"{label} contains a negative count")
        result[key] = count
    return result


@lru_cache(maxsize=8)
def _load_bigram_model_cached(resolved_path: str) -> BigramModel:
    """Load, validate and cache a bigram model for a resolved path string."""
    resolved = Path(resolved_path)
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid bigram model JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("bigram model root must be an object")
    codes_raw = payload.get("codes")
    if not isinstance(codes_raw, dict):
        raise ValueError("bigram model 'codes' must be an object")
    codes: dict[str, CodeModel] = {}
    for code, code_raw in codes_raw.items():
        if not isinstance(code, str) or not isinstance(code_raw, dict):
            raise ValueError(f"invalid code entry {code!r}")
        candidates_raw = code_raw.get("candidates")
        surface_raw = code_raw.get("surface", {})
        if not isinstance(candidates_raw, dict) or not isinstance(surface_raw, dict):
            raise ValueError(f"code {code!r}: candidates/surface must be objects")
        candidates: dict[str, CandidateStats] = {}
        for word, stats_raw in candidates_raw.items():
            if not isinstance(word, str) or not isinstance(stats_raw, dict):
                raise ValueError(f"code {code!r}: invalid candidate entry")
            total = stats_raw.get("total")
            left_total = stats_raw.get("left_total")
            right_total = stats_raw.get("right_total")
            if (
                isinstance(total, bool)
                or not isinstance(total, int)
                or total < 0
                or isinstance(left_total, bool)
                or not isinstance(left_total, int)
                or left_total < 0
                or isinstance(right_total, bool)
                or not isinstance(right_total, int)
                or right_total < 0
            ):
                raise ValueError(f"code {code!r}, word {word!r}: invalid totals")
            candidates[word] = CandidateStats(
                total=total,
                left_total=left_total,
                right_total=right_total,
                left=_parse_int_map(stats_raw.get("left", {}), f"{code}.{word}.left"),
                right=_parse_int_map(stats_raw.get("right", {}), f"{code}.{word}.right"),
                attached_prev=_parse_int_map(
                    stats_raw.get("attached_prev", {}), f"{code}.{word}.attached_prev"
                ),
            )
        surface: dict[str, dict[str, int]] = {}
        for token, mapping_raw in surface_raw.items():
            if not isinstance(token, str) or not isinstance(mapping_raw, dict):
                raise ValueError(f"code {code!r}: invalid surface mapping")
            surface[token] = _parse_int_map(mapping_raw, f"{code}.surface[{token!r}]")
        codes[code] = CodeModel(candidates=candidates, surface=surface)
    return BigramModel(
        version=str(payload.get("version", "")),
        source=str(payload.get("source", "")),
        license=str(payload.get("license", "")),
        codes=codes,
    )


def load_bigram_model(path: Path | None = None) -> BigramModel:
    """Load and validate the context bigram/surface model (cached by path).

    Args:
        path: Model JSON path; defaults to the shipped v3 model.

    Returns:
        A :class:`BigramModel` with provenance metadata.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the JSON structure is invalid.
    """
    resolved = DEFAULT_MODEL_PATH if path is None else path
    return _load_bigram_model_cached(str(resolved))


def _candidate_score(
    word: str,
    pvd_weight: float,
    *,
    code_model: CodeModel,
    token_key: str,
    prev_dev: str | None,
    next_dev: str | None,
    allowed_count: int,
) -> tuple[float, float]:
    """Return (score, positive evidence weight) for one candidate word.

    Score combines a small PVD prior, exact-spelling surface evidence
    (smoothed share among PVD-allowed candidates), and observed Devanagari
    left/right/attached neighbor counts (log1p when count >= MIN_BIGRAM_COUNT
    and candidate total >= MIN_CANDIDATE_TOTAL).
    """
    score = PRIOR_WEIGHT * math.log(max(pvd_weight, 1e-9))
    evidence = 0.0
    surface_counts = code_model.surface.get(token_key, {})
    surface_total = sum(surface_counts.values())
    if surface_total > 0:
        count = surface_counts.get(word, 0)
        probability = (count + SURFACE_SMOOTHING) / (
            surface_total + SURFACE_SMOOTHING * max(allowed_count, 1)
        )
        score += SURFACE_WEIGHT * math.log(probability)
        if count > 0:
            evidence += SURFACE_WEIGHT
    stats = code_model.candidates.get(word)
    if stats is None or stats.total < MIN_CANDIDATE_TOTAL:
        return score, evidence
    if prev_dev is not None:
        count = stats.left.get(prev_dev, 0)
        if count >= MIN_BIGRAM_COUNT:
            score += BIGRAM_WEIGHT * math.log1p(count)
            evidence += BIGRAM_WEIGHT
        attached = stats.attached_prev.get(prev_dev, 0)
        if attached > 0:
            score += ATTACH_WEIGHT * math.log1p(attached)
            evidence += ATTACH_WEIGHT
    if next_dev is not None:
        count = stats.right.get(next_dev, 0)
        if count >= MIN_BIGRAM_COUNT:
            score += BIGRAM_WEIGHT * math.log1p(count)
            evidence += BIGRAM_WEIGHT
    return score, evidence


def choose_bigram_candidate(
    model: BigramModel,
    *,
    code: str,
    token_text: str,
    candidates: list[tuple[str, float]],
    prev_dev: str | None,
    next_dev: str | None,
) -> str | None:
    """Choose a candidate for ``code`` using the real-corpus context model.

    Args:
        model: Loaded bigram/surface model.
        code: Phonetic code of the token (uppercase).
        token_text: Original Latin token text (surface evidence key).
        candidates: PVD candidates ``(word, weight)`` for the token.
        prev_dev: Devanagari-mapped previous token, or ``None``.
        next_dev: Devanagari-mapped next token, or ``None``.

    Returns:
        The chosen word if a unique candidate has positive evidence and a score
        margin of at least ``MIN_MARGIN``; otherwise ``None``.
    """
    code_model = model.codes.get(code)
    if code_model is None or not candidates:
        return None
    token_key = token_text.lower().replace("\u2019", "'")
    allowed = [(word, weight) for word, weight in candidates]
    allowed_count = len(allowed)
    scored: list[tuple[str, float, float]] = []
    for word, weight in allowed:
        score, evidence = _candidate_score(
            word,
            weight,
            code_model=code_model,
            token_key=token_key,
            prev_dev=prev_dev,
            next_dev=next_dev,
            allowed_count=allowed_count,
        )
        scored.append((word, score, evidence))
    positive = [item for item in scored if item[2] > 0.0]
    if not positive:
        return None
    positive.sort(key=lambda item: (-item[1], item[0]))
    best_word, best_score, best_evidence = positive[0]
    if best_evidence <= 0.0:
        return None
    if len(positive) > 1 and best_score - positive[1][1] < MIN_MARGIN:
        return None
    return best_word
