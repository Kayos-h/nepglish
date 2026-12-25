"""Exact-spelling surface lexicon (v0.4.0, D32).

Loads ``nepglish_norm/data/surface_lexicon_v4.json``, built by
``scripts/build_surface_lexicon_v4.py`` from curated seed variants/overrides
and validated non-holdout training-corpus Romanized tokens. The normalizer
checks this exact-spelling layer before falling back to phonetic-code PVD
lookup, so different Roman spellings that collapse to one phonetic code
(``lai``/``le``, ``ta``/``tatha``, ``tyo``/``thiyo``) are resolved by spelling
where the surface evidence supports it; ambiguous variants (``ma``, ``pani``)
keep their below-threshold candidate distribution.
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

DEFAULT_SURFACE_PATH = Path(__file__).resolve().parent / "data" / "surface_lexicon_v4.json"


@dataclass(frozen=True)
class SurfaceLexicon:
    """Loaded exact-spelling surface lexicon with provenance metadata."""

    version: str
    source: str
    license: str
    entries: Mapping[str, tuple[tuple[str, float, int], ...]]

    def size(self) -> int:
        """Return the number of surface tokens."""
        return len(self.entries)

    def lookup(self, token: str) -> list[tuple[str, float]]:
        """Return ``(word, weight)`` candidates for a Latin token (lowercased)."""
        key = token.lower().replace("\u2019", "'")
        return [(word, weight) for word, weight, _count in self.entries.get(key, ())]


def _load_entries(raw: Any) -> dict[str, tuple[tuple[str, float, int], ...]]:
    if not isinstance(raw, dict):
        raise ValueError("surface lexicon 'entries' must be an object")
    entries: dict[str, tuple[tuple[str, float, int], ...]] = {}
    for token, candidates in raw.items():
        if not isinstance(token, str) or not token:
            raise ValueError("surface lexicon token keys must be non-empty strings")
        if not isinstance(candidates, list) or not candidates:
            raise ValueError(f"surface entry {token!r} must be a non-empty list")
        parsed: list[tuple[str, float, int]] = []
        for item in candidates:
            if not isinstance(item, list) or len(item) < 2:
                raise ValueError(f"surface entry {token!r} has an invalid candidate")
            word = item[0]
            weight = item[1]
            count = item[2] if len(item) >= 3 else 0
            if not isinstance(word, str) or not word:
                raise ValueError(f"surface entry {token!r} word must be a non-empty string")
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight))
                or not 0.0 <= float(weight) <= 1.0
            ):
                raise ValueError(f"surface entry {token!r} weight must be in [0, 1]")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError(f"surface entry {token!r} count must be a non-negative int")
            parsed.append((word, round(float(weight), 6), count))
        parsed.sort(key=lambda pair: (-pair[1], pair[0]))
        entries[token.lower()] = tuple(parsed)
    return entries


@lru_cache(maxsize=4)
def _load_surface_cached(resolved_path: str, mtime_ns: int, size: int) -> SurfaceLexicon:
    del mtime_ns, size
    path = Path(resolved_path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid surface lexicon JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("surface lexicon root must be an object")
    if "entries" not in payload:
        raise ValueError("surface lexicon is missing 'entries'")
    entries = _load_entries(payload["entries"])
    return SurfaceLexicon(
        version=str(payload.get("version", "")),
        source=str(payload.get("source", "")),
        license=str(payload.get("license", "")),
        entries=MappingProxyType(entries),
    )


def load_surface_lexicon(path: Path | None = None) -> SurfaceLexicon:
    """Load, validate and cache the surface lexicon (read-only mappings)."""
    candidate = DEFAULT_SURFACE_PATH if path is None else path
    resolved = candidate.resolve()
    try:
        stat = resolved.stat()
    except OSError as exc:
        raise FileNotFoundError(f"surface lexicon not found: {candidate}") from exc
    return _load_surface_cached(str(resolved), stat.st_mtime_ns, stat.st_size)
