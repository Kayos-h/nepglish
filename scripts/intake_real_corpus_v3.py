"""Bounded real-corpus intake for nepglish_norm v0.3.0.

Downloads only small, license-tagged real data into ``data/raw/corpus/``:

1. ``slr54_utt_spk_text.tsv`` (OpenSLR SLR54, CC BY-SA 4.0, Google) — clean
   spoken-register Devanagari transcripts.
2. ``brihat_sabdakosh.json.gz`` (bikashpadhikari/nepali-brihat-sabdakosh-json,
   MIT) — canonical Devanagari spelling verification (123,371 headwords).
3. ``nepali_corpus_sample.jsonl`` — selected row groups of
   ``Boredoom17/Nepali-Corpus`` (parquet, 5.3 GB) read via bounded HTTP range
   requests instead of downloading the whole file:
   - RG 50: IRIISNEPAL formal Devanagari (MIT)
   - RG 53: Nepali Wikipedia Devanagari (CC BY-SA 4.0)
   - RG 55-58: YouTube comments colloquial, including latin/mixed rows
     (CC BY 4.0)
   Other row groups (formal bulk, news) are intentionally skipped to keep the
   intake bounded; the selection is documented in data/raw/PROVENANCE.md.

Raw files stay gitignored. The script writes an intake manifest with URLs,
licenses, SHA-256 digests, row counts and sampling notes. It never executes or
imports downloaded content.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "data" / "raw" / "corpus"

HF_DATASET = "Boredoom17/Nepali-Corpus"
HF_API_URL = f"https://huggingface.co/api/datasets/{HF_DATASET}"
HF_PARQUET_URL = (
    "https://huggingface.co/datasets/Boredoom17/Nepali-Corpus/resolve/main/"
    "nepali_corpus_full.parquet"
)
HF_ROW_GROUPS = (50, 53, 55, 56, 57, 58)
SLR54_URL = "https://www.openslr.org/resources/54/utt_spk_text.tsv"
SLR54_SHA256 = "2e4379f4799a280ef71150bce91dc629cc87e89ae344db1ec1575b00c76740fa"
BRIHAT_URL = (
    "https://raw.githubusercontent.com/bikashpadhikari/"
    "nepali-brihat-sabdakosh-json/main/sabdakosh.json.gz"
)
BRIHAT_SHA256 = "069e545570039de3260bee73a2610992feb154261361c6940f78e2e64eba03fb"
USER_AGENT = "nepglish-v3-intake/0.3"


class HttpRangeFile(io.RawIOBase):
    """Minimal seekable HTTP range-request file for remote parquet metadata and row groups."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.pos = 0
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=90) as response:
            self.size = int(response.headers["Content-Length"])

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self.pos = offset
        elif whence == 1:
            self.pos += offset
        else:
            self.pos = self.size + offset
        return self.pos

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = self.size - self.pos
        if size == 0 or self.pos >= self.size:
            return b""
        end = min(self.pos + size - 1, self.size - 1)
        request = urllib.request.Request(
            self.url,
            headers={"User-Agent": USER_AGENT, "Range": f"bytes={self.pos}-{end}"},
        )
        with urllib.request.urlopen(request, timeout=240) as response:
            data = bytes(response.read())
        self.pos += len(data)
        return data

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)


def _download(url: str, dest: Path) -> None:
    """Download URL to dest if absent."""
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=300) as response:
        payload = response.read()
    dest.write_bytes(payload)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fetch_hf_revision() -> str:
    """Return the current Hugging Face dataset commit SHA."""
    request = urllib.request.Request(HF_API_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=90) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return str(payload.get("sha", "unknown"))


def _extract_hf_row_groups(dest: Path) -> dict[str, Any]:
    """Read selected Boredoom17 row groups via HTTP range requests and write JSONL."""
    remote = HttpRangeFile(HF_PARQUET_URL)
    parquet = pq.ParquetFile(remote)
    columns = ["text", "source", "domain", "script", "lang", "date_collected", "license"]
    rows_written = 0
    script_counts: dict[str, int] = {}
    license_counts: dict[str, int] = {}
    group_stats: list[dict[str, Any]] = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8", newline="\n") as out:
        for row_group in HF_ROW_GROUPS:
            table = parquet.read_row_group(row_group, columns=columns)
            columns_data = {name: table.column(name).to_pylist() for name in table.column_names}
            group_rows = table.num_rows
            group_stats.append({"row_group": row_group, "rows": group_rows})
            for index in range(group_rows):
                row: dict[str, Any] = {name: columns_data[name][index] for name in columns}
                row["row_group"] = row_group
                row["row_index"] = index
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                rows_written += 1
                script = str(row["script"])
                script_counts[script] = script_counts.get(script, 0) + 1
                lic = str(row["license"])
                license_counts[lic] = license_counts.get(lic, 0) + 1
    return {
        "rows": rows_written,
        "script_counts": script_counts,
        "license_counts": license_counts,
        "row_groups": group_stats,
    }


