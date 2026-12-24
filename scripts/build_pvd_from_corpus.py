"""Build a Phonetic Variant Dictionary (PVD) from local corpus files.

This script is the reproducible real-corpus ingestion path for v2. It reads
one or more local files, computes real ``(phonetic_code, canonical_devanagari)``
frequency counts, normalizes confidence weights per code, and writes a PVD JSON
file compatible with :class:`nepglish_norm.variant_dictionary.VariantDictionary`.

Input formats (all UTF-8):
- ``.jsonl``: one JSON object per line with required string fields
  ``romanized`` and ``devanagari``; optional positive int ``count`` (default 1)
  and optional string ``source`` / ``license`` fields (recorded per input).
- ``.tsv`` / ``.txt``: tab-separated ``romanized<TAB>devanagari[<TAB>count]``
  (count defaults to 1); blank lines and lines starting with ``#`` are skipped.

Provenance is mandatory on the command line (``--source`` and ``--license``)
and is written into the output metadata together with each input file's
SHA-256 digest, format, row count, and observation total. The script is
deterministic: it emits no timestamps and sorts codes/entries. It never marks
input as real when the caller has labeled it synthetic or a fixture.

Usage::

    python scripts/build_pvd_from_corpus.py corpus.jsonl --out real_pvd.json \\
        --source "LipiMix subset (describe exact subset)" \\
        --license "CC-BY-4.0 (confirm from source)"

The output PVD is *not* used automatically by ``nepglish_norm``; compare it
side-by-side with the shipped seed PVD and switch only with provenance review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from nepglish_norm.phonetic_code import phonetic_code

WEIGHT_DECIMALS = 6
SUPPORTED_FORMATS = {".jsonl": "jsonl", ".tsv": "tsv", ".txt": "txt"}


@dataclass
class CorpusRow:
    """Validated corpus observation row."""

    romanized: str
    devanagari: str
    count: int
    source: str | None = None
    license: str | None = None


@dataclass
class InputStats:
    """Audit metadata for one input file."""

    path: str
    format: str
    sha256: str
    rows: int = 0
    observations: int = 0
    observed_sources: list[str] = field(default_factory=list)
    observed_licenses: list[str] = field(default_factory=list)


def _validate_row(
    romanized: object,
    devanagari: object,
    count: object,
    source: object,
    license_text: object,
    location: str,
) -> CorpusRow:
    """Validate one row and return a CorpusRow or raise ValueError."""
    if not isinstance(romanized, str) or not romanized.strip():
        raise ValueError(f"{location}: 'romanized' must be a non-empty string")
    if not isinstance(devanagari, str) or not devanagari.strip():
        raise ValueError(f"{location}: 'devanagari' must be a non-empty string")
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
        raise ValueError(f"{location}: 'count' must be a positive integer")
    if source is not None and not isinstance(source, str):
        raise ValueError(f"{location}: 'source' must be a string when present")
    if license_text is not None and not isinstance(license_text, str):
        raise ValueError(f"{location}: 'license' must be a string when present")
    return CorpusRow(
        romanized=romanized.strip(),
        devanagari=devanagari.strip(),
        count=count,
        source=source.strip() if isinstance(source, str) and source.strip() else None,
        license=license_text.strip()
        if isinstance(license_text, str) and license_text.strip()
        else None,
    )


def _read_jsonl(path: Path, text: str) -> tuple[list[CorpusRow], list[str], list[str]]:
    """Parse a JSONL corpus file into rows and observed provenance sets."""
    rows: list[CorpusRow] = []
    sources: list[str] = []
    licenses: list[str] = []
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        location = f"{path}:{line_number}"
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{location}: invalid JSON ({exc})") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"{location}: JSONL row must be an object")
        row = _validate_row(
            payload.get("romanized"),
            payload.get("devanagari"),
            payload.get("count", 1),
            payload.get("source"),
            payload.get("license"),
            location,
        )
        rows.append(row)
        if row.source is not None and row.source not in sources:
            sources.append(row.source)
        if row.license is not None and row.license not in licenses:
            licenses.append(row.license)
    return rows, sources, licenses


def _read_tsv(path: Path, text: str) -> tuple[list[CorpusRow], list[str], list[str]]:
    """Parse a TSV/TXT corpus file into rows and observed provenance lists."""
    rows: list[CorpusRow] = []
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        location = f"{path}:{line_number}"
        columns = line.split("\t")
        if len(columns) not in {2, 3}:
            raise ValueError(
                f"{location}: expected 2 or 3 tab-separated columns "
                "(romanized, devanagari[, count])"
            )
        count_value: object = 1
        if len(columns) == 3:
            raw_count = columns[2].strip()
            try:
                count_value = int(raw_count)
            except ValueError as exc:
                raise ValueError(f"{location}: invalid count {raw_count!r}") from exc
        rows.append(
            _validate_row(
                columns[0],
                columns[1],
                count_value,
                None,
                None,
                location,
            )
        )
    return rows, [], []


def _read_input(path: Path) -> tuple[list[CorpusRow], InputStats]:
    """Read one input file and return its rows and audit stats."""
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_FORMATS:
        raise ValueError(
            f"{path}: unsupported input format {suffix!r}; "
            f"supported: {sorted(SUPPORTED_FORMATS)}"
        )
    raw_bytes = path.read_bytes()
    stats = InputStats(
        path=path.name,
        format=SUPPORTED_FORMATS[suffix],
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: input is not valid UTF-8 ({exc})") from exc
    if stats.format == "jsonl":
        rows, sources, licenses = _read_jsonl(path, text)
    else:
        rows, sources, licenses = _read_tsv(path, text)
    stats.rows = len(rows)
    stats.observations = sum(row.count for row in rows)
    stats.observed_sources = sources
    stats.observed_licenses = licenses
    return rows, stats


def build_pvd(
    inputs: list[Path],
    *,
    source: str,
    license_text: str,
    min_count: int = 1,
    version: str = "1.0",
) -> dict[str, Any]:
    """Build a PVD payload from corpus files without writing it to disk.

    Args:
        inputs: Local corpus files (``.jsonl``, ``.tsv``, or ``.txt``).
        source: Human-readable provenance description of the corpus.
        license_text: License identifier/description of the corpus.
        min_count: Minimum row count to include (rows below are ignored).
        version: PVD schema version string.

    Returns:
        A JSON-ready dictionary compatible with ``VariantDictionary.load``.

    Raises:
        FileNotFoundError: If an input file does not exist.
        ValueError: If provenance is empty, ``min_count`` < 1, or a row is
            malformed.
    """
    if not inputs:
        raise ValueError("at least one input file is required")
    if not source.strip():
        raise ValueError("--source must be non-empty (record corpus provenance)")
    if not license_text.strip():
        raise ValueError("--license must be non-empty (record corpus license)")
    if min_count < 1:
        raise ValueError("--min-count must be >= 1")

    raw_weights: dict[str, dict[str, float]] = {}
    counts: dict[str, dict[str, int]] = {}
    input_stats: list[InputStats] = []
    rows_read = 0
    rows_used = 0
    observations_read = 0
    observations_used = 0
    for path in inputs:
        rows, stats = _read_input(Path(path))
        input_stats.append(stats)
        rows_read += stats.rows
        observations_read += stats.observations
        for row in rows:
            if row.count < min_count:
                continue
            code = phonetic_code(row.romanized)
            if not code:
                raise ValueError(
                    f"{path}: romanized {row.romanized!r} produced an empty phonetic code"
                )
            bucket = raw_weights.setdefault(code, {})
            bucket[row.devanagari] = bucket.get(row.devanagari, 0.0) + float(row.count)
            count_bucket = counts.setdefault(code, {})
            count_bucket[row.devanagari] = count_bucket.get(row.devanagari, 0) + row.count
            rows_used += 1
            observations_used += row.count

    entries: dict[str, list[list[object]]] = {}
    for code in sorted(raw_weights):
        bucket = raw_weights[code]
        total = sum(bucket.values())
        normalized = {word: weight / total for word, weight in bucket.items()}
        rounded = {word: round(weight, WEIGHT_DECIMALS) for word, weight in normalized.items()}
        residual = 1.0 - sum(rounded.values())
        top_word = max(rounded, key=lambda word: (rounded[word], word))
        rounded[top_word] = round(rounded[top_word] + residual, WEIGHT_DECIMALS)
        ordered = sorted(rounded.items(), key=lambda pair: (-pair[1], pair[0]))
        entries[code] = [
            [word, weight, counts.get(code, {}).get(word, 0)] for word, weight in ordered
        ]

    return {
        "version": version,
        "source": source.strip(),
        "license": license_text.strip(),
        "generated_by": "scripts/build_pvd_from_corpus.py",
        "provenance": {
            "kind": "corpus",
            "inputs": [asdict(stat) for stat in input_stats],
            "min_count": min_count,
            "rows_read": rows_read,
            "rows_used": rows_used,
            "observations_read": observations_read,
            "observations_used": observations_used,
            "total_entries": sum(len(bucket) for bucket in entries.values()),
            "total_codes": len(entries),
            "method": (
                "phonetic_code(romanized) per row; counts summed per "
                "(code, devanagari); weights normalized per code to sum 1.0; "
                "entry provenance count is the summed corpus count; deterministic "
                "output without timestamps."
            ),
        },
        "entries": entries,
    }


def main(argv: list[str] | None = None) -> int:
    """Run the corpus-to-PVD CLI and return a process exit code.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: 0 on success, 1 on runtime error, 2 on usage error.
    """
    parser = argparse.ArgumentParser(
        prog="build_pvd_from_corpus.py",
        description="Build a provenance-logged PVD JSON file from local corpus files.",
    )
    parser.add_argument("inputs", nargs="+", type=Path, help="corpus files (.jsonl, .tsv, .txt)")
    parser.add_argument("--out", type=Path, required=True, help="output PVD JSON path")
    parser.add_argument("--source", required=True, help="corpus provenance description")
    parser.add_argument("--license", required=True, help="corpus license description")
    parser.add_argument("--min-count", type=int, default=1, help="minimum row count (default: 1)")
    parser.add_argument("--version", default="1.0", help="PVD schema version (default: 1.0)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    try:
        payload = build_pvd(
            [Path(item) for item in args.inputs],
            source=str(args.source),
            license_text=str(args.license),
            min_count=int(args.min_count),
            version=str(args.version),
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    entries = payload["entries"]
    code_count = len(entries) if isinstance(entries, dict) else 0
    provenance = payload["provenance"]
    rows_used = provenance["rows_used"] if isinstance(provenance, dict) else 0
    observations_used = provenance["observations_used"] if isinstance(provenance, dict) else 0
    sys.stdout.write(
        f"Wrote {provenance['total_entries'] if isinstance(provenance, dict) else 0} "
        f"entries across {code_count} codes from {len(args.inputs)} input file(s) "
        f"({rows_used} rows, {observations_used} observations) to {args.out}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
