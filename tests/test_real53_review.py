"""Tests for nepglish_norm.real53_review (UI reviewer persistence helpers)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from nepglish_norm import normalize, real53_review
from nepglish_norm.real53_review import (
    DEFAULT_REAL53_PATH,
    load_real53_rows,
    metadata_path_for,
    save_real53_label,
)

ROOT = Path(__file__).resolve().parent.parent
REAL_FIXTURE = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"


def _row(
    row_id: str,
    category: str,
    input_text: str,
    expected: str,
    **extra: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "input": input_text,
        "expected": expected,
        "category": category,
        "source": "test_source",
        "license": "CC BY 4.0",
        "origin": "test_origin",
        "row_id": row_id,
    }
    payload.update(extra)
    return payload


def _write_jsonl(path: Path, rows: list[dict[str, object]], *, newline: str = "\n") -> None:
    text = newline.join(json.dumps(row, ensure_ascii=False) for row in rows) + newline
    path.write_bytes(text.encode("utf-8"))


def _write_metadata(path: Path, fixture_path: Path, **extra: object) -> dict[str, object]:
    raw = fixture_path.read_bytes()
    payload: dict[str, object] = {
        "fixture": fixture_path.name,
        "label_status": "assistant_drafted_pending_human_verification",
        "label_provenance": "draft labels for testing",
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "fixture_bytes": len(raw),
    }
    payload.update(extra)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def _tiny_rows() -> list[dict[str, object]]:
    return [
        _row("dev1", "real_devanagari", "मेरो नाम हो", "मेरो नाम हो"),
        _row("lat1", "real_latin", "mero naam", "मेरो नाम"),
        _row("eng1", "real_english_heavy", "hello there", "hello there"),
        _row("mix1", "real_mixed", "mero account", "मेरो account"),
    ]


def test_load_real_fixture() -> None:
    result = load_real53_rows(REAL_FIXTURE)
    assert result["total"] == 53
    assert len(result["rows"]) == 53
    assert result["label_status"] == "assistant_drafted_pending_human_verification"
    assert "assistant" in result["label_provenance"].lower()
    raw = REAL_FIXTURE.read_bytes()
    assert result["fixture_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["fixture_bytes"] == len(raw)
    assert result["fixture_path"] == str(REAL_FIXTURE)
    assert [row["index"] for row in result["rows"]] == list(range(53))
    assert all(
        row["global_index"] < 104 for row in result["rows"]
    )
    first = result["rows"][0]
    assert first["row_id"] == "00a377d9534b31ca"
    assert first["category"] == "real_mixed"
    assert first["model_output"] == normalize(first["input"]).text
    assert first["source"] == "youtube_comments"
    assert first["license"] == "CC BY 4.0"
    assert all(
        row["category"] in {"real_latin", "real_mixed"} for row in result["rows"]
    )


def test_load_filters_labeled_rows_and_handles_optional_fields(tmp_path: Path) -> None:
    fixture = tmp_path / "tiny.jsonl"
    rows = _tiny_rows()
    rows[1]["source"] = 123  # non-string -> None
    del rows[1]["license"]
    rows[3]["license"] = 456  # non-string -> None
    _write_jsonl(fixture, rows)
    result = load_real53_rows(fixture)
    assert result["total"] == 2
    assert [row["row_id"] for row in result["rows"]] == ["lat1", "mix1"]
    assert [row["index"] for row in result["rows"]] == [0, 1]
    assert [row["global_index"] for row in result["rows"]] == [1, 3]
    assert result["rows"][0]["source"] is None
    assert result["rows"][0]["license"] is None
    assert result["rows"][1]["source"] == "test_source"
    assert result["rows"][1]["license"] is None
    assert result["label_status"] is None
    assert result["label_provenance"] is None
    assert result["rows"][0]["model_output"] == normalize("mero naam").text


def test_metadata_path_for_non_jsonl_name() -> None:
    path = Path("some/dir/rows.txt")
    assert metadata_path_for(path) == Path("some/dir/rows.txt.metadata.json")
    assert metadata_path_for(Path("a/b/heldout_real_v3.jsonl")) == Path(
        "a/b/heldout_real_v3.metadata.json"
    )


def test_load_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(FileNotFoundError, match="Real53 fixture not found"):
        load_real53_rows(tmp_path / "missing.jsonl")

    bad_utf8 = tmp_path / "bad_utf8.jsonl"
    bad_utf8.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match="not valid UTF-8"):
        load_real53_rows(bad_utf8)

    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON on line 1"):
        load_real53_rows(malformed)

    non_object = tmp_path / "non_object.jsonl"
    non_object.write_text("[1, 2, 3]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        load_real53_rows(non_object)

    missing_input = tmp_path / "missing_input.jsonl"
    row = _row("lat1", "real_latin", "mero", "मेरो")
    del row["input"]
    _write_jsonl(missing_input, [row])
    with pytest.raises(ValueError, match="missing string field 'input'"):
        load_real53_rows(missing_input)

    missing_expected = tmp_path / "missing_expected.jsonl"
    row = _row("lat1", "real_latin", "mero", "मेरो")
    del row["expected"]
    _write_jsonl(missing_expected, [row])
    with pytest.raises(ValueError, match="missing string field 'expected'"):
        load_real53_rows(missing_expected)

    bad_meta_fixture = tmp_path / "bad_meta.jsonl"
    _write_jsonl(bad_meta_fixture, [_row("lat1", "real_latin", "mero", "मेरो")])
    metadata_path_for(bad_meta_fixture).write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="metadata root must be a JSON object"):
        load_real53_rows(bad_meta_fixture)

    # Blank lines are ignored while preserving line-based global_index.
    blank_fixture = tmp_path / "blank.jsonl"
    blank_fixture.write_text(
        "\n" + json.dumps(_row("lat1", "real_latin", "mero", "मेरो"), ensure_ascii=False) + "\n\n",
        encoding="utf-8",
    )
    result = load_real53_rows(blank_fixture)
    assert result["total"] == 1
    assert result["rows"][0]["global_index"] == 1


def test_save_label_updates_row_preserves_other_lines_and_metadata(tmp_path: Path) -> None:
    fixture = tmp_path / "tiny.jsonl"
    rows = _tiny_rows()
    _write_jsonl(fixture, rows)
    metadata_path = metadata_path_for(fixture)
    _write_metadata(metadata_path, fixture)
    before_lines = fixture.read_text(encoding="utf-8").splitlines()

    result = save_real53_label(fixture, "lat1", "मेरो नाम नयाँ")
    assert result["saved"] is True
    assert result["metadata_updated"] is True
    assert result["row"]["row_id"] == "lat1"
    assert result["row"]["expected"] == "मेरो नाम नयाँ"
    assert result["row"]["index"] == 0
    assert result["row"]["global_index"] == 1
    assert result["row"]["input"] == "mero naam"
    assert result["row"]["model_output"] == normalize("mero naam").text
    assert result["row"]["category"] == "real_latin"
    assert result["row"]["source"] == "test_source"
    assert result["row"]["license"] == "CC BY 4.0"

    after_bytes = fixture.read_bytes()
    assert result["fixture_sha256"] == hashlib.sha256(after_bytes).hexdigest()
    assert result["fixture_bytes"] == len(after_bytes)
    after_lines = after_bytes.decode("utf-8").splitlines()
    assert len(after_lines) == len(before_lines)
    assert after_lines[0] == before_lines[0]  # Devanagari no-op row verbatim
    assert after_lines[2] == before_lines[2]  # English-heavy row verbatim
    assert after_lines[3] == before_lines[3]  # Mixed row verbatim
    updated = json.loads(after_lines[1])
    assert updated["expected"] == "मेरो नाम नयाँ"
    assert updated["row_id"] == "lat1"
    assert list(updated.keys()) == list(rows[1].keys())

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["fixture_sha256"] == result["fixture_sha256"]
    assert metadata["fixture_bytes"] == len(after_bytes)
    assert metadata["label_status"] == "assistant_drafted_pending_human_verification"
    assert metadata["label_provenance"] == "draft labels for testing"
    reloaded = load_real53_rows(fixture)
    assert reloaded["rows"][0]["expected"] == "मेरो नाम नयाँ"
    assert reloaded["fixture_sha256"] == result["fixture_sha256"]


def test_save_label_without_metadata_and_without_trailing_newline(tmp_path: Path) -> None:
    fixture = tmp_path / "tiny.jsonl"
    rows = _tiny_rows()
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)  # no final newline
    fixture.write_text(text, encoding="utf-8")
    result = save_real53_label(fixture, "mix1", "मेरो account नयाँ")
    assert result["saved"] is True
    assert result["metadata_updated"] is False
    assert not metadata_path_for(fixture).exists()
    raw = fixture.read_text(encoding="utf-8")
    assert raw.endswith("\n")
    assert json.loads(raw.splitlines()[-1])["expected"] == "मेरो account नयाँ"
    assert len(raw.splitlines()) == 4


def test_save_preserves_crlf_and_cr_line_endings(tmp_path: Path) -> None:
    crlf_fixture = tmp_path / "crlf.jsonl"
    rows = _tiny_rows()
    text = "\r\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\r\n"
    crlf_fixture.write_bytes(text.encode("utf-8"))
    save_real53_label(crlf_fixture, "lat1", "नयाँ")
    raw = crlf_fixture.read_bytes().decode("utf-8")
    assert "\r\n" in raw
    assert raw.split("\r\n")[1] == json.dumps(
        {**rows[1], "expected": "नयाँ"}, ensure_ascii=False
    )

    cr_fixture = tmp_path / "cr.jsonl"
    text_cr = "\r".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\r"
    cr_fixture.write_bytes(text_cr.encode("utf-8"))
    save_real53_label(cr_fixture, "lat1", "नयाँ")
    raw_cr = cr_fixture.read_bytes().decode("utf-8")
    assert raw_cr.split("\r")[1] == json.dumps(
        {**rows[1], "expected": "नयाँ"}, ensure_ascii=False
    )


def test_save_errors_leave_file_unchanged(tmp_path: Path) -> None:
    fixture = tmp_path / "tiny.jsonl"
    _write_jsonl(fixture, _tiny_rows())
    original = fixture.read_bytes()
    with pytest.raises(ValueError, match="non-empty"):
        save_real53_label(fixture, "lat1", "")
    with pytest.raises(ValueError, match="non-empty"):
        save_real53_label(fixture, "lat1", "   \n")
    with pytest.raises(KeyError):
        save_real53_label(fixture, "missing", "label")
    with pytest.raises(ValueError, match="not in the Real53 Latin/mixed subset"):
        save_real53_label(fixture, "dev1", "label")
    with pytest.raises(FileNotFoundError, match="Real53 fixture not found"):
        save_real53_label(tmp_path / "missing.jsonl", "lat1", "label")
    assert fixture.read_bytes() == original


def test_save_errors_on_bad_files(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "bad_utf8.jsonl"
    bad_utf8.write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError, match="not valid UTF-8"):
        save_real53_label(bad_utf8, "lat1", "label")

    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("{oops}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON on line 1"):
        save_real53_label(malformed, "lat1", "label")

    non_object = tmp_path / "non_object.jsonl"
    non_object.write_text("42\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        save_real53_label(non_object, "lat1", "label")

    duplicate = tmp_path / "duplicate.jsonl"
    _write_jsonl(
        duplicate,
        [
            _row("lat1", "real_latin", "mero", "मेरो"),
            _row("lat1", "real_mixed", "mero", "मेरो"),
        ],
    )
    with pytest.raises(ValueError, match="duplicate row_id"):
        save_real53_label(duplicate, "lat1", "label")

    missing_input = tmp_path / "missing_input.jsonl"
    row = _row("lat1", "real_latin", "mero", "मेरो")
    del row["input"]
    _write_jsonl(missing_input, [row])
    with pytest.raises(ValueError, match="missing string field 'input'"):
        save_real53_label(missing_input, "lat1", "label")


def test_save_cleans_temp_file_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = tmp_path / "tiny.jsonl"
    _write_jsonl(fixture, _tiny_rows())
    original = fixture.read_bytes()

    def failing_replace(_src: str, _dst: object) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(real53_review.os, "replace", failing_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        save_real53_label(fixture, "lat1", "नयाँ")
    assert fixture.read_bytes() == original
    assert list(tmp_path.glob("*.tmp")) == []


def test_default_fixture_path_points_to_repo_fixture() -> None:
    assert DEFAULT_REAL53_PATH.resolve() == REAL_FIXTURE.resolve()