def main(argv: list[str] | None = None) -> int:
    """Run the bounded intake and write data/raw/corpus/intake_manifest.json."""
    parser = argparse.ArgumentParser(
        prog="intake_real_corpus_v3.py",
        description="Bounded download/extract of real text corpora for v0.3.0.",
    )
    parser.add_argument("--out-dir", type=Path, default=CORPUS_DIR)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    out_dir = Path(args.out_dir)
    try:
        slr54_path = out_dir / "slr54_utt_spk_text.tsv"
        brihat_path = out_dir / "brihat_sabdakosh.json.gz"
        sample_path = out_dir / "nepali_corpus_sample.jsonl"
        _download(SLR54_URL, slr54_path)
        _download(BRIHAT_URL, brihat_path)
        slr54_hash = _sha256(slr54_path)
        brihat_hash = _sha256(brihat_path)
        if slr54_hash != SLR54_SHA256:
            raise ValueError(f"SLR54 SHA-256 mismatch: {slr54_hash}")
        if brihat_hash != BRIHAT_SHA256:
            raise ValueError(f"Brihat SHA-256 mismatch: {brihat_hash}")
        hf_revision = _fetch_hf_revision()
        hf_stats = _extract_hf_row_groups(sample_path)
        manifest: dict[str, Any] = {
            "generated_by": "scripts/intake_real_corpus_v3.py",
            "files": [
                {
                    "path": str(slr54_path.relative_to(ROOT))
                    if slr54_path.is_relative_to(ROOT)
                    else str(slr54_path),
                    "url": SLR54_URL,
                    "license": "CC BY-SA 4.0 (Google, OpenSLR SLR54)",
                    "sha256": slr54_hash,
                    "bytes": slr54_path.stat().st_size,
                    "rows": sum(
                        1
                        for line in slr54_path.read_text(encoding="utf-8").splitlines()
                        if line.strip()
                    ),
                    "notes": (
                        "utt_spk_text.tsv spoken Nepali transcripts "
                        "(utterance<TAB>speaker<TAB>text)"
                    ),
                },
                {
                    "path": str(brihat_path.relative_to(ROOT))
                    if brihat_path.is_relative_to(ROOT)
                    else str(brihat_path),
                    "url": BRIHAT_URL,
                    "license": (
                        "MIT (bikashpadhikari/nepali-brihat-sabdakosh-json; "
                        "dictionary of Nepal Academy)"
                    ),
                    "sha256": brihat_hash,
                    "bytes": brihat_path.stat().st_size,
                    "rows": 123371,
                    "notes": "canonical Devanagari headwords with definitions",
                },
                {
                    "path": str(sample_path.relative_to(ROOT))
                    if sample_path.is_relative_to(ROOT)
                    else str(sample_path),
                    "url": HF_PARQUET_URL,
                    "license": (
                        "mixed per-row: MIT (IRIISNEPAL formal), CC BY-SA 4.0 "
                        "(Wikipedia), CC BY 4.0 (YouTube comments)"
                    ),
                    "sha256": _sha256(sample_path),
                    "bytes": sample_path.stat().st_size,
                    "rows": hf_stats["rows"],
                    "hf_dataset": HF_DATASET,
                    "hf_revision": hf_revision,
                    "row_groups": hf_stats["row_groups"],
                    "script_counts": hf_stats["script_counts"],
                    "license_counts": hf_stats["license_counts"],
                    "notes": (
                        "Bounded slice: selected row groups only (RG50 formal IRIIS, "
                        "RG53 Wikipedia, RG55-58 YouTube comments colloquial/latin/mixed); "
                        "remaining row groups skipped."
                    ),
                },
            ],
        }
        manifest_path = out_dir / "intake_manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(
        f"Intake complete: {hf_stats['rows']} Boredoom rows, SLR54 rows, "
        f"Brihat words -> {out_dir}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
