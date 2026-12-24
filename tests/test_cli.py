"""Tests for nepglish_norm.cli."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from nepglish_norm.cli import main
from nepglish_norm.variant_dictionary import VariantDictionary

A3 = "mero account ko balance kati cha"
A3_OUT = "मेरो account को balance कति छ"


def test_normalize_text_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", A3])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == A3_OUT
    assert captured.err == ""


def test_verbose_flag_accepted_before_and_after_subcommand(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--verbose", "normalize", A3]) == 0
    capsys.readouterr()
    assert main(["normalize", "--verbose", A3]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == A3_OUT


def test_help_returns_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["normalize", "--help"]) == 0
    captured = capsys.readouterr()
    assert "normalize" in captured.out.lower()
    assert main(["--help"]) == 0
    capsys.readouterr()


def test_python_m_entrypoint_runs() -> None:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    completed = subprocess.run(
        [sys.executable, "-m", "nepglish_norm", "normalize", A3],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert completed.returncode == 0
    assert completed.stdout.strip() == A3_OUT
    assert completed.stderr == ""


def test_module_main_executes_in_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["nepglish_norm", "normalize", A3])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("nepglish_norm", run_name="__main__", alter_sys=True)
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == A3_OUT


def test_main_module_is_safe_to_import() -> None:
    import importlib

    module = importlib.import_module("nepglish_norm.__main__")
    assert module is not None


def test_normalize_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--json", A3])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert set(payload) == {"text", "replacements", "unresolved", "stats"}
    assert payload["text"] == A3_OUT
    assert payload["unresolved"] == []
    assert payload["stats"] == {"tokens": 6, "replaced": 4, "unresolved": 0}
    assert isinstance(payload["replacements"], list) and payload["replacements"]
    first = payload["replacements"][0]
    assert set(first) == {"original", "chosen", "candidates", "confidence", "rule"}
    assert first["original"] == "mero"
    assert first["chosen"] == "मेरो"
    assert first["rule"] == "pvd"
    assert first["candidates"]
    assert all(isinstance(pair, list) and len(pair) == 2 for pair in first["candidates"])
    account = next(r for r in payload["replacements"] if r["original"] == "account")
    assert account["chosen"] is None
    assert account["rule"] == "english_wordlist"


def test_normalize_json_keeps_ambiguous_token(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--json", "pani"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["text"] == "pani"
    assert payload["unresolved"] == ["pani"]
    replacement = payload["replacements"][0]
    assert replacement["chosen"] is None
    assert len(replacement["candidates"]) >= 2
    assert replacement["confidence"] < 0.70


def test_normalize_context_flag(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "pani को bottle"
    rc = main(["normalize", "--context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "पानी को bottle"
    rc = main(["normalize", "--json", "--context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["text"] == "पानी को bottle"
    pani = next(r for r in payload["replacements"] if r["original"] == "pani")
    assert pani["rule"] == "context"
    assert pani["chosen"] == "पानी"


def test_normalize_corpus_context_flag(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["normalize", "--corpus-context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "पानी को bottle"
    rc = main(["normalize", "--json", "--corpus-context", "pani ko bottle"])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    pani = next(r for r in payload["replacements"] if r["original"] == "pani")
    assert pani["rule"] == "corpus_context"
    assert pani["chosen"] == "पानी"


def test_normalize_file_and_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = tmp_path / "input.txt"
    input_path.write_text("mero naam ram ho", encoding="utf-8")
    out_path = tmp_path / "output.txt"
    rc = main(["normalize", "--file", str(input_path), "--out", str(out_path)])
    captured = capsys.readouterr()
    assert rc == 0
    assert out_path.read_text(encoding="utf-8") == "मेरो नाम राम हो"
    assert captured.out == ""
    assert captured.err == ""


def test_normalize_json_with_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path = tmp_path / "input.txt"
    input_path.write_text("mero naam ram ho", encoding="utf-8")
    rc = main(["normalize", "--json", "--file", str(input_path)])
    captured = capsys.readouterr()
    assert rc == 0
    payload = json.loads(captured.out)
    assert payload["text"] == "मेरो नाम राम हो"


def test_missing_file_returns_one_and_writes_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(["normalize", "--file", str(tmp_path / "missing.txt")])
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert captured.err.strip()
    assert "Traceback" not in captured.err


def test_verbose_prints_traceback_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(["normalize", "--verbose", "--file", str(tmp_path / "missing.txt")])
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert "Traceback (most recent call last)" in captured.err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["bogus"],
        ["normalize"],
        ["normalize", "some text", "--file", "x.txt"],
        ["pvd"],
        ["pvd", "bogus"],
        ["normalize", "--unknown-flag", "x"],
    ],
)
def test_usage_errors_return_two(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(argv)
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    assert captured.err.strip()


def test_pvd_stats(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["pvd", "stats"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    assert "PVD size:" in captured.out
    assert "entries" in captured.out
    assert "coverage" in captured.out.lower()


def test_pvd_expand_writes_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps({"version": "1.0", "source": "test", "entries": {}}), encoding="utf-8"
    )
    corpus = tmp_path / "corpus.tsv"
    corpus.write_text("ram\tराम\t100\n", encoding="utf-8")
    out_path = tmp_path / "out.json"
    rc = main(
        ["pvd", "expand", str(corpus), "--pvd", str(seed), "--out", str(out_path)]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert out_path.exists()
    loaded = VariantDictionary.load(out_path)
    assert [w for w, _ in loaded.lookup("RM")] == ["राम"]
    assert captured.out.strip()


def test_pvd_expand_in_place_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps({"version": "1.0", "source": "test", "entries": {}}), encoding="utf-8"
    )
    corpus = tmp_path / "corpus.tsv"
    corpus.write_text("ram\tराम\t100\n", encoding="utf-8")
    rc = main(["pvd", "expand", str(corpus), "--pvd", str(seed)])
    capsys.readouterr()
    assert rc == 0
    loaded = VariantDictionary.load(seed)
    assert [w for w, _ in loaded.lookup("RM")] == ["राम"]


def test_pvd_expand_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps({"version": "1.0", "source": "test", "entries": {}}), encoding="utf-8"
    )
    rc = main(["pvd", "expand", str(tmp_path / "missing.tsv"), "--pvd", str(seed)])
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.err.strip()
    assert "Traceback" not in captured.err
