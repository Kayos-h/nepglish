"""Generate the shipped synthetic seed PVD (Phonetic Variant Dictionary).

SYNTHETIC DATA ONLY -- the generated seed is sized for the test suite and must
be replaced with real corpus data (via ``expand_from_corpus``) before
production use. Run from the repository root::

    python scripts/generate_seed_pvd.py

The generated file is ``nepglish_norm/data/seed_pvd.json`` with its ``source``
field explicitly labeled as synthetic.
"""

from __future__ import annotations


def main(argv: list[str] | None = None) -> int:
    """Generate ``nepglish_norm/data/seed_pvd.json`` and return an exit code.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 on success, 1 on error.
    """
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
