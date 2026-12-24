"""Phonetic Variant Dictionary (PVD) loading, lookup, and corpus expansion.

Stage 5 of the normalization pipeline. A PVD maps phonetic codes to weighted
canonical Devanagari candidates with corpus provenance. The shipped seed lives
at ``nepglish_norm/data/seed_pvd.json`` (see DECISIONS.md D9 and D11).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from nepglish_norm.phonetic_code import phonetic_code

DEFAULT_SEED_PATH = Path(__file__).resolve().parent / "data" / "seed_pvd.json"
"""Location of the shipped seed PVD inside the package."""


class VariantDictionary:
    """Mapping from phonetic codes to weighted Devanagari candidates.

    Weights for a code are normalized to sum to 1.0 on load, on lookup, and on
    save. Each stored candidate keeps its provenance count alongside its raw
    weight; ``lookup`` and ``save`` expose normalized weights sorted by weight
    descending (ties broken by word for determinism).
    """

    def __init__(self, *, source: str = "", version: str = "1.0") -> None:
        """Create an empty dictionary with PVD metadata."""
        self._metadata: dict[str, Any] = {"version": version, "source": source}
        self._entries: dict[str, dict[str, float]] = {}
        self._counts: dict[str, dict[str, int]] = {}

    @classmethod
    def load(cls, path: Path) -> VariantDictionary:
        """Load a PVD from a JSON file.

        Accepts two-element ``[word, weight]`` entries (provenance 0) and the
        canonical three-element ``[word, weight, count]`` entries. Weights are
        normalized per code to sum to 1.0 on load.

        Args:
            path: Path to a PVD JSON file (e.g. ``seed_pvd.json``).

        Returns:
            A new :class:`VariantDictionary` with normalized weights.

        Raises:
            FileNotFoundError: If ``path`` does not exist.
            ValueError: If the JSON structure is invalid.
        """
        raw_text = path.read_text(encoding="utf-8")
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid PVD JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError("PVD root must be a JSON object")
        entries = payload.get("entries")
        if not isinstance(entries, dict):
            raise ValueError("PVD 'entries' must be a JSON object")
        metadata: dict[str, Any] = {
            key: value for key, value in payload.items() if key != "entries"
        }
        metadata.setdefault("version", "1.0")
        metadata.setdefault("source", "")
        instance = cls(
            source=str(metadata.get("source", "")),
            version=str(metadata.get("version", "1.0")),
        )
        instance._metadata = metadata
        for code_key, bucket in entries.items():
            code = _clean_code(code_key)
            if not code:
                raise ValueError("PVD contains an empty code")
            if not isinstance(bucket, list):
                raise ValueError(f"PVD bucket for {code!r} must be a list")
            for entry in bucket:
                word, weight, count = _parse_entry(entry, code)
                if weight <= 0.0:
                    continue
                instance._raw_add(code, word, weight)
                instance._counts.setdefault(code, {})[word] = (
                    instance._counts.setdefault(code, {}).get(word, 0) + count
                )
        # Normalize raw weights per code on load (requirement: normalized on load).
        for code in list(instance._entries):
            total = sum(instance._entries[code].values())
            if total <= 0.0:
                del instance._entries[code]
                instance._counts.pop(code, None)
                continue
            instance._entries[code] = {
                word: weight / total for word, weight in instance._entries[code].items()
            }
        return instance

    def _raw_add(self, code: str, word: str, weight: float) -> None:
        """Accumulate a raw weight for ``word`` under an already-clean code."""
        bucket = self._entries.setdefault(code, {})
        bucket[word] = bucket.get(word, 0.0) + weight

    def _add_with_count(self, code: str, word: str, weight: float, count: int) -> None:
        """Accumulate weight and provenance count (used by corpus expansion)."""
        clean = _clean_code(code)
        _validate_add(clean, word, weight)
        self._raw_add(clean, word, weight)
        counts = self._counts.setdefault(clean, {})
        counts[word] = counts.get(word, 0) + count

    def lookup(self, code: str) -> list[tuple[str, float]]:
        """Return weighted candidates for ``code`` sorted by weight descending.

        Args:
            code: Phonetic code to look up (matched case-insensitively after
                stripping surrounding whitespace).

        Returns:
            List of ``(devanagari_word, weight)`` pairs whose weights sum to
            1.0, heaviest first; an empty list when the code is unknown or
            empty.
        """
        clean = _clean_code(code)
        if not clean:
            return []
        bucket = self._entries.get(clean)
        if not bucket:
            return []
        total = sum(bucket.values())
        if total <= 0.0:
            return []
        weighted = [(word, weight / total) for word, weight in bucket.items()]
        weighted.sort(key=lambda pair: (-pair[1], pair[0]))
        return weighted

    def add(self, code: str, word: str, weight: float) -> None:
        """Add weight to a candidate and keep the code's weights normalized.

        Args:
            code: Phonetic code bucket.
            word: Canonical Devanagari (or exact) form.
            weight: Positive, finite weight to add for ``word``.

        Raises:
            ValueError: If ``code`` or ``word`` is empty, or ``weight`` is not
                a finite positive number.
        """
        clean = _clean_code(code)
        _validate_add(clean, word, weight)
        self._raw_add(clean, word, weight)
        self._counts.setdefault(clean, {}).setdefault(word, 0)

    def save(self, path: Path) -> None:
        """Persist the dictionary to a JSON file with normalized weights.

        Args:
            path: Destination path for the JSON file.
        """
        entries_out: dict[str, list[list[Any]]] = {}
        for code in sorted(self._entries):
            counts = self._counts.get(code, {})
            entries_out[code] = [
                [word, weight, counts.get(word, 0)] for word, weight in self.lookup(code)
            ]
        payload = dict(self._metadata)
        payload["entries"] = entries_out
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        path.write_text(text, encoding="utf-8")

    def size(self) -> int:
        """Return the number of canonical entries across all codes.

        Returns:
            Total count of stored ``(code, word)`` candidates.
        """
        return sum(len(bucket) for bucket in self._entries.values())


def _clean_code(code: str) -> str:
    """Normalize a phonetic code key (strip + uppercase)."""
    return code.strip().upper()


def _validate_add(code: str, word: str, weight: float) -> None:
    """Validate arguments for add/_add_with_count."""
    if not code:
        raise ValueError("code must be non-empty")
    if not word.strip():
        raise ValueError("word must be non-empty")
    if isinstance(weight, bool) or not isinstance(weight, (int, float)):
        raise ValueError("weight must be a number")
    weight_float = float(weight)
    if not math.isfinite(weight_float) or weight_float <= 0.0:
        raise ValueError("weight must be finite and positive")


def _parse_entry(entry: Any, code: str) -> tuple[str, float, int]:
    """Validate one PVD entry and return (word, weight, count)."""
    if not isinstance(entry, list) or len(entry) not in {2, 3}:
        raise ValueError(f"PVD entry in {code!r} must be [word, weight] or [word, weight, count]")
    word = entry[0]
    weight = entry[1]
    count: Any = entry[2] if len(entry) == 3 else 0
    if not isinstance(word, str) or not word.strip():
        raise ValueError(f"PVD entry in {code!r} has an empty word")
    if isinstance(weight, bool) or not isinstance(weight, (int, float)):
        raise ValueError(f"PVD entry for {word!r} has a non-numeric weight")
    weight_float = float(weight)
    if not math.isfinite(weight_float) or weight_float < 0.0:
        raise ValueError(f"PVD entry for {word!r} has an invalid weight")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError(f"PVD entry for {word!r} has an invalid provenance count")
    return word, weight_float, count


def expand_from_corpus(
    path: Path,
    min_count: int,
    *,
    pvd: VariantDictionary | None = None,
) -> VariantDictionary:
    """Update a PVD from a ``(romanized, devanagari, count)`` TSV file.

    Rows below ``min_count`` are ignored. For each row the code is derived
    with :func:`nepglish_norm.phonetic_code.phonetic_code` and the candidate is
    added with the row count as weight and provenance. The helper never runs
    at import time and never writes to disk; the caller decides whether to
    ``save()``.

    Args:
        path: TSV file path with three tab-separated columns. Blank lines and
            lines starting with ``#`` are ignored.
        min_count: Minimum corpus count for a row to be applied (inclusive).
        pvd: Dictionary to update. When ``None``, a fresh copy of the shipped
            default seed PVD is loaded.

    Returns:
        The updated :class:`VariantDictionary`.

    Raises:
        FileNotFoundError: If the TSV or the default seed PVD is missing.
        ValueError: If ``min_count`` is negative or a data row is malformed.
    """
    if min_count < 0:
        raise ValueError("min_count must be non-negative")
    target = pvd if pvd is not None else VariantDictionary.load(DEFAULT_SEED_PATH)
    lines = path.read_text(encoding="utf-8").splitlines()
    for line_number, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        columns = line.split("\t")
        if len(columns) != 3:
            raise ValueError(f"line {line_number}: expected three tab-separated columns")
        romanized, devanagari, count_text = (column.strip() for column in columns)
        if not romanized or not devanagari:
            raise ValueError(f"line {line_number}: romanized and devanagari must be non-empty")
        try:
            count = int(count_text)
        except ValueError as exc:
            raise ValueError(f"line {line_number}: invalid count {count_text!r}") from exc
        if count < 0:
            raise ValueError(f"line {line_number}: negative count")
        if count < min_count:
            continue
        code = phonetic_code(romanized)
        if not code:
            continue
        target._add_with_count(code, devanagari, float(count), count)
    return target
