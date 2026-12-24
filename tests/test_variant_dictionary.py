"""Tests for nepglish_norm.variant_dictionary and the shipped seed PVD."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import nepglish_norm
from nepglish_norm.variant_dictionary import VariantDictionary, expand_from_corpus

SEED_PATH = Path(nepglish_norm.__file__).resolve().parent / "data" / "seed_pvd.json"
SEED_WORDS_PATH = Path(__file__).resolve().parent.parent / "scripts" / "seed_words.tsv"

SAMPLE_PVD: dict[str, Any] = {
    "version": "1.0",
    "source": "unit-test fixture",
    "entries": {
        "BNN": [["भएन", 0.94], ["भएना", 0.04], ["भयेन", 0.02]],
        "HNCA": [["हुन्छ", 0.88], ["हुनछ", 0.07], ["हुन्छा", 0.05]],
        "AB": [["क", 1.0], ["ख", 1.0]],
        "CD": [["ग", 2.0, 10], ["घ", 6.0, 30]],
    },
}


def write_json(path: Path, payload: Any) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def sample_pvd_file(tmp_path: Path) -> Path:
    return write_json(tmp_path / "sample.json", SAMPLE_PVD)


# --------------------------------------------------------------------- loading & lookup
def test_load_lookup_sorted_weights(sample_pvd_file: Path) -> None:
    pvd = VariantDictionary.load(sample_pvd_file)
    assert pvd.size() == 10
    bnn = pvd.lookup("BNN")
    assert [w for w, _ in bnn] == ["भएन", "भएना", "भयेन"]
    assert [w for _, w in bnn] == pytest.approx([0.94, 0.04, 0.02])
    hnca = pvd.lookup("HNCA")
    assert [w for w, _ in hnca] == ["हुन्छ", "हुनछ", "हुन्छा"]
    assert [w for _, w in hnca] == pytest.approx([0.88, 0.07, 0.05])
    cd = pvd.lookup("CD")
    assert [w for w, _ in cd] == ["घ", "ग"]
    assert [w for _, w in cd] == pytest.approx([0.75, 0.25])


@pytest.mark.parametrize(
    ("code", "expected_words"),
    [
        ("BNN", ["भएन", "भएना", "भयेन"]),
        ("HNCA", ["हुन्छ", "हुनछ", "हुन्छा"]),
        ("AB", ["क", "ख"]),
        ("CD", ["घ", "ग"]),
        ("bnn", ["भएन", "भएना", "भयेन"]),
        ("hnca", ["हुन्छ", "हुनछ", "हुन्छा"]),
        ("ab", ["क", "ख"]),
        ("cd", ["घ", "ग"]),
        ("", []),
        ("ZZZ", []),
        ("X", []),
        ("BN", []),
        ("HNC", []),
        ("ABC", []),
        ("C", []),
        ("D", []),
        ("A", []),
        ("B", []),
        ("   ", []),
        (" cd ", ["घ", "ग"]),
    ],
)
def test_twenty_lookups(
    sample_pvd_file: Path, code: str, expected_words: list[str]
) -> None:
    pvd = VariantDictionary.load(sample_pvd_file)
    result = pvd.lookup(code)
    assert [w for w, _ in result] == expected_words
    if result:
        weights = [w for _, w in result]
        assert sum(weights) == pytest.approx(1.0)
        assert weights == sorted(weights, reverse=True)


def test_lookup_returns_a_copy(sample_pvd_file: Path) -> None:
    pvd = VariantDictionary.load(sample_pvd_file)
    result = pvd.lookup("BNN")
    result.clear()
    assert pvd.lookup("BNN")


def test_load_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        VariantDictionary.load(tmp_path / "nope.json")


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"version": "1.0"},
        {"entries": []},
        {"entries": {"X": "not-a-list"}},
        {"entries": {"X": [["क", -1.0]]}},
        {"entries": {"X": [["क"]]}},
        {"entries": {"X": [["क", 1.0, 1, 2]]}},
        {"entries": {"X": [["", 1.0]]}},
        {"entries": {"X": [["क", "abc"]]}},
        {"entries": {"X": [["क", 1.0, -5]]}},
        {"entries": {"X": [["क", 1.0, 1.5]]}},
        {"entries": {"X": [123]}},
    ],
)
def test_load_rejects_invalid_payloads(tmp_path: Path, payload: Any) -> None:
    path = write_json(tmp_path / "bad.json", payload)
    with pytest.raises(ValueError):
        VariantDictionary.load(path)


def test_load_invalid_json_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        VariantDictionary.load(path)


# --------------------------------------------------------------------- add / save / round-trip
def test_add_then_lookup_normalizes_weights() -> None:
    pvd = VariantDictionary()
    assert pvd.size() == 0
    pvd.add("ABC", "क", 1.0)
    assert pvd.lookup("ABC") == [("क", 1.0)]
    pvd.add("ABC", "ख", 1.0)
    assert [w for w, _ in pvd.lookup("ABC")] == ["क", "ख"]
    assert [w for _, w in pvd.lookup("ABC")] == pytest.approx([0.5, 0.5])
    pvd.add("ABC", "क", 2.0)
    assert [w for w, _ in pvd.lookup("ABC")] == ["क", "ख"]
    assert [w for _, w in pvd.lookup("ABC")] == pytest.approx([0.75, 0.25])
    pvd.add("abc", "ग", 1.0)
    assert pvd.size() == 3
    assert [w for w, _ in pvd.lookup("ABC")] == ["क", "ख", "ग"]


@pytest.mark.parametrize(
    ("code", "word", "weight"),
    [
        ("ABC", "क", -1.0),
        ("ABC", "क", 0.0),
        ("ABC", "क", float("nan")),
        ("ABC", "क", float("inf")),
        ("", "क", 1.0),
        ("   ", "क", 1.0),
        ("ABC", "", 1.0),
        ("ABC", "   ", 1.0),
    ],
)
def test_add_rejects_bad_inputs(code: str, word: str, weight: float) -> None:
    pvd = VariantDictionary()
    with pytest.raises(ValueError):
        pvd.add(code, word, weight)


def test_lookup_empty_code_handling() -> None:
    pvd = VariantDictionary()
    assert pvd.lookup("") == []
    assert pvd.lookup("   ") == []


def test_save_load_round_trip(tmp_path: Path) -> None:
    pvd = VariantDictionary.load(write_json(tmp_path / "in.json", SAMPLE_PVD))
    pvd.add("NEW", "नयाँ", 3.0)
    pvd.add("NEW", "पुरानो", 1.0)
    out = tmp_path / "out.json"
    pvd.save(out)
    loaded = VariantDictionary.load(out)
    assert loaded.size() == pvd.size() == 12
    for code in ["BNN", "HNCA", "AB", "CD", "NEW"]:
        before = pvd.lookup(code)
        after = loaded.lookup(code)
        assert [w for w, _ in after] == [w for w, _ in before]
        assert [w for _, w in after] == pytest.approx([w for _, w in before])
    raw = json.loads(out.read_text(encoding="utf-8"))
    assert raw["version"] == "1.0"
    assert raw["source"] == "unit-test fixture"


def test_save_writes_three_element_entries_with_provenance(
    sample_pvd_file: Path, tmp_path: Path
) -> None:
    pvd = VariantDictionary.load(sample_pvd_file)
    out = tmp_path / "saved.json"
    pvd.save(out)
    raw = json.loads(out.read_text(encoding="utf-8"))
    cd = raw["entries"]["CD"]
    assert [entry[0] for entry in cd] == ["घ", "ग"]
    assert [entry[1] for entry in cd] == pytest.approx([0.75, 0.25])
    assert [entry[2] for entry in cd] == [30, 10]
    bnn = raw["entries"]["BNN"]
    assert [entry[2] for entry in bnn] == [0, 0, 0]
    for bucket in raw["entries"].values():
        for entry in bucket:
            assert len(entry) == 3


# --------------------------------------------------------------------- expand_from_corpus
def write_tsv(path: Path, rows: list[str]) -> Path:
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_expand_from_corpus_updates_pvd_and_keeps_provenance(tmp_path: Path) -> None:
    tsv = write_tsv(
        tmp_path / "corpus.tsv",
        [
            "# romanized\tdevanagari\tcount",
            "ram\tराम\t100",
            "raam\tराम\t100",
            "raam\tरामा\t50",
            "shyam\tश्याम\t5",
            "lowcount\tखराब\t1",
        ],
    )
    pvd = VariantDictionary()
    returned = expand_from_corpus(tsv, 10, pvd=pvd)
    assert returned is pvd
    assert pvd.size() == 2
    rm = pvd.lookup("RM")
    assert [w for w, _ in rm] == ["राम", "रामा"]
    assert [w for _, w in rm] == pytest.approx([0.8, 0.2])
    assert pvd.lookup("SYM") == []
    saved = tmp_path / "expanded.json"
    pvd.save(saved)
    raw = json.loads(saved.read_text(encoding="utf-8"))
    assert raw["entries"]["RM"] == [
        ["राम", pytest.approx(0.8), 200],
        ["रामा", pytest.approx(0.2), 50],
    ]


def test_expand_from_corpus_min_count_is_inclusive(tmp_path: Path) -> None:
    tsv = write_tsv(tmp_path / "corpus.tsv", ["shyam\tश्याम\t5"])
    pvd_5 = expand_from_corpus(tsv, 5, pvd=VariantDictionary())
    assert [w for w, _ in pvd_5.lookup("SYM")] == ["श्याम"]
    pvd_6 = expand_from_corpus(tsv, 6, pvd=VariantDictionary())
    assert pvd_6.size() == 0


def test_expand_from_corpus_without_pvd_uses_default_seed(tmp_path: Path) -> None:
    base_size = VariantDictionary.load(SEED_PATH).size()
    tsv = write_tsv(tmp_path / "corpus.tsv", ["qwertyui\tकखग\t7"])
    pvd = expand_from_corpus(tsv, 1)
    assert pvd.size() > base_size
    assert pvd.size() >= 800


@pytest.mark.parametrize(
    "line",
    [
        "onlytwo\tcolumns",
        "ram\tराम\tnotanint",
        "ram\tराम\t-5",
        "ram\t\t5",
        "\tराम\t5",
    ],
)
def test_expand_from_corpus_rejects_malformed_rows(tmp_path: Path, line: str) -> None:
    tsv = write_tsv(tmp_path / "bad.tsv", [line])
    with pytest.raises(ValueError):
        expand_from_corpus(tsv, 1, pvd=VariantDictionary())


def test_expand_from_corpus_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        expand_from_corpus(tmp_path / "missing.tsv", 1, pvd=VariantDictionary())


# --------------------------------------------------------------------- shipped seed PVD
def load_seed_raw() -> dict[str, Any]:
    return json.loads(SEED_PATH.read_text(encoding="utf-8"))


def test_seed_pvd_is_labeled_synthetic_and_large() -> None:
    raw = load_seed_raw()
    assert raw["version"] == "1.0"
    assert "SYNTHETIC — replace with corpus data before production use" in raw["source"]
    assert "SYNTHETIC" in raw["source"].upper()
    entries = raw["entries"]
    assert isinstance(entries, dict) and entries
    pvd = VariantDictionary.load(SEED_PATH)
    assert pvd.size() >= 800
    for bucket in entries.values():
        assert bucket
        weights = []
        for entry in bucket:
            assert len(entry) == 3
            word, weight, count = entry
            assert isinstance(word, str) and word
            assert any("\u0900" <= ch <= "\u097f" for ch in word), word
            assert isinstance(weight, (int, float)) and weight > 0
            assert isinstance(count, int) and count >= 0
            weights.append(float(weight))
        assert sum(weights) == pytest.approx(1.0, abs=1e-6)


def test_seed_pvd_required_candidates() -> None:
    pvd = VariantDictionary.load(SEED_PATH)
    required = {
        "BYNA": "भएन",
        "BNA": "भएन",
        "HNCA": "हुन्छ",
        "MRO": "मेरो",
        "KO": "को",
        "KTI": "कति",
        "CA": "छ",
        "YO": "यो",
        "BYO": "भयो",
        "KM": "काम",
        "AJA": "आज",
        "KSTO": "कस्तो",
        "NA": "न",
        "PTKO": "पठाएको",
        "KI": "कि",
        "GRDN": "गर्दिन",
        "BNE": "भन्ने",
        "BNKO": "भनेको",
        "RM": "राम",
        "NM": "नाम",
        "HO": "हो",
        "GR": "घर",
    }
    for code, word in required.items():
        candidates = pvd.lookup(code)
        assert candidates, f"missing code {code}"
        assert candidates[0][0] == word, (code, candidates)
        assert candidates[0][1] >= 0.70, (code, candidates)


def test_seed_pvd_pani_is_ambiguous_below_threshold() -> None:
    pvd = VariantDictionary.load(SEED_PATH)
    candidates = pvd.lookup("PNI")
    assert len(candidates) >= 2
    words = {word for word, _ in candidates}
    assert {"पनि", "पानी"} <= words
    assert candidates[0][1] < 0.70
    assert sum(w for _, w in candidates) == pytest.approx(1.0)


def test_seed_words_source_covers_required_categories() -> None:
    assert SEED_WORDS_PATH.exists()
    rows: list[list[str]] = []
    for line in SEED_WORDS_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        assert len(cols) == 4, line
        rows.append(cols)
    function_words = {cols[0] for cols in rows if cols[3] == "function"}
    content_words = {cols[0] for cols in rows if cols[3] == "content"}
    assert len(function_words) >= 500
    assert len(content_words) >= 300
    assert len(function_words | content_words) >= 800
