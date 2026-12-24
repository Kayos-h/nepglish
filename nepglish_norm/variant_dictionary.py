"""Phonetic Variant Dictionary (PVD) loading, lookup, and corpus expansion.

Stage 5 of the normalization pipeline. A PVD maps phonetic codes to weighted
canonical Devanagari candidates with corpus provenance. The shipped seed lives
at ``nepglish_norm/data/seed_pvd.json`` (see DECISIONS.md D11).
"""

from __future__ import annotations

from pathlib import Path


class VariantDictionary:
    """Mapping from phonetic codes to weighted Devanagari candidates.

    Weights for a code are normalized to sum to 1.0 when loaded or updated.
    Each stored candidate keeps its provenance count alongside its weight.
    """

    @classmethod
    def load(cls, path: Path) -> VariantDictionary:
        """Load a PVD from a JSON file.

        Args:
            path: Path to a PVD JSON file (e.g. ``seed_pvd.json``).

        Returns:
            A new :class:`VariantDictionary` with normalized weights.

        Raises:
            FileNotFoundError: If ``path`` does not exist.
            ValueError: If the JSON structure is invalid.
        """
        raise NotImplementedError

    def lookup(self, code: str) -> list[tuple[str, float]]:
        """Return weighted candidates for ``code`` sorted by weight descending.

        Args:
            code: Phonetic code to look up.

        Returns:
            List of ``(devanagari_word, weight)`` pairs, heaviest first; an
            empty list when the code is unknown.
        """
        raise NotImplementedError

    def add(self, code: str, word: str, weight: float) -> None:
        """Add weight to a candidate and keep the code's weights normalized.

        Args:
            code: Phonetic code bucket.
            word: Canonical Devanagari (or exact) form.
            weight: Non-negative weight to add for ``word``.

        Raises:
            ValueError: If ``weight`` is negative.
        """
        raise NotImplementedError

    def save(self, path: Path) -> None:
        """Persist the dictionary to a JSON file.

        Args:
            path: Destination path for the JSON file.
        """
        raise NotImplementedError

    def size(self) -> int:
        """Return the number of canonical entries across all codes.

        Returns:
            Total count of stored ``(code, word)`` candidates.
        """
        raise NotImplementedError


def expand_from_corpus(
    path: Path,
    min_count: int,
    *,
    pvd: VariantDictionary | None = None,
) -> VariantDictionary:
    """Update a PVD from a ``(romanized, devanagari, count)`` TSV file.

    Rows below ``min_count`` are ignored. For each row the code is derived
    with :func:`nepglish_norm.phonetic_code.phonetic_code` and the candidate is
    added with the row count as provenance. The helper never runs at import
    time and never writes to disk; the caller decides whether to ``save()``.

    Args:
        path: TSV file path with three tab-separated columns.
        min_count: Minimum corpus count for a row to be applied.
        pvd: Dictionary to update. When ``None``, a fresh copy of the shipped
            default seed PVD is loaded.

    Returns:
        The updated :class:`VariantDictionary`.
    """
    raise NotImplementedError
