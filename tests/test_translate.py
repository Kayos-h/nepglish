"""Tests for nepglish_norm.translate (local NLLB orchestration + gloss fallback)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from nepglish_norm import local_translator, translate
from nepglish_norm.to_english import to_english
from nepglish_norm.translate import (
    DETERMINISTIC_GLOSS_BADGE,
    GLOSS_BACKEND,
    GLOSS_MODE,
    LOCAL_MODE,
    TranslationResult,
    translate_text,
    translation_status,
)


class _StubTranslator:
    model_name = "nllb-ne-en-ft"

    def __init__(
        self, output: str = "Natural English output.", error: Exception | None = None
    ) -> None:
        self.output = output
        self.error = error
        self.calls: list[str] = []

    def translate(self, text: str) -> str:
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return self.output


def test_fallback_badge_exact_and_no_api_key_wording() -> None:
    assert DETERMINISTIC_GLOSS_BADGE == (
        "Deterministic gloss mode — local NLLB model not available"
    )
    assert "TRANSLATE_API_KEY" not in DETERMINISTIC_GLOSS_BADGE


def test_status_reports_gloss_when_local_model_dir_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing-model"
    status = translation_status()
    assert status["available"] is False
    assert status["mode"] == GLOSS_MODE
    assert status["backend"] == GLOSS_BACKEND
    assert status["model"] is None
    assert status["fallback_badge"] == DETERMINISTIC_GLOSS_BADGE
    assert "requires_api_key" not in status
    assert "TRANSLATE_API_KEY" not in json.dumps(status)
    resolved_status = local_translator.local_translator_status(missing)
    assert resolved_status["available"] is False


def test_no_local_model_falls_back_to_deterministic_gloss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NEPGLISH_NLLB_MODEL_DIR", str(tmp_path / "missing-model"))

    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("local translator must not load when weights are absent")

    monkeypatch.setattr(translate, "get_local_translator", forbidden)
    text = "मेरो नाम राम हो"
    result = translate_text(text)
    expected = to_english(text)
    assert isinstance(result, TranslationResult)
    assert result.text == expected.text == "my name is Ram"
    assert result.mode == GLOSS_MODE
    assert result.backend == GLOSS_BACKEND
    assert result.status == "gloss_no_model"
    assert result.model is None
    assert result.badge == DETERMINISTIC_GLOSS_BADGE
    assert result.reason is None
    assert result.unmapped == expected.unmapped
    assert result.unmapped_count == expected.unmapped_count
    assert result.translated_words == expected.translated_words
    assert result.english_words == expected.english_words


def test_local_model_success_result(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubTranslator("This is natural local English.")
    monkeypatch.setattr(translate, "local_model_available", lambda: True)
    monkeypatch.setattr(translate, "get_local_translator", lambda: stub)
    source = "मेरो नाम राम हो"
    result = translate_text(source)
    assert result.text == "This is natural local English."
    assert result.mode == LOCAL_MODE
    assert result.backend == "nllb-200-distilled-600M-ft"
    assert result.status == "ok"
    assert result.model == "nllb-ne-en-ft"
    assert result.badge is None
    assert result.reason is None
    assert result.unmapped == ()
    assert result.unmapped_count == 0
    assert result.translated_words == 0
    assert result.english_words == 0
    assert stub.calls == [source]


def test_local_translator_none_despite_available_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(translate, "local_model_available", lambda: True)
    monkeypatch.setattr(translate, "get_local_translator", lambda: None)
    result = translate_text("मेरो नाम राम हो")
    assert result.mode == GLOSS_MODE
    assert result.status == "gloss_no_model"
    assert result.badge == DETERMINISTIC_GLOSS_BADGE
    assert result.text == "my name is Ram"


def test_empty_text_with_local_model_does_not_load_or_translate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden() -> object:
        raise AssertionError("empty input must not load the local model")

    monkeypatch.setattr(translate, "local_model_available", lambda: True)
    monkeypatch.setattr(translate, "get_local_translator", forbidden)
    result = translate_text("   ")
    assert result.text == ""
    assert result.mode == LOCAL_MODE
    assert result.backend == "nllb-200-distilled-600M-ft"
    assert result.status == "ok"
    assert result.model == "nllb-ne-en-ft"
    assert result.badge is None
    assert result.reason is None
    assert result.unmapped == ()
    assert result.unmapped_count == 0


def test_empty_text_without_local_model_returns_empty_gloss() -> None:
    result = translate_text("")
    assert result.text == ""
    assert result.mode == GLOSS_MODE
    assert result.status == "gloss_no_model"
    assert result.badge == DETERMINISTIC_GLOSS_BADGE


def test_local_inference_error_falls_back_to_gloss(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubTranslator(error=OSError("synthetic local failure"))
    monkeypatch.setattr(translate, "local_model_available", lambda: True)
    monkeypatch.setattr(translate, "get_local_translator", lambda: stub)
    source = "मेरो नाम राम हो"
    result = translate_text(source)
    expected = to_english(source)
    assert result.mode == GLOSS_MODE
    assert result.backend == GLOSS_BACKEND
    assert result.status == "gloss_local_error"
    assert result.text == expected.text
    assert result.badge == DETERMINISTIC_GLOSS_BADGE
    assert result.reason is not None
    assert "Local NLLB translation failed" in result.reason
    assert "synthetic local failure" in result.reason
    assert result.model == "nllb-ne-en-ft"
    assert result.unmapped == expected.unmapped


def test_local_empty_output_falls_back_to_gloss(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubTranslator("   ")
    monkeypatch.setattr(translate, "local_model_available", lambda: True)
    monkeypatch.setattr(translate, "get_local_translator", lambda: stub)
    source = "मेरो नाम राम हो"
    result = translate_text(source)
    assert result.mode == GLOSS_MODE
    assert result.status == "gloss_local_error"
    assert result.text == "my name is Ram"
    assert result.reason is not None
    assert "empty output" in result.reason
    assert result.badge == DETERMINISTIC_GLOSS_BADGE


def test_translation_status_with_present_local_model_fixture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    model_dir = tmp_path / "fake-ft-model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    (model_dir / "tokenizer.json").write_text("{}", encoding="utf-8")
    (model_dir / "model.safetensors").write_bytes(b"weights")
    monkeypatch.setenv("NEPGLISH_NLLB_MODEL_DIR", str(model_dir))
    local_translator.clear_local_translator_cache()
    status: dict[str, Any] = translation_status()
    assert status["available"] is True
    assert status["mode"] == LOCAL_MODE
    assert status["backend"] == "nllb-200-distilled-600M-ft"
    assert status["model"] == "nllb-ne-en-ft"
    assert status["loaded"] is False
    assert status["do_sample"] is False
    assert status["num_beams"] == 4
    assert status["forced_bos_token"] == "eng_Latn"
    assert status["license"] == "CC-BY-NC-4.0"
    assert status["fallback_badge"] == DETERMINISTIC_GLOSS_BADGE
    assert str(model_dir) in status["model_dir"]
    assert local_translator.local_model_available() is True
