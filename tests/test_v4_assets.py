"""Tests for v0.4.0 shipped assets/scripts (calibrated PVD, surface lexicon, guard batch)."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from nepglish_norm.normalize import normalize
from nepglish_norm.variant_dictionary import VariantDictionary
from scripts import benchmark_v4 as bench4
from scripts import (
    build_surface_lexicon_v4,
    calibrate_pvd_v4,
    expand_wordlist_v4,
)

ROOT = Path(__file__).resolve().parent.parent
PVD_V4 = ROOT / "nepglish_norm" / "data" / "pvd_v4.json"
SURFACE = ROOT / "nepglish_norm" / "data" / "surface_lexicon_v4.json"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"
ADDITIONS_V4 = ROOT / "data" / "wordlist_additions_v4.tsv"
V4_REPORT = ROOT / "benchmarks" / "v4_report.json"


def test_calibrated_pvd_v4_shape_weights_and_stats() -> None:
    payload = json.loads(PVD_V4.read_text(encoding="utf-8"))
    assert payload["version"] == "4.0"
    assert payload["is_calibrated_corpus_pvd"] is True
    assert "Calibrated real-corpus PVD v4.0" in payload["source"]
    assert "CC BY-SA 4.0" in payload["license"]
    calibration = payload["calibration"]
    assert calibration["min_candidate_count"] == 2
    assert calibration["min_singleton_total"] == 50
    assert calibration["max_candidates"] == 15
    assert calibration["smoothing_k"] == 10.0
    stats = payload["stats"]
    assert stats["before"]["codes"] == 9685
    assert stats["before"]["singleton_codes"] == 3759
    assert stats["before"]["confident_codes"] == 6543
    assert stats["after"]["codes"] == 6642
    assert stats["after"]["entries"] == 29169
    assert stats["after"]["confident_codes"] == 3147
    assert stats["after"]["singleton_codes"] == 716
    assert stats["after"]["confident_singletons"] == 716
    assert stats["after"]["confident_codes_excluding_singletons"] == 2431
    assert stats["changes"]["dropped_low_evidence_singleton_codes"] == 3043
    entries = payload["entries"]
    assert len(entries) == 6642
    for code, items in entries.items():
        assert 1 <= len(items) <= 15, code
        weights = [float(item[1]) for item in items]
        counts = [int(item[2]) for item in items]
        assert abs(sum(weights) - 1.0) < 1e-5, code
        assert weights == sorted(weights, reverse=True), code
        assert all(0.0 <= weight <= 1.0 for weight in weights)
        assert all(count >= 2 for count in counts), code
        if len(items) == 1:
            assert counts[0] >= 50, code
    loaded = VariantDictionary.load(PVD_V4)
    assert loaded.size() == 29169


def test_calibration_function_handles_singletons_candidates_and_smoothing() -> None:
    entries = {
        "ONE": [["क", 1.0, 10]],
        "KEEP": [["ख", 1.0, 80]],
        "MULTI": [["ग", 0.6, 60], ["घ", 0.3, 30], ["च", 0.1, 1]],
    }
    calibrated, counters = calibrate_pvd_v4.calibrate(
        entries, min_candidate_count=2, min_singleton_total=50, max_candidates=15, smoothing_k=10.0
    )
    assert set(calibrated) == {"KEEP", "MULTI"}
    assert calibrated["KEEP"] == [["ख", 1.0, 80]]
    assert len(calibrated["MULTI"]) == 2
    assert {item[0] for item in calibrated["MULTI"]} == {"ग", "घ"}
    assert abs(sum(item[1] for item in calibrated["MULTI"]) - 1.0) < 1e-5
    assert counters == {
        "dropped_candidates_below_min_count": 1,
        "dropped_low_evidence_singleton_codes": 1,
        "codes_with_uniform_smoothing": 1,
    }


def test_calibration_main_writes_deterministic_payload(tmp_path: Path) -> None:
    source = {
        "version": "1.0",
        "source": "parent",
        "license": "CC BY-SA 4.0",
        "entries": {"X": [["क", 1.0, 10]], "Y": [["ख", 0.7, 70], ["ग", 0.3, 30]]},
    }
    src = tmp_path / "src.json"
    src.write_text(json.dumps(source), encoding="utf-8")
    out = tmp_path / "out.json"
    rc = calibrate_pvd_v4.main(["--input", str(src), "--out", str(out)])
    assert rc == 0
    first = out.read_text(encoding="utf-8")
    rc = calibrate_pvd_v4.main(["--input", str(src), "--out", str(out)])
    assert rc == 0
    assert out.read_text(encoding="utf-8") == first
    payload = json.loads(first)
    assert set(payload["entries"]) == {"Y"}
    assert payload["calibration"]["parent_sha256"] == hashlib.sha256(
        src.read_bytes()
    ).hexdigest()
    assert calibrate_pvd_v4.main(["--smoothing-k", "-1", "--input", str(src)]) == 1


def test_surface_lexicon_asset_metadata_and_provenance() -> None:
    payload = json.loads(SURFACE.read_text(encoding="utf-8"))
    assert payload["version"] == "1.0"
    assert payload["generated_by"] == "scripts/build_surface_lexicon_v4.py"
    assert "CC BY-SA 4.0" in payload["license"]
    assert payload["counts"]["tokens"] == 22057
    assert payload["counts"]["overrides"] == 18
    assert payload["counts"]["seed_unique"] == 950
    assert payload["counts"]["seed_ambiguous"] == 8
    assert payload["counts"]["corpus_shuddha"] == 21081
    assert payload["method"]["holdout_excluded"] is True
    assert payload["inputs"]["overrides"]["sha256"] == hashlib.sha256(
        (ROOT / "scripts" / "surface_overrides_v4.tsv").read_bytes()
    ).hexdigest()
    entries = payload["entries"]
    assert len(entries) == 22057
    assert entries["k"] == [["के", 1.0, 1000]]
    assert entries["j"] == [["जे", 1.0, 1000]]
    assert entries["kp"] == [["केपी", 1.0, 1000]]
    assert entries["bhai"] == [["भाइ", 1.0, 1000]]
    assert entries["bhane"] == [["भने", 1.0, 1000]]
    assert entries["thik"] == [["ठीक", 1.0, 1000]]
    assert entries["lai"] == [["लाई", 1.0, entries["lai"][0][2]]]
    assert entries["le"] == [["ले", 1.0, entries["le"][0][2]]]
    assert entries["pani"][0][1] < 0.70 and len(entries["pani"]) == 2
    assert entries["ma"][0][1] < 0.70 and len(entries["ma"]) == 2


def test_surface_builder_helpers_and_tiny_build() -> None:
    assert build_surface_lexicon_v4.canonicalize("अरु") == "अरू"
    assert build_surface_lexicon_v4.canonicalize("हरु") == "हरू"
    assert build_surface_lexicon_v4.canonicalize("रामहरु") == "रामहरू"
    assert build_surface_lexicon_v4.canonicalize("ख") == "ख"
    assert build_surface_lexicon_v4.convert_roman("geo") is not None
    assert build_surface_lexicon_v4.convert_roman("") is None
    assert build_surface_lexicon_v4.levenshtein("abc", "abd") == 1

    overrides_path = ROOT / "scripts" / "surface_overrides_v4.tsv"
    overrides = build_surface_lexicon_v4.load_overrides(overrides_path)
    assert overrides["k"] == "के"
    assert len(overrides) == 18
    seeds = build_surface_lexicon_v4.load_seed_variants(
        ROOT / "scripts" / "seed_words.tsv"
    )
    assert seeds["lai"] == [("लाई", 292)]
    assert len(seeds["bhai"]) >= 1

    surface, stats = build_surface_lexicon_v4.build_surface(
        roman_counts=Counter({"aaa": 5, "seedonly": 1, "amb": 1, "k": 2}),
        dev_counts=Counter({"अ": 10}),
        brihat_words=frozenset({"अ"}),
        seed_variants={"seedonly": [("सीड", 10)], "amb": [("अ", 5), ("आ", 5)]},
        overrides={"k": "के"},
        corpus_entries={},
        min_roman=2,
    )
    assert surface["k"] == [["के", 1.0, 1000]]
    assert surface["seedonly"] == [["सीड", 1.0, 10]]
    assert surface["amb"][0][1] == 0.5
    assert "aaa" not in surface
    assert stats["overrides"] == 1


def test_surface_builder_loaders_reject_bad_rows(tmp_path: Path) -> None:
    bad_override = tmp_path / "bad_override.tsv"
    bad_override.write_text("only\ttwo\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_surface_lexicon_v4.load_overrides(bad_override)
    conflict = tmp_path / "conflict.tsv"
    conflict.write_text(
        "tok\tके\treason\tsrc\ntok\tका\treason\tsrc\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="conflicting override"):
        build_surface_lexicon_v4.load_overrides(conflict)
    bad_seed = tmp_path / "bad_seed.tsv"
    bad_seed.write_text("only\ttwo\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_surface_lexicon_v4.load_seed_variants(bad_seed)
    bad_pvd = tmp_path / "bad_pvd.json"
    bad_pvd.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        build_surface_lexicon_v4.load_pvd_entries(bad_pvd)


def test_wordlist_v4_additions_provenance_and_wordlist_state() -> None:
    text = ADDITIONS_V4.read_text(encoding="utf-8")
    assert "Boredoom17/Nepali-Corpus" in text
    assert "FrequencyWords en_50k" in text
    assert "CC-BY-SA-4.0" in text
    rows = [
        line.split("\t")
        for line in text.splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert len(rows) == 1211
    words = {
        line.strip().lower()
        for line in WORDLIST.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    assert len(words) == 2524
    assert "plz" in words and "artist" in words and "kitchen" in words and "male" in words
    assert not {"chai", "bhai", "bhane", "geet", "lai", "le"} & words
    manual = 0
    for row in rows:
        assert len(row) == 5
        token, count, rank, rule, attempt = row
        assert token.isascii() and token.isalpha() and token.islower()
        assert token in words
        assert int(count) > 0
        assert rule in {"manual_allowlist", "observed_english_candidate"}
        assert attempt
        if rule == "manual_allowlist":
            manual += 1
        else:
            assert int(count) >= 10
            assert 1 <= int(rank) <= 25000
            assert 4 <= len(token) <= 20
    assert manual == 35
    assert len(rows) - manual == 1176
    # v3 batch is still present and protected.
    for token in ("account", "balance", "payment", "comment", "videos", "wow"):
        assert token in words
    # Newly protected observed English tokens stay Latin; Nepali tokens still normalize.
    assert normalize("plz artist kitchen skip songs").text == "plz artist kitchen skip songs"
    assert normalize("chai bhai bhane").text == "चाहिँ भाइ भने"


def test_wordlist_v4_script_helpers_and_idempotent_run(tmp_path: Path) -> None:
    rank_path = tmp_path / "en_50k.txt"
    rank_path.write_text("the 100\ntest 50\n123 10\n", encoding="utf-8")
    assert expand_wordlist_v4._english_ranks(rank_path) == {"the": 1, "test": 2}
    cand_path = tmp_path / "cands.txt"
    cand_path.write_text("# comment\nTest\nkitchen\n", encoding="utf-8")
    assert expand_wordlist_v4.load_candidates(cand_path) == ["kitchen", "test"]
    dup = tmp_path / "dup.txt"
    dup.write_text("alpha\nbeta\nALPHA\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        expand_wordlist_v4.load_candidates(dup)
    bad = tmp_path / "bad.txt"
    bad.write_text("bad token!\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid candidate"):
        expand_wordlist_v4.load_candidates(bad)
    assert expand_wordlist_v4._shuddha_attempt("kitchen") == "कित्चेन"
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "en_50k.txt").write_text("kitchen 500\nzzzz 200\n", encoding="utf-8")
    rows = [
        {"text": "kitchen zzzz", "script": "latin", "row_group": "1", "row_index": "1"},
        {"text": "kitchen 😀", "script": "latin", "row_group": "1", "row_index": "2"},
    ]
    (raw / "nepali_corpus_sample.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )
    (tmp_path / "cands2.txt").write_text("kitchen\n", encoding="utf-8")
    (tmp_path / "wordlist.txt").write_text("# header\n\nkitchen\n", encoding="utf-8")
    rc = expand_wordlist_v4.main(
        [
            "--raw-dir",
            str(raw),
            "--wordlist",
            str(tmp_path / "wordlist.txt"),
            "--candidates",
            str(tmp_path / "cands2.txt"),
            "--additions-out",
            str(tmp_path / "additions.tsv"),
        ]
    )
    assert rc == 0
    assert "kitchen" in (tmp_path / "wordlist.txt").read_text(encoding="utf-8")
    assert "kitchen" in (tmp_path / "additions.tsv").read_text(encoding="utf-8")


def test_v4_report_exists_and_matches_assets() -> None:
    assert V4_REPORT.exists()
    report = json.loads(V4_REPORT.read_text(encoding="utf-8"))
    assert report["report_version"] == "4.0"
    assert report["package_version"] == "0.4.0"
    assert report["assets"]["default_pvd_v4"]["sha256"] == hashlib.sha256(
        PVD_V4.read_bytes()
    ).hexdigest()
    assert report["assets"]["surface_lexicon_v4"]["sha256"] == hashlib.sha256(
        SURFACE.read_bytes()
    ).hexdigest()
    assert report["assets"]["wordlist_additions_v4"]["sha256"] == hashlib.sha256(
        ADDITIONS_V4.read_bytes()
    ).hexdigest()
    assert report["assets"]["default_pvd_v4"]["codes"] == 6642
    assert report["assets"]["surface_lexicon_v4"]["tokens"] == 22057
    assert report["inputs"]["reference_english_wordlist"]["words"] == 2524
    assert bench4.DEFAULT_OUT == V4_REPORT
