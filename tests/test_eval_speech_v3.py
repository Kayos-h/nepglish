"""Tests for scripts/eval_speech_v3.py."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "eval_speech_v3.py"
GOLD = ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl"
MIXED = ROOT / "tests" / "fixtures" / "mixed_sentences_50.txt"
WORDLIST = ROOT / "nepglish_norm" / "data" / "english_wordlist.txt"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_speech_v3", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def eval_module() -> ModuleType:
    return load_script()


def test_metric_helpers(eval_module: ModuleType) -> None:
    assert eval_module.eval_tokens("I don't know") == ["I", "don't", "know"]
    assert eval_module.char_distance("kitten", "sitting") == 3
    assert eval_module.char_distance("", "abc") == 3
    assert eval_module.char_distance("abc", "") == 3
    assert eval_module.token_edit_distance(["a", "b"], ["a", "c"]) == 1
    assert eval_module.token_edit_distance(["a"], []) == 1
    flags = eval_module._issue_flags("  mero  naam\t।\n")
    assert flags["leading_or_trailing_whitespace"]
    assert flags["double_spaces"]
    assert flags["tab_or_newline"]
    assert flags["space_before_danda"] is False
    assert eval_module._symbol_count("mero 😀 ₹ +") == 3


def test_issue_counts_aggregate_rows(eval_module: ModuleType) -> None:
    counts = eval_module._count_issues(["mero  naam", "mero naam", " गर्\u200dयो"])
    assert counts["double_spaces"] == 1
    assert counts["leading_or_trailing_whitespace"] == 1
    assert counts["zwj"] == 1


def test_english_fnr_helper(eval_module: ModuleType) -> None:
    wordlist = frozenset({"account", "balance"})
    ref = eval_module._english_reference_tokens("mero account balance", wordlist)
    assert ref == {"account": 1, "balance": 1}
    missing, total, tokens = eval_module._english_fnr(ref, "मेरो account balance")
    assert (missing, total, tokens) == (0, 2, [])
    missing, total, tokens = eval_module._english_fnr(ref, "मेरो खाता")
    assert (missing, total, tokens) == (2, 2, ["account", "balance"])


def test_load_slr143_and_slr54_holdout(tmp_path: Path, eval_module: ModuleType) -> None:
    slr_dir = tmp_path / "slr143"
    slr_dir.mkdir()
    (slr_dir / "MaleVoice.tsv").write_text(
        "\n".join(["audio_id\tsentence", "Voice1\tनमस्ते ।", "", "badline"]) + "\n",
        encoding="utf-8",
    )
    (slr_dir / "FemaleVoice.tsv").write_text(
        "\n".join(["audio_id\tsentence", "Voice2\t  दुई  "]) + "\n", encoding="utf-8"
    )
    grouped = eval_module.load_slr143(slr_dir)
    assert grouped == {"male": [("Voice1", "नमस्ते ।")], "female": [("Voice2", "दुई")]}

    # Build an SLR54 fixture with one row selected by the SHA-256 '00' holdout.
    target_line = 2
    chosen_text = ""
    for candidate in range(2000):
        text = f"परीक्षण वाक्य {candidate}"
        key = f"slr54:{target_line}:{text}"
        if hashlib.sha256(key.encode("utf-8")).hexdigest().startswith("00"):
            chosen_text = text
            break
    assert chosen_text
    slr_path = tmp_path / "slr54.tsv"
    slr_path.write_text(
        "\n".join(["u0\tspk\tबाहिर", f"u1\tspk\t{chosen_text}", "short"]) + "\n",
        encoding="utf-8",
    )
    rows = eval_module.load_slr54_holdout(slr_path)
    assert rows == [("u1", chosen_text)]


def test_post_asr_summary_and_noise_recovery(eval_module: ModuleType) -> None:
    wordlist = frozenset({"account"})
    rows = [
        ("1", "नमस्ते ।"),
        ("2", "नमस्ते  नाम , राम हो ."),
        ("3", "account गर्\u200dयो"),
    ]
    summary = eval_module._post_asr_summary(rows, wordlist)
    assert summary["performed"] is True
    assert summary["rows"] == 3
    assert summary["exact_unchanged_rows"] == 1
    assert summary["idempotence_rate"] == 1.0
    assert summary["issues_before"]["zwj"] == 1
    assert summary["issues_after"].get("zwj", 0) == 0
    assert summary["issues_after"].get("space_before_ascii_punct", 0) == 0
    assert summary["false_normalization_rate"] == 0.0

    clean_rows = [("1", "नमस्ते ।"), ("2", "मेरो नाम राम हो ।")]
    noise = eval_module.evaluate_synthetic_asr_noise(clean_rows, wordlist, limit=10)
    assert noise["performed"] is True
    assert noise["rows"] == 2
    assert noise["raw_noise_cer_vs_reference"] > 0
    assert noise["normalized_cer_vs_reference"] == 0.0
    assert noise["exact_recovery_rate"] == 1.0


def test_synthetic_noise_recipe_is_deterministic(eval_module: ModuleType) -> None:
    text = "नमस्ते, मेरो नाम राम हो ।"
    first = eval_module._synthetic_noise(text)
    second = eval_module._synthetic_noise(text)
    assert first == second
    assert first.startswith("\ufeff  ")
    assert first.endswith(" \t\n")
    assert "\u200d" in first


def test_check_audio_tools_never_claims_metrics(eval_module: ModuleType) -> None:
    result = eval_module.check_audio_tools()
    assert result["performed"] is False
    assert result["metrics_claimed"] is None
    assert result["reason"]
    assert isinstance(result["tools_checked"], list)
    assert result["tools_checked"]


def test_build_report_graceful_without_raw_inputs(tmp_path: Path, eval_module: ModuleType) -> None:
    report = eval_module.build_report(
        gold_path=GOLD,
        mixed_50_path=MIXED,
        wordlist_path=WORDLIST,
        slr143_dir=tmp_path / "missing_slr143",
        slr54_path=tmp_path / "missing_slr54.tsv",
        heldout_path=tmp_path / "missing_heldout.jsonl",
    )
    assert report["report_version"] == "1.0"
    assert report["post_asr"]["slr143"]["performed"] is False
    assert report["post_asr"]["slr54_holdout"]["performed"] is False
    assert report["post_asr"]["synthetic_asr_noise"]["performed"] is False
    assert report["pre_tts"]["gold_mixed_english"]["performed"] is True
    assert report["pre_tts"]["mixed_50"]["performed"] is True
    assert report["pre_tts"]["mixed_50"]["rows"] == 50
    assert report["pre_tts"]["real_code_mixed_holdout"]["performed"] is False
    assert report["pre_tts"]["feature_probes_passed"] == "8/8"
    assert report["readiness_pairs"]["post_asr_slr_count"] == 0
    assert report["readiness_pairs"]["pre_tts_count"] >= 30
    assert report["summary"]["audio_roundtrip_performed"] is False
    json.dumps(report, ensure_ascii=False)


def test_build_report_with_tiny_slr_inputs(tmp_path: Path, eval_module: ModuleType) -> None:
    slr_dir = tmp_path / "slr143"
    slr_dir.mkdir()
    male = "\n".join(
        ["audio_id\tsentence"]
        + [f"Voice{i}\tनमस्ते मेरो नाम राम हो {i} ।" for i in range(1, 21)]
    )
    female = "\n".join(
        ["audio_id\tsentence"]
        + [f"Voice{i}\tmero naam , ram ho {i} ." for i in range(30, 50)]
    )
    (slr_dir / "MaleVoice.tsv").write_text(male + "\n", encoding="utf-8")
    (slr_dir / "FemaleVoice.tsv").write_text(female + "\n", encoding="utf-8")
    slr54 = tmp_path / "slr54.tsv"
    slr54.write_text("u0\tspk\tनमस्ते ।\n", encoding="utf-8")
    report = eval_module.build_report(
        gold_path=GOLD,
        mixed_50_path=MIXED,
        wordlist_path=WORDLIST,
        slr143_dir=slr_dir,
        slr54_path=slr54,
        heldout_path=tmp_path / "no_heldout.jsonl",
    )
    slr143 = report["post_asr"]["slr143"]
    assert slr143["performed"] is True
    assert slr143["rows"] == 40
    assert slr143["by_speaker"]["male"]["rows"] == 20
    assert slr143["by_speaker"]["female"]["rows"] == 20
    assert slr143["issues_before"]["space_before_ascii_punct"] == 20
    assert slr143["issues_after"].get("space_before_ascii_punct", 0) == 0
    assert slr143["exact_unchanged_rows"] == 20
    pairs = report["readiness_pairs"]["post_asr_slr"]
    assert len(pairs) >= 36
    assert all(pair["source"] == "slr143" for pair in pairs)
    assert report["post_asr"]["synthetic_asr_noise"]["performed"] is True
    assert report["post_asr"]["synthetic_asr_noise"]["rows"] == 20
    assert report["post_asr"]["synthetic_asr_noise"]["normalized_cer_vs_reference"] == 0.0
