"""Opt-in real-corpus bigram/surface tie-breaker for D20 collision codes.

Loads ``nepglish_norm/data/context_bigrams_v3.json``, trained by
``scripts/train_context_bigrams_v3.py`` from real Devanagari/Romanized corpus
evidence. Only used when ``normalize(..., corpus_context=True)`` (default off)
for the collision codes M, HN, GRN, GRKO, PNI, MLE; candidates are always
intersected with the PVD candidates supplied to ``normalize``.

The loaded model is deeply read-only and cached by resolved path plus
``(mtime_ns, size)``. An adversarial rewrite that preserves both size and
mtime is not detected by the fingerprint; restart the process or write a new
path in that case. Decision rules and constants are documented in
DECISIONS.md D28.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "data" / "context_bigrams_v3.json"

SURFACE_WEIGHT = 0.05
"""Small tie-break bonus for exact-spelling frequency when contextual evidence exists."""
SURFACE_NON_TOP_WEIGHT = 0.5
"""Extra spelling bonus when the surface-mapped word is not the PVD top candidate.

Spelling-specific variants (e.g. ``hoina`` -> ``होइन`` when the unigram top is
``हुन्``) can outweigh a noisy neighbor bigram, while a majority-spelling map to
the PVD top (e.g. ``ma`` -> ``म``) gets no extra weight.
"""
SURFACE_FALLBACK_WEIGHT = 0.15
"""Bonus for a non-top surface-mapped candidate when no contextual evidence exists."""
BIGRAM_WEIGHT = 3.0
ATTACH_WEIGHT = 0.5
PRIOR_WEIGHT = 0.2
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
def _load_bigram_model_cached(resolved_path: str, mtime_ns: int, size: int) -> BigramModel:
    """Load, validate and cache a bigram model for a path + fingerprint."""
    del mtime_ns, size  # part of the cache key; content is read from resolved_path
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
                left=MappingProxyType(
                    _parse_int_map(stats_raw.get("left", {}), f"{code}.{word}.left")
                ),
                right=MappingProxyType(
                    _parse_int_map(stats_raw.get("right", {}), f"{code}.{word}.right")
                ),
                attached_prev=MappingProxyType(
                    _parse_int_map(
                        stats_raw.get("attached_prev", {}), f"{code}.{word}.attached_prev"
                    )
                ),
            )
        surface: dict[str, Mapping[str, int]] = {}
        for token, mapping_raw in surface_raw.items():
            if not isinstance(token, str) or not isinstance(mapping_raw, dict):
                raise ValueError(f"code {code!r}: invalid surface mapping")
            surface[token] = MappingProxyType(
                _parse_int_map(mapping_raw, f"{code}.surface[{token!r}]")
            )
        codes[code] = CodeModel(
            candidates=MappingProxyType(candidates), surface=MappingProxyType(surface)
        )
    return BigramModel(
        version=str(payload.get("version", "")),
        source=str(payload.get("source", "")),
        license=str(payload.get("license", "")),
        codes=MappingProxyType(codes),
    )


def load_bigram_model(path: Path | None = None) -> BigramModel:
    """Load and validate the context bigram/surface model.

    The loaded model is deeply read-only (mappings are ``MappingProxyType``) and
    cached by resolved absolute path plus ``(mtime_ns, size)`` so replacing the
    file invalidates the entry. If the path is missing, ``FileNotFoundError``
    propagates; invalid JSON/shape raises ``ValueError``.

    Args:
        path: Model JSON path; defaults to the shipped v3 model.

    Returns:
        A :class:`BigramModel` with provenance metadata.
    """
    candidate = DEFAULT_MODEL_PATH if path is None else path
    resolved = candidate.resolve()
    try:
        stat = resolved.stat()
    except OSError as exc:
        raise FileNotFoundError(f"bigram model not found: {candidate}") from exc
    return _load_bigram_model_cached(str(resolved), stat.st_mtime_ns, stat.st_size)


def _candidate_score(
    word: str,
    pvd_weight: float,
    *,
    code_model: CodeModel,
    token_key: str,
    prev_dev: str | None,
    next_dev: str | None,
) -> tuple[float, float, int]:
    """Return (contextual score, contextual evidence, surface count) for a word.

    The contextual score combines a small PVD prior with observed Devanagari
    left/right/attached neighbor counts (log1p when count >= MIN_BIGRAM_COUNT
    and candidate total >= MIN_CANDIDATE_TOTAL). Surface spelling counts are
    returned separately and added by :func:`choose_bigram_candidate` only as a
    small bonus, never as a negative log-probability penalty (a majority
    surface spelling must not drown out stronger neighbor evidence). Contextual
    evidence is positive only when at least one neighbor count reaches its
    threshold.
    """
    score = PRIOR_WEIGHT * math.log(max(pvd_weight, 1e-9))
    context_evidence = 0.0
    surface_count = code_model.surface.get(token_key, {}).get(word, 0)
    stats = code_model.candidates.get(word)
    if stats is None or stats.total < MIN_CANDIDATE_TOTAL:
        return score, context_evidence, surface_count
    if prev_dev is not None:
        count = stats.left.get(prev_dev, 0)
        if count >= MIN_BIGRAM_COUNT:
            score += BIGRAM_WEIGHT * math.log1p(count)
            context_evidence += BIGRAM_WEIGHT
        attached = stats.attached_prev.get(prev_dev, 0)
        if attached > 0:
            score += ATTACH_WEIGHT * math.log1p(attached)
            context_evidence += ATTACH_WEIGHT
    if next_dev is not None:
        count = stats.right.get(next_dev, 0)
        if count >= MIN_BIGRAM_COUNT:
            score += BIGRAM_WEIGHT * math.log1p(count)
            context_evidence += BIGRAM_WEIGHT
    return score, context_evidence, surface_count


def _unique_top(scored: list[tuple[str, float]]) -> str | None:
    """Return the top word if it leads by at least MIN_MARGIN, else None."""
    if not scored:
        return None
    ordered = sorted(scored, key=lambda item: (-item[1], item[0]))
    if len(ordered) > 1 and ordered[0][1] - ordered[1][1] < MIN_MARGIN:
        return None
    return ordered[0][0]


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

    Decision order (documented in DECISIONS.md D28):

    1. Contextual path: candidates with positive Devanagari neighbor evidence
       (left/right count >= MIN_BIGRAM_COUNT or attached-prev evidence) compete
       on prior + log-count context score + a small exact-spelling bonus
       (SURFACE_WEIGHT); the top must lead by MIN_MARGIN.
    2. Surface-only fallback: when no candidate has contextual evidence, an
       exact-spelling surface mapping may select a candidate only if it is NOT
       the PVD top candidate and beats the top candidate's prior score by
       MIN_MARGIN. This lets spelling-specific variants (e.g. ``hoina`` ->
       ``होइन``) resolve without letting a shuddha-biased majority spelling
       (e.g. ``ma`` -> ``म``) guess a below-threshold top candidate; ambiguous
       tokens with neither context nor a distinct surface spelling stay
       unresolved.

    Args:
        model: Loaded bigram/surface model.
        code: Phonetic code of the token (uppercase).
        token_text: Original Latin token text (surface evidence key).
        candidates: PVD candidates ``(word, weight)`` for the token.
        prev_dev: Devanagari-mapped previous token, or ``None``.
        next_dev: Devanagari-mapped next token, or ``None``.

    Returns:
        The chosen word, or ``None`` when evidence is absent or not decisive.
    """
    code_model = model.codes.get(code)
    if code_model is None or not candidates:
        return None
    token_key = token_text.lower().replace("\u2019", "'")
    rows: list[tuple[str, float, float, int]] = []
    for word, weight in candidates:
        score, evidence, surface_count = _candidate_score(
            word,
            weight,
            code_model=code_model,
            token_key=token_key,
            prev_dev=prev_dev,
            next_dev=next_dev,
        )
        rows.append((word, score, evidence, surface_count))
    contextual = [(word, score) for word, score, evidence, _ in rows if evidence > 0.0]
    top_word = candidates[0][0]
    if contextual:
        scored: list[tuple[str, float]] = []
        for word, base_score, evidence, surface_count in rows:
            if evidence <= 0.0:
                continue
            score = base_score
            if surface_count > 0:
                bonus_weight = SURFACE_WEIGHT
                if word != top_word:
                    bonus_weight += SURFACE_NON_TOP_WEIGHT
                score += bonus_weight * math.log1p(surface_count)
            scored.append((word, score))
        return _unique_top(scored)
    top_base_score = rows[0][1]
    fallback: list[tuple[str, float]] = []
    for word, base_score, _evidence, surface_count in rows:
        if word == top_word or surface_count <= 0:
            continue
        fallback.append((word, base_score + SURFACE_FALLBACK_WEIGHT * math.log1p(surface_count)))
    chosen = _unique_top(fallback)
    if chosen is None:
        return None
    chosen_score = max(score for word, score in fallback if word == chosen)
    if chosen_score - top_base_score < MIN_MARGIN:
        return None
    return chosen
