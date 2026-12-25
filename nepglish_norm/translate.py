"""Pluggable natural-English translation layer for the UI's Output 2.

Primary path: if ``TRANSLATE_API_BASE`` and ``TRANSLATE_API_KEY`` are set, the
normalized Output 1 text is sent to an OpenAI-compatible
``/chat/completions`` endpoint (DeepSeek, OpenRouter, Gemini OpenAI-compatible
endpoint, local Ollama, etc.) with the fixed system prompt below.

Fallback path: when no endpoint/key is configured (or the API call fails), the
deterministic ``to_english`` gloss mapper is used and the UI shows:
``Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English``.

No network call is made unless both ``TRANSLATE_API_BASE`` and
``TRANSLATE_API_KEY`` are configured. API keys are never logged or returned.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.request import Request, urlopen

from nepglish_norm.to_english import to_english

TRANSLATION_SYSTEM_PROMPT = (
    "Translate the following Nepali and English code-mixed text into clear, "
    "natural English. Preserve technical English terms and proper nouns "
    "accurately. Output only the English translation."
)
DETERMINISTIC_GLOSS_BADGE = (
    "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English"
)
DEFAULT_TRANSLATE_MODEL = "deepseek-chat"
DEFAULT_TRANSLATE_TIMEOUT = 20.0
NATURAL_BACKEND = "openai_compatible"
GLOSS_BACKEND = "deterministic_lexicon_v1"


@dataclass(frozen=True)
class TranslateConfig:
    """Resolved OpenAI-compatible translation backend settings."""

    api_base: str
    api_key: str
    model: str
    timeout: float


@dataclass(frozen=True)
class TranslationResult:
    """Result of translating Output 1 to natural or deterministic-gloss English."""

    text: str
    mode: str
    backend: str
    status: str
    model: str | None
    badge: str | None
    reason: str | None
    unmapped: tuple[str, ...]
    unmapped_count: int
    translated_words: int
    english_words: int


def get_translate_config() -> TranslateConfig | None:
    """Return translation config from env, or None when endpoint/key is missing."""
    api_base = os.environ.get("TRANSLATE_API_BASE", "").strip()
    api_key = os.environ.get("TRANSLATE_API_KEY", "").strip()
    if not api_base or not api_key:
        return None
    model = os.environ.get("TRANSLATE_MODEL", "").strip() or DEFAULT_TRANSLATE_MODEL
    raw_timeout = os.environ.get("TRANSLATE_TIMEOUT", "").strip()
    timeout = DEFAULT_TRANSLATE_TIMEOUT
    if raw_timeout:
        try:
            parsed = float(raw_timeout)
        except ValueError:
            parsed = 0.0
        if parsed > 0:
            timeout = parsed
    return TranslateConfig(api_base=api_base, api_key=api_key, model=model, timeout=timeout)


def translation_status() -> dict[str, Any]:
    """Return JSON-friendly configuration/status metadata (never includes the key)."""
    config = get_translate_config()
    if config is None:
        return {
            "configured": False,
            "mode": "gloss",
            "backend": GLOSS_BACKEND,
            "model": None,
            "fallback_badge": DETERMINISTIC_GLOSS_BADGE,
            "system_prompt": TRANSLATION_SYSTEM_PROMPT,
        }
    return {
        "configured": True,
        "mode": "natural",
        "backend": NATURAL_BACKEND,
        "model": config.model,
        "fallback_badge": DETERMINISTIC_GLOSS_BADGE,
        "system_prompt": TRANSLATION_SYSTEM_PROMPT,
    }


def _endpoint_url(api_base: str) -> str:
    """Build the OpenAI-compatible chat-completions URL from the configured base."""
    base = api_base.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _extract_translation(payload: object) -> str:
    """Extract assistant text from an OpenAI-compatible response payload."""
    if not isinstance(payload, dict):
        raise ValueError("translation response must be a JSON object")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("translation response has no choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise ValueError("translation choice is not an object")
    content: object = None
    message = first.get("message")
    if isinstance(message, dict):
        content = message.get("content")
    if content is None:
        content = first.get("text")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(str(part["text"]))
            elif isinstance(part, str):
                parts.append(part)
        text = "".join(parts)
    else:
        raise ValueError("translation response is missing message content")
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("translation response content is empty")
    return cleaned


def _call_openai_compatible(config: TranslateConfig, text: str) -> str:
    """Call the configured OpenAI-compatible chat-completions endpoint."""
    payload = {
        "model": config.model,
        "messages": [
            {"role": "system", "content": TRANSLATION_SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        "temperature": 0.0,
        "stream": False,
    }
    request = Request(
        _endpoint_url(config.api_base),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {config.api_key}",
        },
        method="POST",
    )
    with urlopen(request, timeout=config.timeout) as response:
        raw = response.read()
    decoded = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return _extract_translation(json.loads(decoded))


def _gloss_result(
    text: str,
    *,
    status: str,
    reason: str | None,
    model: str | None = None,
) -> TranslationResult:
    """Build a deterministic-gloss fallback TranslationResult."""
    english = to_english(text)
    return TranslationResult(
        text=english.text,
        mode="gloss",
        backend=GLOSS_BACKEND,
        status=status,
        model=model,
        badge=DETERMINISTIC_GLOSS_BADGE,
        reason=reason,
        unmapped=english.unmapped,
        unmapped_count=english.unmapped_count,
        translated_words=english.translated_words,
        english_words=english.english_words,
    )


def translate_text(text: str) -> TranslationResult:
    """Translate normalized Output 1 to English using API or deterministic gloss.

    Args:
        text: Output 1 normalized Nepali + English text.

    Returns:
        A :class:`TranslationResult`. No network call occurs unless both
        ``TRANSLATE_API_BASE`` and ``TRANSLATE_API_KEY`` are configured; any
        API failure falls back cleanly to the deterministic gloss with the
        fallback badge and a reason.
    """
    config = get_translate_config()
    if config is None:
        return _gloss_result(text, status="gloss_no_config", reason=None)
    if not text.strip():
        return TranslationResult(
            text="",
            mode="natural",
            backend=NATURAL_BACKEND,
            status="ok",
            model=config.model,
            badge=None,
            reason=None,
            unmapped=(),
            unmapped_count=0,
            translated_words=0,
            english_words=0,
        )
    try:
        translated = _call_openai_compatible(config, text)
    except Exception as exc:  # graceful fallback for any provider/network error
        return _gloss_result(
            text,
            status="gloss_api_error",
            reason=f"Natural translation API failed; using deterministic gloss: {exc}",
            model=config.model,
        )
    return TranslationResult(
        text=translated,
        mode="natural",
        backend=NATURAL_BACKEND,
        status="ok",
        model=config.model,
        badge=None,
        reason=None,
        unmapped=(),
        unmapped_count=0,
        translated_words=0,
        english_words=0,
    )
