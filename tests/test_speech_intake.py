"""Tests for scripts/intake_speech_v3.py helpers and manifest reproducibility."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "intake_speech_v3.py"
MANIFEST = ROOT / "data" / "raw" / "speech" / "speech_manifest.json"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("intake_speech_v3", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_load_tsv_rows_skips_header_and_blanks(tmp_path: Path) -> None:
    module = load_script()
    tsv = tmp_path / "sample.tsv"
    tsv.write_text(
        "audio_id\tsentence\nVoice1\tनमस्ते ।\n\nbadline\nVoice2\t  दुई  \tभाग  \nVoice3\t\n",
        encoding="utf-8",
    )
    rows = module._load_tsv_rows(tsv)
    assert rows == [("Voice1", "नमस्ते ।"), ("Voice2", "दुई  \tभाग")]


def test_verify_archive_rejects_missing_wrong_size_and_hash(tmp_path: Path) -> None:
    module = load_script()
    missing = tmp_path / "missing.tgz"
    try:
        module._verify_archive(missing)
    except ValueError as exc:
        assert "not found" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected ValueError")

    wrong_size = tmp_path / "small.tgz"
    wrong_size.write_bytes(b"not the archive")
    try:
        module._verify_archive(wrong_size)
    except ValueError as exc:
        assert "size" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected ValueError")

    # Same size as expected, wrong bytes -> hash mismatch.
    same_size = tmp_path / "same-size.tgz"
    with same_size.open("wb") as handle:
        handle.truncate(module.EXPECTED_ARCHIVE_BYTES)
    try:
        module._verify_archive(same_size)
    except ValueError as exc:
        assert "SHA-256" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected ValueError")


def test_display_path_and_constants() -> None:
    module = load_script()
    assert module._display(ROOT / "data" / "raw" / "speech") == "data/raw/speech"
    assert module._display(Path("relative/file")) == "relative/file"
    assert module.EXPECTED_ARCHIVE_SHA256 == (
        "c915cf2ba7af8b289322d02c87294b6e60bf16ecd5eae1c3c48427b2215069b1"
    )
    assert module.TRANSCRIPT_NAMES == ("MaleVoice.tsv", "FemaleVoice.tsv")
    assert "BY-NC-SA 4.0" in module.SLR143_LICENSE


def test_extract_transcripts_rejects_missing_transcript(tmp_path: Path) -> None:
    import tarfile

    module = load_script()
    archive = tmp_path / "empty.tgz"
    with tarfile.open(archive, "w:gz") as tf:
        data = tmp_path / "readme.txt"
        data.write_text("hello", encoding="utf-8")
        tf.add(data, arcname="folder/readme.txt")
    try:
        module._extract_transcripts(archive, tmp_path / "out")
    except ValueError as exc:
        assert "missing" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("expected ValueError")


def test_main_returns_error_without_network_when_archive_unexpected(tmp_path: Path) -> None:
    module = load_script()
    out_dir = tmp_path / "speech"
    out_dir.mkdir()
    bad_archive = out_dir / module.ARCHIVE_NAME
    bad_archive.write_bytes(b"bad")
    rc = module.main(["--out-dir", str(out_dir)])
    assert rc == 1


def test_main_builds_manifest_offline_with_patched_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    import shutil
    import tarfile

    module = load_script()
    source = tmp_path / "source"
    source.mkdir()
    (source / "MaleVoice.tsv").write_text(
        "\n".join(["audio_id\tsentence", "Voice1\tनमस्ते ।", "Voice2\tदुई"]) + "\n",
        encoding="utf-8",
    )
    (source / "FemaleVoice.tsv").write_text(
        "\n".join(["audio_id\tsentence", "Voice9\tतीन"]) + "\n", encoding="utf-8"
    )
    (source / "Voice1.wav").write_bytes(b"RIFFfake")
    generated = tmp_path / "generated.tgz"
    with tarfile.open(generated, "w:gz") as tf:
        for name in ("MaleVoice.tsv", "FemaleVoice.tsv", "Voice1.wav"):
            tf.add(source / name, arcname=f"nested/{name}")
        (source / "._Voice1.wav").write_bytes(b"appledouble")
        tf.add(source / "._Voice1.wav", arcname="nested/._Voice1.wav")
    digest = hashlib.sha256(generated.read_bytes()).hexdigest()
    monkeypatch.setattr(module, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(module, "EXPECTED_ARCHIVE_BYTES", generated.stat().st_size)
    monkeypatch.setattr(module, "_download", lambda url, dest: shutil.copyfile(generated, dest))
    out_dir = tmp_path / "speech"
    rc = module.main(["--out-dir", str(out_dir)])
    assert rc == 0
    manifest = json.loads((out_dir / "speech_manifest.json").read_text(encoding="utf-8"))
    assert manifest["dataset"].startswith("OpenSLR SLR143")
    assert manifest["archive"]["sha256"] == digest
    assert manifest["archive"]["wav_count"] == 1
    assert manifest["archive"]["wav_bytes"] == len(b"RIFFfake")
    assert manifest["total_transcript_rows"] == 3
    assert [item["rows"] for item in manifest["transcripts"]] == [2, 1]
    assert all(item["path"].endswith(".tsv") for item in manifest["transcripts"])
    assert all("\\" not in item["path"] for item in manifest["transcripts"])
    assert manifest["archive"]["path"].endswith("male-female-data.tgz")
