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

import argparse
import json
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from nepglish_norm.normalize import (
    CONFIDENCE_THRESHOLD,
    NormalizationResult,
    normalize,
)
from nepglish_norm.speech_norm import SpeechMode, normalize_for_speech
from nepglish_norm.variant_dictionary import (
    DEFAULT_SEED_PATH,
    VariantDictionary,
    expand_from_corpus,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


class _UsageError(Exception):
    """Internal signal for usage errors discovered after argparse parsing."""


def _add_verbose_flag(parser: argparse.ArgumentParser) -> None:
    """Attach ``--verbose`` without clobbering a value set on the parent parser."""
    parser.add_argument(
        "--verbose",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print stack traces to stderr when an error occurs",
    )


def _build_parser() -> argparse.ArgumentParser:
    """Build the argparse command tree."""
    parser = argparse.ArgumentParser(
        prog="nepglish_norm",
        description="Offline normalization for Nepali-English code-switched text.",
    )
    _add_verbose_flag(parser)
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    normalize_parser = subparsers.add_parser(
        "normalize",
        help="normalize mixed NepGlish text to Devanagari + preserved English",
        description="Normalize TEXT, or the contents of --file, and print to stdout or --out.",
    )
    _add_verbose_flag(normalize_parser)
    normalize_parser.add_argument("text", nargs="?", help="text to normalize")
    normalize_parser.add_argument("--file", type=Path, help="read input text from FILE (UTF-8)")
    normalize_parser.add_argument("--out", type=Path, help="write output to OUT instead of stdout")
    normalize_parser.add_argument(
        "--json",
        action="store_true",
        help="emit the NormalizationResult as JSON",
    )
    normalize_parser.add_argument(
        "--context",
        action="store_true",
        help="enable the opt-in curated context tie-breaker (default: off)",
    )
    normalize_parser.add_argument(
        "--corpus-context",
        action="store_true",
        help="enable the opt-in real-corpus bigram/surface context scorer (default: off)",
    )
    normalize_parser.add_argument(
        "--speech-mode",
        choices=["pre_tts", "post_asr"],
        default=None,
        help="route through the speech/voice normalization bridge (pre_tts or post_asr)",
    )

    pvd_parser = subparsers.add_parser(
        "pvd",
        help="inspect or expand the Phonetic Variant Dictionary",
        description="Inspect or expand the Phonetic Variant Dictionary (PVD).",
    )
    _add_verbose_flag(pvd_parser)
    pvd_sub = pvd_parser.add_subparsers(dest="pvd_command", required=True, metavar="PVD_COMMAND")

    stats_parser = pvd_sub.add_parser("stats", help="print PVD size and confident-code coverage")
    _add_verbose_flag(stats_parser)
    stats_parser.add_argument(
        "--pvd",
        type=Path,
        default=DEFAULT_SEED_PATH,
        help="path to the PVD JSON file (default: shipped seed PVD)",
    )

    expand_parser = pvd_sub.add_parser(
        "expand", help="update the PVD from a (romanized, devanagari, count) TSV"
    )
    _add_verbose_flag(expand_parser)
    expand_parser.add_argument("corpus", type=Path, help="TSV file to read")
    expand_parser.add_argument(
        "--min-count",
        type=int,
        default=1,
        help="minimum count for a TSV row to be applied (default: 1)",
    )
    expand_parser.add_argument(
        "--pvd",
        type=Path,
        default=DEFAULT_SEED_PATH,
        help="PVD JSON file to load (default: shipped seed PVD)",
    )
    expand_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="where to save the expanded PVD (default: same as --pvd, in place)",
    )
    return parser


def _result_to_dict(result: NormalizationResult) -> dict[str, Any]:
    """Serialize a NormalizationResult to a JSON-ready dictionary."""
    return {
        "text": result.text,
        "replacements": [
            {
                "original": replacement.original,
                "chosen": replacement.chosen,
                "candidates": [[word, weight] for word, weight in replacement.candidates],
                "confidence": replacement.confidence,
                "rule": replacement.rule,
            }
            for replacement in result.replacements
        ],
        "unresolved": list(result.unresolved),
        "stats": dict(result.stats),
    }


