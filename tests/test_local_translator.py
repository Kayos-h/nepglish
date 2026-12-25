"""Tests for the local offline NLLB translator, prune/train artifacts, and UI wiring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nepglish_norm import local_translator
from nepglish_norm.inspector import inspect_text
from nepglish_norm.local_translator import (
    DEFAULT_MODEL_DIR,
    LocalNllbTranslator,
    clear_local_translator_cache,
    get_local_translator,
    local_model_available,
    local_translator_status,
)
from nepglish_norm.translate import translate_text
from nepglish_norm.ui_app import create_app

ROOT = Path(__file__).resolve().parent.parent
PRUNED_DIR = ROOT / "models" / "nllb-ne-en-pruned"
REF1_RAW = "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle"
REF1_O1 = "भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle"
REF1_EN = "What did brother say? What is my account balance? A bottle of water."
REF2_RAW = (
    "mero account ko paisa ka gayo , maile transaction gareko tiye "
    "usko khata mani ako xaina mero bata gai sakyo"
)
REF2_O1 = (
    "मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ "
    "उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो"
)
REF2_EN = (
    "Where did my account money go? I had made a transaction. "
    "It has not arrived in his account. It has gone from my side."
)


def _enable_real_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point local translator at the default repo model path for this test."""
    monkeypatch.delenv("NEPGLISH_NLLB_MODEL_DIR", raising=False)
    assert local_model_available(), (
        "local NLLB model weights missing; run scripts/prune_nllb_ne_en.py and "
        "scripts/train_nllb_lora.py first"
    )


def test_prune_and_train_metadata_contract() -> None:
    prune = json.loads((PRUNED_DIR / "prune_metadata.json").read_text(encoding="utf-8"))
    assert prune["base_model"] == "facebook/nllb-200-distilled-600M"
    assert prune["license"] == "CC-BY-NC-4.0"
    assert "CC-BY-NC" in prune["license_notice"]
    assert prune["original_param_count"] == 615073792
    assert prune["pruned_param_count"] == 401670144
    assert prune["pruned_param_count"] < prune["original_param_count"]
    assert prune["original_vocab_size"] == 256204
    assert prune["pruned_vocab_size"] == 47804
    assert prune["allowed_language_tokens"] == ["npi_Deva", "eng_Latn"]
    assert prune["verification"]["performed"] is True
    assert prune["verification"]["sentences_checked"] == 10
    assert prune["verification"]["exact_match_to_unpruned"] is True
    assert prune["verification"]["decode"] == "greedy (do_sample=False, num_beams=1)"
    assert len(prune["verification"]["results"]) == 10
    assert all(
        set(item) == {"sentence", "greedy_translation"}
        for item in prune["verification"]["results"]
    )

    train = json.loads(
        (DEFAULT_MODEL_DIR / "train_metadata.json").read_text(encoding="utf-8")
    )
    assert train["license"] == "CC-BY-NC-4.0"
    assert "nllb-ne-en-pruned" in train["base_model"]
    assert train["merged_fp16"] is True
    assert train["vocab_size"] == 47804
    assert train["lora"]["r"] == 16
    assert train["lora"]["lora_alpha"] == 32
    assert set(train["lora"]["target_modules"]) == {
        "q_proj",
        "k_proj",
        "v_proj",
        "out_proj",
    }
    training = train["training"]
    assert training["fp16"] is True
    assert training["gradient_checkpointing"] is True
    assert training["max_length"] == 128
    assert training["per_device_train_batch_size"] == 4
    assert training["gradient_accumulation_steps"] == 4
    assert training["seed"] == 42
    assert training["domain_repeat"] == 4
    assert training["base_pairs_before_repeat"] == 500
    assert train["training_data"]["pairs_used"] == 1031
    assert train["training_data"]["origin_counts"]["domain_curated"] == 708
    assert train["reference_checks"][0]["translation"] == REF1_EN
    assert train["reference_checks"][1]["translation"] == REF2_EN


