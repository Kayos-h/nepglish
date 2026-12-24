"""Command-line interface for nepglish_norm.

Commands::

    python -m nepglish_norm normalize "mero account ko balance kati cha"
    python -m nepglish_norm normalize --file input.txt --out output.txt
    python -m nepglish_norm normalize --json "..."
    python -m nepglish_norm pvd stats
    python -m nepglish_norm pvd expand corpus.tsv

Exit codes: 0 success, 1 runtime error, 2 usage error. Errors go to stderr;
stack traces are printed only when ``--verbose`` is given.
"""

from __future__ import annotations

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Argument list to parse, excluding the program name. Defaults to
            ``sys.argv[1:]`` when ``None``.

    Returns:
        Process exit code: 0 on success, 1 on runtime error, 2 on usage error.
    """
    raise NotImplementedError