def _cmd_normalize(args: argparse.Namespace) -> int:
    """Handle the ``normalize`` command."""
    if args.text is not None and args.file is not None:
        raise _UsageError("provide either TEXT or --file, not both")
    if args.text is None and args.file is None:
        raise _UsageError("provide TEXT or --file")
    if args.file is not None:
        source = args.file.read_bytes().decode("utf-8")
    else:
        source = str(args.text)
    if args.speech_mode is not None:
        speech_mode: SpeechMode = args.speech_mode
        result = normalize_for_speech(
            source,
            mode=speech_mode,
            context_disambiguate=bool(args.context),
            corpus_context=bool(args.corpus_context),
        )
    else:
        result = normalize(
            source,
            context_disambiguate=bool(args.context),
            corpus_context=bool(args.corpus_context),
        )
    if args.json:
        output_text = json.dumps(_result_to_dict(result), ensure_ascii=False, indent=2) + "\n"
        if args.out is not None:
            args.out.write_text(output_text, encoding="utf-8")
        else:
            sys.stdout.write(output_text)
    elif args.out is not None:
        args.out.write_text(result.text, encoding="utf-8")
    else:
        sys.stdout.write(result.text + "\n")
    return EXIT_OK


def _cmd_pvd_stats(args: argparse.Namespace) -> int:
    """Handle the ``pvd stats`` command."""
    pvd = VariantDictionary.load(args.pvd)
    raw = json.loads(args.pvd.read_text(encoding="utf-8"))
    entries = raw.get("entries", {})
    codes = list(entries.keys()) if isinstance(entries, dict) else []
    confident = 0
    for code in codes:
        candidates = pvd.lookup(code)
        if candidates and candidates[0][1] >= CONFIDENCE_THRESHOLD:
            confident += 1
    total_codes = len(codes)
    coverage = confident / total_codes if total_codes else 0.0
    sys.stdout.write(f"PVD size: {pvd.size()} entries across {total_codes} codes\n")
    sys.stdout.write(
        f"Confident-code coverage: {coverage * 100.0:.2f}% "
        f"({confident}/{total_codes} codes with top weight >= {CONFIDENCE_THRESHOLD:.2f})\n"
    )
    return EXIT_OK


def _cmd_pvd_expand(args: argparse.Namespace) -> int:
    """Handle the ``pvd expand`` command."""
    out_path = args.out if args.out is not None else args.pvd
    pvd = VariantDictionary.load(args.pvd)
    before = pvd.size()
    updated = expand_from_corpus(args.corpus, args.min_count, pvd=pvd)
    updated.save(out_path)
    added = updated.size() - before
    sys.stdout.write(
        f"Expanded PVD: {updated.size()} entries ({added:+d} new candidates); "
        f"saved to {out_path}\n"
    )
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Argument list to parse, excluding the program name. Defaults to
            ``sys.argv[1:]`` when ``None``.

    Returns:
        Process exit code: 0 on success, 1 on runtime error, 2 on usage error.
    """
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return EXIT_OK
        return code if isinstance(code, int) else EXIT_USAGE
    verbose = bool(getattr(args, "verbose", False))
    try:
        if args.command == "normalize":
            return _cmd_normalize(args)
        if args.command == "pvd":
            if args.pvd_command == "stats":
                return _cmd_pvd_stats(args)
            if args.pvd_command == "expand":
                return _cmd_pvd_expand(args)
        raise _UsageError(f"unknown command: {args.command!r}")
    except _UsageError as exc:
        sys.stderr.write(f"usage error: {exc}\n")
        return EXIT_USAGE
    except Exception as exc:
        if verbose:
            sys.stderr.write(traceback.format_exc())
        else:
            sys.stderr.write(f"error: {exc}\n")
        return EXIT_ERROR
