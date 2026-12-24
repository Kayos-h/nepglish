"""Tests for scripts/build_pvd_from_corpus.py and the sample corpus fixture."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from nepglish_norm.variant_dictionary import VariantDictionary

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_pvd_from_corpus.py"
SAMPLE = ROOT / "tests" / "fixtures" / "sample_corpus.jsonl"
SAMPLE_LABEL = "TEST FIXTURE (SYNTHETIC — NOT A REAL CORPUS)"
SAMPLE_LICENSE = "CC0-1.0 (authored for nepglish_norm tests)"


def load_builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_pvd_from_corpus", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def builder() -> ModuleType:
    return load_builder()


def test_sample_corpus_fixture_is_clearly_labeled() -> None:
    lines = [line for line in SAMPLE.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 10
    for line in lines:
        row = json.loads(line)
        assert "TEST FIXTURE" in row["source"]
        assert "SYNTHETIC" in row["source"]
        assert "NOT A REAL CORPUS" in row["source"]
        assert "CC0-1.0" in row["license"]
        assert row["romanized"] and row["devanagari"]
        assert isinstance(row["count"], int) and row["count"] > 0


def test_build_from_sample_jsonl(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sample_pvd.json"
    rc = builder.main(
        [
            str(SAMPLE),
            "--out",
            str(out),
            "--source",
            SAMPLE_LABEL,
            "--license",
            SAMPLE_LICENSE,
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "Wrote" in captured.out
    assert captured.err == ""

    pvd = VariantDictionary.load(out)
    assert [w for w, _ in pvd.lookup("MRO")] == ["मेरो"]
    assert pvd.lookup("PS") == [("पैसा", pytest.approx(1.0))]
    assert [w for w, _ in pvd.lookup("KT")] == ["खाता"]
    pni = pvd.lookup("PNI")
    assert [w for w, _ in pni] == ["पानी", "पनि"]
    assert [w for _, w in pni] == pytest.approx([40 / 75, 35 / 75])
    assert [w for w, _ in pvd.lookup("HNC")] == ["हुन्छ"]
    assert pvd.lookup("HNC")[0][1] == pytest.approx(1.0)
    assert [w for w, _ in pvd.lookup("BYN")] == ["भएन"]
    assert [w for w, _ in pvd.lookup("BN")] == ["भएन"]

    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["source"] == SAMPLE_LABEL
    assert raw["license"] == SAMPLE_LICENSE
    assert raw["generated_by"] == "scripts/build_pvd_from_corpus.py"
    provenance = raw["provenance"]
    assert provenance["kind"] == "corpus"
    assert provenance["rows_read"] == 10
    assert provenance["rows_used"] == 10
    assert provenance["observations_read"] == 460
    assert provenance["observations_used"] == 460
    assert len(provenance["inputs"]) == 1
    meta = provenance["inputs"][0]
    assert meta["path"] == "sample_corpus.jsonl"
    assert meta["format"] == "jsonl"
    assert len(meta["sha256"]) == 64
    assert meta["rows"] == 10
    assert meta["observed_sources"] == [SAMPLE_LABEL]
    assert meta["observed_licenses"] == [SAMPLE_LICENSE]
    entries = raw["entries"]
    assert [entry[2] for entry in entries["PNI"]] == [40, 35]
    assert entries["HNC"] == [["हुन्छ", pytest.approx(1.0), 50]]
    assert entries["PS"] == [["पैसा", pytest.approx(1.0), 75]]
    for bucket in entries.values():
        assert sum(float(entry[1]) for entry in bucket) == pytest.approx(1.0, abs=1e-6)


def test_build_supports_tsv_txt_and_multiple_inputs(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tsv = tmp_path / "a.tsv"
    tsv.write_text("# comment\n\nram\tराम\t10\nraam\tराम\t5\n", encoding="utf-8")
    txt = tmp_path / "b.txt"
    txt.write_text("shyam\tश्याम\n", encoding="utf-8")
    out = tmp_path / "multi.json"
    rc = builder.main(
        [
            str(tsv),
            str(txt),
            "--out",
            str(out),
            "--source",
            "unit test fixture",
            "--license",
            "CC0-1.0",
        ]
    )
    capsys.readouterr()
    assert rc == 0
    pvd = VariantDictionary.load(out)
    assert [w for w, _ in pvd.lookup("RM")] == ["राम"]
    assert [w for w, _ in pvd.lookup("SYM")] == ["श्याम"]
    raw = json.loads(out.read_text(encoding="utf-8"))
    provenance = raw["provenance"]
    assert provenance["rows_read"] == 3
    assert provenance["rows_used"] == 3
    assert provenance["observations_used"] == 16
    assert [item["format"] for item in provenance["inputs"]] == ["tsv", "txt"]
    assert all(len(item["sha256"]) == 64 for item in provenance["inputs"])
    assert raw["entries"]["RM"][0][2] == 15


def test_min_count_filters_rows(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "c.jsonl"
    rows = [
        {"romanized": "ram", "devanagari": "राम", "count": 10},
        {"romanized": "shyam", "devanagari": "श्याम", "count": 1},
    ]
    data.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    out = tmp_path / "out.json"
    rc = builder.main(
        [
            str(data),
            "--out",
            str(out),
            "--source",
            "unit fixture",
            "--license",
            "CC0-1.0",
            "--min-count",
            "5",
        ]
    )
    capsys.readouterr()
    assert rc == 0
    pvd = VariantDictionary.load(out)
    assert [w for w, _ in pvd.lookup("RM")] == ["राम"]
    assert pvd.lookup("SYM") == []
    provenance = json.loads(out.read_text(encoding="utf-8"))["provenance"]
    assert provenance["rows_read"] == 2
    assert provenance["rows_used"] == 1
    assert provenance["observations_read"] == 11
    assert provenance["observations_used"] == 10


def test_output_is_deterministic(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out1 = tmp_path / "one.json"
    out2 = tmp_path / "two.json"
    args = [str(SAMPLE), "--source", SAMPLE_LABEL, "--license", SAMPLE_LICENSE]
    assert builder.main([*args, "--out", str(out1)]) == 0
    assert builder.main([*args, "--out", str(out2)]) == 0
    capsys.readouterr()
    assert out1.read_bytes() == out2.read_bytes()


def test_missing_provenance_flags_are_usage_errors(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = builder.main([str(SAMPLE), "--out", str(tmp_path / "x.json")])
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.err.strip()
    rc = builder.main([str(SAMPLE), "--out", str(tmp_path / "x.json"), "--source", "s"])
    assert rc == 2
    capsys.readouterr()


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("bad.jsonl", "{not json}\n"),
        ("arr.jsonl", "[]\n"),
        ("nocount.jsonl", '{"romanized": "ram", "devanagari": "राम", "count": -1}\n'),
        ("badcount.jsonl", '{"romanized": "ram", "devanagari": "राम", "count": "x"}\n'),
        ("bad.tsv", "onlyone\n"),
        ("bad_count.tsv", "ram\tराम\tnotint\n"),
        ("negative.tsv", "ram\tराम\t-2\n"),
        ("bad.bin", "ram\tराम\t1\n"),
    ],
)
def test_malformed_inputs_return_one(
    builder: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    filename: str,
    content: str,
) -> None:
    path = tmp_path / filename
    path.write_text(content, encoding="utf-8")
    rc = builder.main(
        [
            str(path),
            "--out",
            str(tmp_path / "out.json"),
            "--source",
            "unit fixture",
            "--license",
            "CC0-1.0",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 1
    assert "error:" in captured.err
    assert not (tmp_path / "out.json").exists()


def test_missing_input_and_bad_min_count_return_one(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = builder.main(
        [
            str(tmp_path / "missing.jsonl"),
            "--out",
            str(tmp_path / "out.json"),
            "--source",
            "unit fixture",
            "--license",
            "CC0-1.0",
        ]
    )
    assert rc == 1
    capsys.readouterr()
    rc = builder.main(
        [
            str(SAMPLE),
            "--out",
            str(tmp_path / "out.json"),
            "--source",
            "unit fixture",
            "--license",
            "CC0-1.0",
            "--min-count",
            "0",
        ]
    )
    assert rc == 1
    capsys.readouterr()


def test_build_pvd_function_validates_arguments(builder: ModuleType) -> None:
    with pytest.raises(ValueError):
        builder.build_pvd([], source="s", license_text="l")
    with pytest.raises(ValueError):
        builder.build_pvd([SAMPLE], source=" ", license_text="l")
    with pytest.raises(ValueError):
        builder.build_pvd([SAMPLE], source="s", license_text=" ")
    with pytest.raises(ValueError):
        builder.build_pvd([SAMPLE], source="s", license_text="l", min_count=0)


def test_jsonl_optional_count_defaults_to_one(
    builder: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "d.jsonl"
    data.write_text('{"romanized": "ram", "devanagari": "राम"}\n', encoding="utf-8")
    out = tmp_path / "out.json"
    rc = builder.main(
        [str(data), "--out", str(out), "--source", "unit", "--license", "CC0-1.0"]
    )
    capsys.readouterr()
    assert rc == 0
    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["entries"]["RM"] == [["राम", pytest.approx(1.0), 1]]
    assert raw["provenance"]["observations_used"] == 1