def test_local_model_lazy_loading_caching_and_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _enable_real_model(monkeypatch)
    clear_local_translator_cache()
    before = local_translator_status()
    assert before["available"] is True
    assert before["mode"] == "local_nllb"
    assert before["backend"] == "nllb-200-distilled-600M-ft"
    assert before["model"] == "nllb-ne-en-ft"
    assert before["model_dir"] == "models/nllb-ne-en-ft"
    assert before["loaded"] is False
    assert before["device"] is None
    assert before["dtype"] is None
    assert before["do_sample"] is False
    assert before["num_beams"] == 4
    assert before["forced_bos_token"] == "eng_Latn"
    assert before["license"] == "CC-BY-NC-4.0"

    first = get_local_translator()
    second = get_local_translator()
    assert first is not None
    assert second is first
    after = local_translator_status()
    assert after["loaded"] is True
    assert after["device"] == first.device
    assert after["dtype"] == first.dtype
    assert first.device in {"cuda", "cpu"}
    assert first.dtype == ("float16" if first.device == "cuda" else "float32")
    assert first.num_beams == 4
    assert first.model_name == "nllb-ne-en-ft"
    assert first.forced_bos_token_id == 47801
    assert first.model_dir == Path(DEFAULT_MODEL_DIR)
    assert local_translator.DO_SAMPLE is False

    with pytest.raises(ValueError, match="num_beams must be fixed"):
        LocalNllbTranslator(DEFAULT_MODEL_DIR, num_beams=2)
    with pytest.raises(FileNotFoundError, match="local NLLB model weights not found"):
        LocalNllbTranslator(tmp_path / "missing-model")
    assert get_local_translator(tmp_path / "missing-model") is None
    assert local_model_available(tmp_path / "missing-model") is False


def test_strict_determinism_bit_for_bit(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_real_model(monkeypatch)
    translator = get_local_translator()
    assert translator is not None
    for source in (REF1_O1, REF2_O1):
        first = translator.translate(source)
        second = translator.translate(source)
        third = translator.translate(source)
        assert first == second == third
        assert first.encode("utf-8") == second.encode("utf-8")
        assert first.strip() == first
        result_a = translate_text(source)
        result_b = translate_text(source)
        assert result_a.text == result_b.text
        assert result_a.mode == "local_nllb"
        assert result_a.badge is None


def test_both_reference_sentences_produce_natural_english(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_real_model(monkeypatch)
    for raw, expected_o1, expected_en in (
        (REF1_RAW, REF1_O1, REF1_EN),
        (REF2_RAW, REF2_O1, REF2_EN),
    ):
        result = inspect_text(raw)
        assert result["output"] == expected_o1
        english = result["english_output"]
        assert english["mode"] == "local_nllb"
        assert english["backend"] == "nllb-200-distilled-600M-ft"
        assert english["status"] == "ok"
        assert english["model"] == "nllb-ne-en-ft"
        assert english["badge"] is None
        assert english["reason"] is None
        assert english["unmapped"] == []
        assert english["unmapped_count"] == 0
        assert english["text"] == expected_en
        assert not any("\u0900" <= ch <= "\u097f" for ch in english["text"])
        assert translate_text(expected_o1).text == expected_en


def test_ui_inspect_route_uses_local_nllb_without_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_real_model(monkeypatch)
    for key in ("TRANSLATE_API_KEY", "TRANSLATE_API_BASE", "TRANSLATE_MODEL"):
        monkeypatch.delenv(key, raising=False)
    client = TestClient(create_app())
    response = client.post("/api/inspect", json={"text": REF1_RAW})
    assert response.status_code == 200
    data: dict[str, Any] = response.json()
    assert data["output"] == REF1_O1
    english = data["english_output"]
    assert english["mode"] == "local_nllb"
    assert english["text"] == REF1_EN
    assert english["badge"] is None
    assert english["backend"] == "nllb-200-distilled-600M-ft"

    options = client.get("/api/options")
    assert options.status_code == 200
    translation = options.json()["translation"]
    assert translation["available"] is True
    assert translation["mode"] == "local_nllb"
    assert translation["model"] == "nllb-ne-en-ft"
    assert translation["do_sample"] is False
    assert translation["num_beams"] == 4
    assert translation["forced_bos_token"] == "eng_Latn"
    assert translation["license"] == "CC-BY-NC-4.0"
    assert "TRANSLATE_API_KEY" not in json.dumps(translation)
