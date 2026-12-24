"""Bounded speech-intake for v0.3.0 (OpenSLR SLR143, CC BY-NC-SA 4.0).

Downloads the 173 MB ``male-female-data.tgz`` archive to
``data/raw/speech/`` if absent (streamed to disk, verified against the
expected SHA-256/byte count), extracts only the transcript TSVs
(``MaleVoice.tsv``, ``FemaleVoice.tsv``) to ``data/raw/speech/slr143/``,
and writes ``data/raw/speech/speech_manifest.json`` with URL, license,
SHA-256 digests, row counts, and archive/audio inventory. Raw archives and
WAVs stay gitignored; nothing is executed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "data" / "raw" / "speech"
SLR143_URL = "https://www.openslr.org/resources/143/male-female-data.tgz"
SLR143_LICENSE = (
    "CC BY-NC-SA 4.0 (OpenSLR SLR143; evaluation-only, not for commercial redistribution)"
)
ARCHIVE_NAME = "male-female-data.tgz"
EXPECTED_ARCHIVE_SHA256 = "c915cf2ba7af8b289322d02c87294b6e60bf16ecd5eae1c3c48427b2215069b1"
EXPECTED_ARCHIVE_BYTES = 173442380
TRANSCRIPT_NAMES = ("MaleVoice.tsv", "FemaleVoice.tsv")
USER_AGENT = "nepglish-v3-speech-intake/0.3"
CHUNK_SIZE = 1 << 20


def _sha256(path: Path) -> str:
    """Return the hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display(path: Path) -> str:
    """Return a repo-relative POSIX path string when possible."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _download(url: str, dest: Path) -> None:
    """Stream ``url`` to ``dest`` via a temporary .part file."""
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=600) as response, part.open("wb") as out:
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                out.write(chunk)
        part.replace(dest)
    finally:
        if part.exists():
            part.unlink()


def _verify_archive(path: Path) -> None:
    """Validate the SLR143 archive size and SHA-256 against expected values."""
    if not path.exists():
        raise ValueError(f"archive not found: {path}")
    size = path.stat().st_size
    if size != EXPECTED_ARCHIVE_BYTES:
        raise ValueError(
            f"unexpected archive size for {path}: got {size}, expected {EXPECTED_ARCHIVE_BYTES}"
        )
    digest = _sha256(path)
    if digest != EXPECTED_ARCHIVE_SHA256:
        raise ValueError(
            f"unexpected archive SHA-256 for {path}: got {digest}, "
            f"expected {EXPECTED_ARCHIVE_SHA256}"
        )


def _load_tsv_rows(path: Path) -> list[tuple[str, str]]:
    """Read ``audio_id<TAB>sentence`` rows, skipping the header and blanks."""
    rows: list[tuple[str, str]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split("\t", 1)
        if len(parts) != 2:
            continue
        audio_id, sentence = parts[0].strip(), parts[1].strip()
        if audio_id == "audio_id" and sentence == "sentence":
            continue
        if audio_id and sentence:
            rows.append((audio_id, sentence))
    return rows


def _extract_transcripts(archive: Path, extracted_dir: Path) -> tuple[int, int]:
    """Extract transcript TSVs only and return (wav_count, wav_bytes)."""
    extracted_dir.mkdir(parents=True, exist_ok=True)
    wav_count = 0
    wav_bytes = 0
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf.getmembers():
            base = Path(member.name).name
            if (
                member.isfile()
                and member.name.endswith(".wav")
                and not base.startswith("._")
            ):
                wav_count += 1
                wav_bytes += member.size
                continue
            if base in TRANSCRIPT_NAMES and member.isfile():
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise ValueError(f"could not extract {member.name}")
                (extracted_dir / base).write_bytes(extracted.read())
    for name in TRANSCRIPT_NAMES:
        if not (extracted_dir / name).exists():
            raise ValueError(f"archive {archive} is missing {name}")
    return wav_count, wav_bytes


def main(argv: list[str] | None = None) -> int:
    """Download/extract bounded SLR143 transcripts and write the manifest."""
    parser = argparse.ArgumentParser(
        prog="intake_speech_v3.py",
        description="Bounded SLR143 speech intake (transcripts + manifest).",
    )
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_DIR)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2
    out_dir = Path(args.out_dir)
    archive = out_dir / ARCHIVE_NAME
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            _download(SLR143_URL, archive)
        _verify_archive(archive)
        wav_count, wav_bytes = _extract_transcripts(archive, out_dir / "slr143")
        files: list[dict[str, Any]] = []
        total_rows = 0
        for name in TRANSCRIPT_NAMES:
            path = out_dir / "slr143" / name
            rows = _load_tsv_rows(path)
            total_rows += len(rows)
            files.append(
                {
                    "path": _display(path),
                    "sha256": _sha256(path),
                    "rows": len(rows),
                    "bytes": path.stat().st_size,
                }
            )
        manifest: dict[str, Any] = {
            "generated_by": "scripts/intake_speech_v3.py",
            "dataset": "OpenSLR SLR143 (Nepali TTS Data, male & female)",
            "archive": {
                "path": _display(archive),
                "url": SLR143_URL,
                "license": SLR143_LICENSE,
                "sha256": _sha256(archive),
                "bytes": archive.stat().st_size,
                "wav_count": wav_count,
                "wav_bytes": wav_bytes,
            },
            "transcripts": files,
            "total_transcript_rows": total_rows,
            "notes": (
                "Archive + WAVs remain gitignored under data/raw/speech/. "
                "Only transcript TSVs are extracted for evaluation. "
                "Audio checks depend on locally installed ASR/TTS tools and are "
                "reported as skipped when unavailable."
            ),
        }
        (out_dir / "speech_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, tarfile.TarError, KeyError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(
        f"SLR143 intake complete: {total_rows} transcripts, {wav_count} WAVs -> {out_dir}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
