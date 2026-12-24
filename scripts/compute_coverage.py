"""Compute the PVD coverage metric over the 50-sentence A5 test sentence set.

Population (DECISIONS.md D7), counted over Latin tokens produced after
tokenization and mixed-token splitting:

- ``total_latin``: all Latin tokens (T)
- ``english_protected``: kept by the English-wordlist guard (E)
- ``pvd_resolved``: replaced via PVD at or above threshold (R)
- ``unresolved``: kept for any other reason (below threshold or PVD miss) (U)

Invariant: T == E + R + U.
Raw coverage = R / T; honest headline = R / (T - E). Both are reported and
labeled in the final report and LIMITATIONS.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from nepglish_norm.normalize import CONFIDENCE_THRESHOLD
from nepglish_norm.variant_dictionary import VariantDictionary


@dataclass(frozen=True)
class CoverageStats:
    """The four coverage counts and the two derived ratios.

    Attributes:
        total_latin: Total Latin tokens in the sentence set (T).
        english_protected: Tokens preserved by the English wordlist (E).
        pvd_resolved: Tokens replaced via PVD at/above threshold (R).
        unresolved: Tokens kept for other reasons (U).
        raw_coverage: ``R / T`` (``0.0`` if ``T == 0``).
        honest_coverage: ``R / (T - E)`` (``0.0`` if ``T - E == 0``).
    """

    total_latin: int
    english_protected: int
    pvd_resolved: int
    unresolved: int
    raw_coverage: float
    honest_coverage: float


def compute_coverage(
    sentences: Sequence[str],
    *,
    pvd: VariantDictionary | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
) -> CoverageStats:
    """Compute coverage counts and ratios over ``sentences``.

    Args:
        sentences: Sentences to normalize and count over.
        pvd: Variant dictionary to use; defaults to the shipped seed PVD.
        confidence_threshold: Replacement threshold passed to ``normalize``.

    Returns:
        A :class:`CoverageStats` with counts and derived ratios.
    """
    raise NotImplementedError


def main(argv: list[str] | None = None) -> int:
    """Print coverage metrics for the 50-sentence fixture and return an exit code.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 on success, 1 on error, 2 on usage error.
    """
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
