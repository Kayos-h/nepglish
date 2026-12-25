"""Output-2 translation orchestration: local NLLB primary, deterministic gloss fallback.

Primary path: local offline fine-tuned ``models/nllb-ne-en-ft/`` (NLLB-200
distilled 600M, pruned to Nepali+English and LoRA fine-tuned) translates the
normalized Stage 1 output to natural English. No API keys, no cloud calls.

Fallback path: if local model weights are not present on disk (or local
inference fails), use the deterministic ``to_english`` gloss mapper and return
the subtle fallback badge for the UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from nepglish_norm.local_translator import (
    BACKEND_NAME,
    MODEL_NAME,
    get_local_translator,
    local_model_available,
    local_translator_status,
)
from nepglish_norm.to_english import to_english

DETERMINISTIC_GLOSS_BADGE = (
    "Deterministic gloss mode — local NLLB model not available"
)
GLOSS_BACKEND = "deterministic_lexicon_v1"
LOCAL_MODE = "local_nllb"
GLOSS_MODE = "gloss"


@dataclass(frozen=True)
class TranslationResult:
    """Result of translating Output 1 to natural (local NLLB) or gloss English."""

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


def translation_status() -> dict[str, Any]:
    """Return JSON-friendly Output-2 translation status/config metadata."""
    status = local_translator_status()
    status["fallback_badge"] = DETERMINISTIC_GLOSS_BADGE
    return status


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
        mode=GLOSS_MODE,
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
    """Translate Stage 1 Output 1 to English using local NLLB or gloss fallback."""
    available = local_model_available()
    if not text.strip():
        if available:
            return TranslationResult(
                text="",
                mode=LOCAL_MODE,
                backend=BACKEND_NAME,
                status="ok",
                model=MODEL_NAME,
                badge=None,
                reason=None,
                unmapped=(),
                unmapped_count=0,
                translated_words=0,
                english_words=0,
            )
        return _gloss_result(text, status="gloss_no_model", reason=None)

    if available:
        translator = get_local_translator()
        if translator is not None:
            try:
                translated = translator.translate(text)
            except Exception as exc:  # graceful fallback for any local runtime error
                return _gloss_result(
                    text,
                    status="gloss_local_error",
                    reason=(
                        "Local NLLB translation failed; using deterministic gloss: "
                        f"{exc}"
                    ),
                    model=MODEL_NAME,
                )
            if translated.strip():
                return TranslationResult(
                    text=translated.strip(),
                    mode=LOCAL_MODE,
                    backend=BACKEND_NAME,
                    status="ok",
                    model=MODEL_NAME,
                    badge=None,
                    reason=None,
                    unmapped=(),
                    unmapped_count=0,
                    translated_words=0,
                    english_words=0,
                )
            return _gloss_result(
                text,
                status="gloss_local_error",
                reason="Local NLLB returned empty output; using deterministic gloss.",
                model=MODEL_NAME,
            )

    return _gloss_result(text, status="gloss_no_model", reason=None)
