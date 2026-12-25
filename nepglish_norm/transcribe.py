"""Optional local faster-whisper backend for the UI ``/api/transcribe`` route.

The local Whisper mode is opportunistic: if ``faster-whisper`` is not
installed, :func:`whisper_status` and :func:`transcribe_audio` return a clear
JSON-friendly ``unavailable`` payload so the UI can disable the toggle and keep
using the browser Web Speech API. No network call is made here; the model is
downloaded/cached by ``faster-whisper`` itself only when the optional package
is installed and a transcription is requested.

The model is chosen for multilingual Nepali/English code-mixed speech (default
``small``; override with ``NEPGLISH_WHISPER_MODEL=medium`` or similar). A
code-switching initial prompt nudges Whisper toward mixed Nepali (Devanagari)
and English output. Generation uses ``temperature=0.0`` and a fixed beam size
for the most deterministic output the backend supports.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import tempfile
from pathlib import Path
from typing import Any

WHISPER_BACKEND = "faster-whisper"
DEFAULT_WHISPER_MODEL = "small"
MAX_AUDIO_BYTES = 25 * 1024 * 1024
WHISPER_INITIAL_PROMPT = (
    "Nepali-English code-mixed speech. The speaker mixes Nepali (Devanagari) "
    "and English naturally: मेरो नाम राम हो, mero account ko balance kati cha, "
    "aaja 10:30 baje meeting cha, thik cha, dhanyabad."
)

_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}


def _model_name() -> str:
    """Resolve the Whisper model name (env override, default ``small``)."""
    value = os.environ.get("NEPGLISH_WHISPER_MODEL", DEFAULT_WHISPER_MODEL).strip()
    return value or DEFAULT_WHISPER_MODEL


def _device() -> str:
    """Resolve the ctranslate2/Whisper device (``cpu`` by default)."""
    value = os.environ.get("NEPGLISH_WHISPER_DEVICE", "cpu").strip()
    return value or "cpu"


def _compute_type() -> str:
    """Resolve the Whisper compute type (``int8`` CPU default)."""
    value = os.environ.get("NEPGLISH_WHISPER_COMPUTE_TYPE", "int8").strip()
    return value or "int8"


def _faster_whisper_installed() -> bool:
    """Return True when the optional ``faster_whisper`` package can be found."""
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def _unavailable_payload(model: str, reason: str) -> dict[str, Any]:
    """Build the consistent unavailable JSON payload."""
    return {
        "available": False,
        "status": "unavailable",
        "backend": WHISPER_BACKEND,
        "model": model,
        "reason": reason,
        "text": None,
        "initial_prompt": WHISPER_INITIAL_PROMPT,
    }


def whisper_status() -> dict[str, Any]:
    """Return availability/status metadata for Local Whisper mode."""
    model = _model_name()
    if not _faster_whisper_installed():
        return _unavailable_payload(
            model,
            "faster-whisper is not installed; Local Whisper mode is disabled. "
            "Install it with `pip install faster-whisper` and restart "
            "(CPU int8 defaults on Windows; no CUDA required), or keep using "
            "the Browser Web Speech API.",
        )
    return {
        "available": True,
        "status": "available",
        "backend": WHISPER_BACKEND,
        "model": model,
        "device": _device(),
        "compute_type": _compute_type(),
        "reason": None,
        "text": None,
        "initial_prompt": WHISPER_INITIAL_PROMPT,
    }


def _audio_suffix(content_type: str | None) -> str:
    """Pick a temp-file suffix hint from the request content type."""
    lowered = (content_type or "").lower()
    for marker, suffix in (
        ("wav", ".wav"),
        ("ogg", ".ogg"),
        ("mp4", ".mp4"),
        ("mpeg", ".mp3"),
        ("mp3", ".mp3"),
        ("webm", ".webm"),
    ):
        if marker in lowered:
            return suffix
    return ".webm"


def _get_model(model_cls: Any, model_name: str) -> Any:
    """Load and cache a Whisper model instance."""
    key = (model_name, _device(), _compute_type())
    cached = _MODEL_CACHE.get(key)
    if cached is None:
        cached = model_cls(model_name, device=key[1], compute_type=key[2])
        _MODEL_CACHE[key] = cached
    return cached


def _transcribe_success_payload(
    model_name: str, text: str, info: object
) -> dict[str, Any]:
    """Build the success JSON payload from Whisper segments/info."""
    language = getattr(info, "language", None)
    probability = getattr(info, "language_probability", None)
    duration = getattr(info, "duration", None)
    return {
        "available": True,
        "status": "ok",
        "backend": WHISPER_BACKEND,
        "model": model_name,
        "reason": None,
        "text": text,
        "language": language if isinstance(language, str) else None,
        "language_probability": (
            float(probability) if isinstance(probability, (int, float)) else None
        ),
        "duration": float(duration) if isinstance(duration, (int, float)) else None,
        "initial_prompt": WHISPER_INITIAL_PROMPT,
    }


def transcribe_audio(
    audio_bytes: bytes,
    *,
    content_type: str | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Transcribe recorded audio locally with ``faster-whisper`` if installed.

    Args:
        audio_bytes: Raw recorded audio bytes (WebM/Opus from MediaRecorder, or WAV).
        content_type: HTTP ``Content-Type`` hint used to choose a temp-file suffix.
        model_name: Optional model override (defaults to env or ``small``).

    Returns:
        A JSON-ready status dictionary. Unavailable fallback returns HTTP-200
        friendly ``{"available": False, "status": "unavailable", ...}`` without
        raising. Empty audio raises ``ValueError``.
    """
    resolved_model = model_name or _model_name()
    status = whisper_status()
    if not status["available"]:
        return status
    if not audio_bytes:
        raise ValueError("empty audio body")
    try:
        module = importlib.import_module("faster_whisper")
        model_cls: Any = vars(module).get("WhisperModel")
    except ImportError as exc:
        return _unavailable_payload(
            resolved_model,
            f"faster-whisper could not be imported; Local Whisper mode is disabled: {exc}",
        )
    if model_cls is None:
        return _unavailable_payload(
            resolved_model,
            "faster-whisper imported but WhisperModel is missing; Local Whisper mode is disabled.",
        )

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="nepglish_audio_",
            suffix=_audio_suffix(content_type),
            delete=False,
        ) as handle:
            handle.write(audio_bytes)
            temp_path = Path(handle.name)
        try:
            model = _get_model(model_cls, resolved_model)
            segments, info = model.transcribe(
                str(temp_path),
                language="ne",
                initial_prompt=WHISPER_INITIAL_PROMPT,
                beam_size=5,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=True,
            )
            text = " ".join(
                str(getattr(segment, "text", "")).strip() for segment in segments
            ).strip()
            return _transcribe_success_payload(resolved_model, text, info)
        except Exception as exc:
            return {
                "available": True,
                "status": "error",
                "backend": WHISPER_BACKEND,
                "model": resolved_model,
                "reason": f"local whisper transcription failed: {exc}",
                "text": None,
                "initial_prompt": WHISPER_INITIAL_PROMPT,
            }
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass
