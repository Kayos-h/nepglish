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

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from nepglish_norm.normalize import (
    CONFIDENCE_THRESHOLD,
    RULE_ENGLISH,
    RULE_PVD,
    normalize,
)
from nepglish_norm.variant_dictionary import VariantDictionary

DEFAULT_SENTENCES_PATH = (
    Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "mixed_sentences_50.txt"
)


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
    total_latin = 0
    english_protected = 0
    pvd_resolved = 0
    unresolved = 0
    for sentence in sentences:
        result = normalize(sentence, pvd=pvd, confidence_threshold=confidence_threshold)
        for replacement in result.replacements:
            total_latin += 1
            if replacement.rule == RULE_ENGLISH:
                english_protected += 1
            elif replacement.rule == RULE_PVD:
                pvd_resolved += 1
            else:
                unresolved += 1
    raw_coverage = pvd_resolved / total_latin if total_latin else 0.0
    non_english = total_latin - english_protected
    honest_coverage = pvd_resolved / non_english if non_english else 0.0
    return CoverageStats(
        total_latin=total_latin,
        english_protected=english_protected,
        pvd_resolved=pvd_resolved,
        unresolved=unresolved,
        raw_coverage=round(raw_coverage, 4),
        honest_coverage=round(honest_coverage, 4),
    )


def main(argv: list[str] | None = None) -> int:
    """Print coverage metrics for the 50-sentence fixture and return an exit code.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 on success, 1 on error, 2 on usage error.
    """
    parser = argparse.ArgumentParser(
        prog="compute_coverage.py",
        description="Compute PVD coverage over a sentence file (one sentence per line).",
    )
    parser.add_argument("--sentences", type=Path, default=DEFAULT_SENTENCES_PATH)
    parser.add_argument("--pvd", type=Path, default=None)
    parser.add_argument("--threshold", type=float, default=CONFIDENCE_THRESHOLD)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        lines = [
            line.strip()
            for line in args.sentences.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        pvd = VariantDictionary.load(args.pvd) if args.pvd is not None else None
        stats = compute_coverage(lines, pvd=pvd, confidence_threshold=args.threshold)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(asdict(stats), indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
