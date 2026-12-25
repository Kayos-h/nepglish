"""Tests for nepglish_norm.translate (pluggable natural-English layer + gloss fallback)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from nepglish_norm import translate
from nepglish_norm.to_english import to_english
from nepglish_norm.translate import (
    DEFAULT_TRANSLATE_MODEL,
    DEFAULT_TRANSLATE_TIMEOUT,
    DETERMINISTIC_GLOSS_BADGE,
    GLOSS_BACKEND,
    NATURAL_BACKEND,
    TRANSLATION_SYSTEM_PROMPT,
    TranslateConfig,
    TranslationResult,
    _endpoint_url,
    _extract_translation,
    get_translate_config,
    translate_text,
    translation_status,
)


@pytest.fixture(autouse=True)
def _clear_translate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "TRANSLATE_API_BASE",
        "TRANSLATE_API_KEY",
        "TRANSLATE_MODEL",
        "TRANSLATE_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)


class _FakeResponse:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


def test_system_prompt_and_fallback_badge_exact() -> None:
    assert TRANSLATION_SYSTEM_PROMPT == (
        "Translate the following Nepali and English code-mixed text into clear, "
        "natural English. Preserve technical English terms and proper nouns "
        "accurately. Output only the English translation."
    )
    assert DETERMINISTIC_GLOSS_BADGE == (
        "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English"
    )


def test_config_absent_returns_none_and_status_gloss() -> None:
    assert get_translate_config() is None
    status = translation_status()
    assert status["configured"] is False
    assert status["mode"] == "gloss"
    assert status["backend"] == GLOSS_BACKEND
    assert status["model"] is None
    assert status["fallback_badge"] == DETERMINISTIC_GLOSS_BADGE
    assert status["system_prompt"] == TRANSLATION_SYSTEM_PROMPT
    assert "api_key" not in status


def test_config_requires_both_base_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_API_KEY", "secret-key")
    assert get_translate_config() is None
    monkeypatch.delenv("TRANSLATE_API_KEY")
    monkeypatch.setenv("TRANSLATE_API_BASE", "https://api.example.test/v1")
    assert get_translate_config() is None
    monkeypatch.setenv("TRANSLATE_API_KEY", "   ")
    assert get_translate_config() is None


def test_config_defaults_and_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", " https://api.example.test/v1/ ")
    monkeypatch.setenv("TRANSLATE_API_KEY", " secret-key ")
    config = get_translate_config()
    assert config == TranslateConfig(
        api_base="https://api.example.test/v1/",
        api_key="secret-key",
        model=DEFAULT_TRANSLATE_MODEL,
        timeout=DEFAULT_TRANSLATE_TIMEOUT,
    )
    monkeypatch.setenv("TRANSLATE_MODEL", "custom-model")
    monkeypatch.setenv("TRANSLATE_TIMEOUT", "7.5")
    override = get_translate_config()
    assert override is not None
    assert override.model == "custom-model"
    assert override.timeout == pytest.approx(7.5)

    status = translation_status()
    assert status["configured"] is True
    assert status["mode"] == "natural"
    assert status["backend"] == NATURAL_BACKEND
    assert status["model"] == "custom-model"
    assert "secret-key" not in json.dumps(status)


@pytest.mark.parametrize("raw_timeout", ["", "not-a-number", "0", "-5"])
def test_invalid_or_nonpositive_timeout_falls_back(
    monkeypatch: pytest.MonkeyPatch, raw_timeout: str
) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", "http://localhost:11434/v1")
    monkeypatch.setenv("TRANSLATE_API_KEY", "ollama")
    monkeypatch.setenv("TRANSLATE_TIMEOUT", raw_timeout)
    config = get_translate_config()
    assert config is not None
    assert config.timeout == DEFAULT_TRANSLATE_TIMEOUT


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("https://api.deepseek.com/v1", "https://api.deepseek.com/v1/chat/completions"),
        ("https://api.deepseek.com/v1/", "https://api.deepseek.com/v1/chat/completions"),
        (
            "https://openrouter.ai/api/v1/chat/completions",
            "https://openrouter.ai/api/v1/chat/completions",
        ),
        ("http://localhost:11434/v1", "http://localhost:11434/v1/chat/completions"),
    ],
)
def test_endpoint_url(base: str, expected: str) -> None:
    assert _endpoint_url(base) == expected


def test_no_config_gloss_fallback_matches_to_english_and_never_calls_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("network must not be called without config")

    monkeypatch.setattr(translate, "urlopen", forbidden)
    text = "मेरो नाम राम हो"
    result = translate_text(text)
    expected = to_english(text)
    assert isinstance(result, TranslationResult)
    assert result.text == expected.text == "my name is Ram"
    assert result.mode == "gloss"
    assert result.backend == GLOSS_BACKEND
    assert result.status == "gloss_no_config"
    assert result.model is None
    assert result.badge == DETERMINISTIC_GLOSS_BADGE
    assert result.reason is None
    assert result.unmapped == expected.unmapped
    assert result.unmapped_count == expected.unmapped_count
    assert result.translated_words == expected.translated_words
    assert result.english_words == expected.english_words


def test_configured_empty_text_returns_natural_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", "https://api.example.test/v1")
    monkeypatch.setenv("TRANSLATE_API_KEY", "secret")
    monkeypatch.setenv("TRANSLATE_MODEL", "test-model")

    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("network must not be called for empty text")

    monkeypatch.setattr(translate, "urlopen", forbidden)
    result = translate_text("   ")
    assert result.text == ""
    assert result.mode == "natural"
    assert result.backend == NATURAL_BACKEND
    assert result.status == "ok"
    assert result.model == "test-model"
    assert result.badge is None
    assert result.unmapped == ()
    assert result.unmapped_count == 0
    assert result.translated_words == 0
    assert result.english_words == 0


def test_natural_translation_success_request_and_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", "https://api.deepseek.com/v1/")
    monkeypatch.setenv("TRANSLATE_API_KEY", "secret-key")
    monkeypatch.setenv("TRANSLATE_MODEL", "deepseek-chat")
    monkeypatch.setenv("TRANSLATE_TIMEOUT", "9")
    captured: dict[str, Any] = {}

    def fake_urlopen(request: Any, timeout: float) -> _FakeResponse:
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["authorization"] = request.headers.get("Authorization")
        captured["content_type"] = request.headers.get("Content-type")
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(
            {"choices": [{"message": {"role": "assistant", "content": "  My name is Ram.  "}}]}
        )

    monkeypatch.setattr(translate, "urlopen", fake_urlopen)
    source = "मेरो नाम राम हो"
    result = translate_text(source)
    assert result.text == "My name is Ram."
    assert result.mode == "natural"
    assert result.backend == NATURAL_BACKEND
    assert result.status == "ok"
    assert result.model == "deepseek-chat"
    assert result.badge is None
    assert result.reason is None
    assert result.unmapped == ()
    assert result.unmapped_count == 0
    assert result.translated_words == 0
    assert result.english_words == 0

    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["timeout"] == pytest.approx(9.0)
    assert captured["authorization"] == "Bearer secret-key"
    assert captured["content_type"] == "application/json"
    payload = captured["payload"]
    assert payload["model"] == "deepseek-chat"
    assert payload["temperature"] == 0.0
    assert payload["stream"] is False
    assert payload["messages"] == [
        {"role": "system", "content": TRANSLATION_SYSTEM_PROMPT},
        {"role": "user", "content": source},
    ]


def test_extract_translation_supports_content_variants() -> None:
    assert _extract_translation({"choices": [{"message": {"content": " Hi "}}]}) == "Hi"
    assert (
        _extract_translation(
            {
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "Hello "},
                                {"text": "world"},
                                "!",
                            ]
                        }
                    }
                ]
            }
        )
        == "Hello world!"
    )
    assert _extract_translation({"choices": [{"text": " Legacy text "}]}) == "Legacy text"
    # message content None falls back to legacy text
    assert (
        _extract_translation({"choices": [{"message": {"content": None}, "text": "fallback"}]})
        == "fallback"
    )


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ([], "must be a JSON object"),
        ({}, "has no choices"),
        ({"choices": []}, "has no choices"),
        ({"choices": ["not-a-dict"]}, "choice is not an object"),
        ({"choices": [{"message": {}}]}, "missing message content"),
        ({"choices": [{"message": {"content": "   "}}]}, "content is empty"),
        ({"choices": [{"message": {"content": 123}}]}, "missing message content"),
    ],
)
def test_extract_translation_errors(payload: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _extract_translation(payload)


def test_api_errors_fall_back_to_gloss_with_badge_and_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", "http://localhost:11434/v1")
    monkeypatch.setenv("TRANSLATE_API_KEY", "ollama-key")
    monkeypatch.setenv("TRANSLATE_MODEL", "llama-test")
    source = "मेरो नाम राम हो"

    def failing_urlopen(_request: Any, timeout: float) -> object:
        raise OSError("connection refused")

    monkeypatch.setattr(translate, "urlopen", failing_urlopen)
    result = translate_text(source)
    expected = to_english(source)
    assert result.mode == "gloss"
    assert result.backend == GLOSS_BACKEND
    assert result.status == "gloss_api_error"
    assert result.text == expected.text
    assert result.badge == DETERMINISTIC_GLOSS_BADGE
    assert result.reason is not None
    assert "connection refused" in result.reason
    assert "using deterministic gloss" in result.reason
    assert result.model == "llama-test"
    assert "ollama-key" not in result.reason

    def malformed_urlopen(_request: Any, timeout: float) -> _FakeResponse:
        return _FakeResponse({"unexpected": True})

    monkeypatch.setattr(translate, "urlopen", malformed_urlopen)
    malformed = translate_text(source)
    assert malformed.mode == "gloss"
    assert malformed.status == "gloss_api_error"
    assert malformed.badge == DETERMINISTIC_GLOSS_BADGE
    assert malformed.text == expected.text
    assert malformed.reason is not None and "has no choices" in malformed.reason


def test_configured_api_with_full_endpoint_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "TRANSLATE_API_BASE", "https://openrouter.ai/api/v1/chat/completions"
    )
    monkeypatch.setenv("TRANSLATE_API_KEY", "router-key")
    monkeypatch.setenv("TRANSLATE_MODEL", "google/gemini-flash")
    seen: dict[str, str] = {}

    def fake_urlopen(request: Any, timeout: float) -> _FakeResponse:
        seen["url"] = request.full_url
        seen["model"] = json.loads(request.data.decode("utf-8"))["model"]
        return _FakeResponse(
            {"choices": [{"message": {"content": "Natural output"}}]}
        )

    monkeypatch.setattr(translate, "urlopen", fake_urlopen)
    result = translate_text("mero naam ram ho")
    assert result.text == "Natural output"
    assert result.mode == "natural"
    assert seen == {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "model": "google/gemini-flash",
    }
