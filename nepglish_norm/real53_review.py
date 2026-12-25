"""Read/edit helpers for the Real53 draft-label reviewer tab (local UI only).

The reviewer loads the 53 labeled real Latin/mixed rows from
``tests/fixtures/heldout_real_v3.jsonl``, computes the v0.4.0 default output for
side-by-side comparison, and saves one edited ``expected`` label back to JSONL
atomically while preserving every other line verbatim. When a sibling
``*.metadata.json`` file exists, its ``fixture_sha256`` and ``fixture_bytes``
fields are refreshed so metadata stays truthful.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from nepglish_norm.normalize import normalize

REAL_LABELED_CATEGORIES = frozenset({"real_latin", "real_mixed"})
DEFAULT_REAL53_PATH = (
    Path(__file__).resolve().parent.parent
    / "tests"
    / "fixtures"
    / "heldout_real_v3.jsonl"
)


def metadata_path_for(fixture_path: Path) -> Path:
    """Return the sibling metadata path for a ``*.jsonl`` fixture."""
    name = fixture_path.name
    if name.endswith(".jsonl"):
        name = name[: -len(".jsonl")]
    return fixture_path.with_name(f"{name}.metadata.json")


def _atomic_write_text(path: Path, text: str) -> None:
    """Write text atomically via a same-directory temp file and ``os.replace``."""
    fd, temp_name = tempfile.mkstemp(
        prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _read_metadata(fixture_path: Path) -> dict[str, Any] | None:
    """Load sibling metadata JSON if present."""
    meta_path = metadata_path_for(fixture_path)
    if not meta_path.exists():
        return None
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"metadata root must be a JSON object: {meta_path}")
    return payload


def _update_metadata(fixture_path: Path, sha256: str, byte_count: int) -> bool:
    """Refresh hash/size fields in sibling metadata; return whether it existed."""
    metadata = _read_metadata(fixture_path)
    if metadata is None:
        return False
    metadata["fixture_sha256"] = sha256
    metadata["fixture_bytes"] = byte_count
    meta_path = metadata_path_for(fixture_path)
    _atomic_write_text(
        meta_path, json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    )
    return True


def _require_string(row: dict[str, Any], key: str, *, line_number: int) -> str:
    """Return a required string field from a fixture row."""
    value = row.get(key)
    if not isinstance(value, str):
        raise ValueError(f"row on line {line_number} is missing string field {key!r}")
    return value


def _row_payload(
    row: dict[str, Any], *, index: int, global_index: int, line_number: int
) -> dict[str, Any]:
    """Build the JSON payload for one Real53 row."""
    input_text = _require_string(row, "input", line_number=line_number)
    expected = _require_string(row, "expected", line_number=line_number)
    row_id = _require_string(row, "row_id", line_number=line_number)
    category = _require_string(row, "category", line_number=line_number)
    return {
        "index": index,
        "global_index": global_index,
        "row_id": row_id,
        "input": input_text,
        "expected": expected,
        "model_output": normalize(input_text).text,
        "category": category,
        "source": row.get("source") if isinstance(row.get("source"), str) else None,
        "license": row.get("license") if isinstance(row.get("license"), str) else None,
    }


def load_real53_rows(fixture_path: Path) -> dict[str, Any]:
    """Load the labeled real Latin/mixed subset and compute v4 default outputs."""
    if not fixture_path.exists():
        raise FileNotFoundError(f"Real53 fixture not found: {fixture_path}")
    raw_bytes = fixture_path.read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"fixture is not valid UTF-8: {fixture_path}") from exc
    rows: list[dict[str, Any]] = []
    for line_index, line in enumerate(raw_text.splitlines()):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"invalid JSON on line {line_index + 1} of {fixture_path}: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"line {line_index + 1} of {fixture_path} is not a JSON object")
        if parsed.get("category") in REAL_LABELED_CATEGORIES:
            rows.append(
                _row_payload(
                    parsed,
                    index=len(rows),
                    global_index=line_index,
                    line_number=line_index + 1,
                )
            )
    metadata = _read_metadata(fixture_path)
    return {
        "rows": rows,
        "total": len(rows),
        "fixture_path": str(fixture_path),
        "fixture_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "fixture_bytes": len(raw_bytes),
        "label_status": metadata.get("label_status") if metadata else None,
        "label_provenance": metadata.get("label_provenance") if metadata else None,
    }


def save_real53_label(fixture_path: Path, row_id: str, expected: str) -> dict[str, Any]:
    """Save one edited ``expected`` label back to the JSONL fixture atomically."""
    if not isinstance(expected, str) or not expected.strip():
        raise ValueError("expected label must be a non-empty string")
    if not fixture_path.exists():
        raise FileNotFoundError(f"Real53 fixture not found: {fixture_path}")
    raw_bytes = fixture_path.read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"fixture is not valid UTF-8: {fixture_path}") from exc
    lines = raw_text.splitlines(keepends=True)
    target_line_index: int | None = None
    target_row: dict[str, Any] | None = None
    target_line_number = 0
    labeled_seen = 0
    target_labeled_index = -1
    for line_index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"invalid JSON on line {line_index + 1} of {fixture_path}: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"line {line_index + 1} of {fixture_path} is not a JSON object")
        if parsed.get("row_id") == row_id:
            if target_row is not None:
                raise ValueError(f"duplicate row_id in fixture: {row_id}")
            target_row = parsed
            target_line_index = line_index
            target_line_number = line_index + 1
            if parsed.get("category") in REAL_LABELED_CATEGORIES:
                target_labeled_index = labeled_seen
        if parsed.get("category") in REAL_LABELED_CATEGORIES:
            labeled_seen += 1

    if target_row is None or target_line_index is None:
        raise KeyError(row_id)
    category = target_row.get("category")
    if category not in REAL_LABELED_CATEGORIES:
        raise ValueError(f"row {row_id} is not in the Real53 Latin/mixed subset")
    input_text = _require_string(target_row, "input", line_number=target_line_number)
    updated_row = dict(target_row)
    updated_row["expected"] = expected

    original_line = lines[target_line_index]
    if original_line.endswith("\r\n"):
        ending = "\r\n"
    elif original_line.endswith("\n"):
        ending = "\n"
    elif original_line.endswith("\r"):
        ending = "\r"
    else:
        ending = "\n"
    replacement_line = json.dumps(updated_row, ensure_ascii=False) + ending
    new_lines = list(lines)
    new_lines[target_line_index] = replacement_line
    new_text = "".join(new_lines)
    _atomic_write_text(fixture_path, new_text)

    new_bytes = fixture_path.read_bytes()
    sha256 = hashlib.sha256(new_bytes).hexdigest()
    metadata_updated = _update_metadata(fixture_path, sha256, len(new_bytes))
    return {
        "saved": True,
        "row": {
            "index": target_labeled_index,
            "global_index": target_line_index,
            "row_id": row_id,
            "input": input_text,
            "expected": expected,
            "model_output": normalize(input_text).text,
            "category": category,
            "source": target_row.get("source")
            if isinstance(target_row.get("source"), str)
            else None,
            "license": target_row.get("license")
            if isinstance(target_row.get("license"), str)
            else None,
        },
        "fixture_path": str(fixture_path),
        "fixture_sha256": sha256,
        "fixture_bytes": len(new_bytes),
        "metadata_updated": metadata_updated,
    }
