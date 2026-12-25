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
and English output. Language detection is left on (``language=None``) so mixed
utterances are not forced to one language, and VAD is disabled
(``vad_filter=False``) because short/quiet MediaRecorder clips were otherwise
dropped as silence. Generation uses ``temperature=0.0`` and a fixed beam size
for the most deterministic output the backend supports.
"""

from __future__ import annotations

import gc
import importlib
import importlib.util
import io
import logging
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

logger = logging.getLogger(__name__)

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
        "vad_filter": False,
        "language_mode": "auto",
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
        "vad_filter": False,
        "language_mode": "auto",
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


def audio_suffix(content_type: str | None) -> str:
    """Public wrapper returning the temp-file suffix hint for a content type."""
    return _audio_suffix(content_type)


def _get_model(model_cls: Any, model_name: str) -> Any:
    """Load and cache a Whisper model instance."""
    key = (model_name, _device(), _compute_type())
    cached = _MODEL_CACHE.get(key)
    if cached is None:
        cached = model_cls(model_name, device=key[1], compute_type=key[2])
        _MODEL_CACHE[key] = cached
    return cached


def _decode_audio_compat(path: Path) -> Any:
    """Decode audio to 16 kHz mono float32 when PyAV 19 breaks av.open kwargs.

    ``faster-whisper`` 1.2.1 calls ``av.open(..., metadata_errors="ignore")``,
    which PyAV 19 removed (``TypeError: unexpected keyword argument``). When
    that happens we decode the temp file with a compatible ``av.open`` call and
    pass the waveform ndarray directly to ``model.transcribe`` so decoding is
    not attempted twice by faster-whisper.
    """
    av: Any = importlib.import_module("av")
    np: Any = importlib.import_module("numpy")
    fw_audio: Any = importlib.import_module("faster_whisper.audio")
    resampler = av.audio.resampler.AudioResampler(
        format="s16", layout="mono", rate=16000
    )
    raw_buffer = io.BytesIO()
    dtype: Any = None
    try:
        container_cm = av.open(str(path), mode="r", metadata_errors="ignore")
    except TypeError:
        container_cm = av.open(str(path), mode="r")
    with container_cm as container:
        frames = container.decode(audio=0)
        frames = fw_audio._ignore_invalid_frames(frames)
        frames = fw_audio._group_frames(frames, 500000)
        frames = fw_audio._resample_frames(frames, resampler)
        for frame in frames:
            array = frame.to_ndarray()
            dtype = array.dtype
            raw_buffer.write(array)
    del resampler
    gc.collect()
    if dtype is None:
        raise ValueError("decoded audio contained no frames")
    audio = np.frombuffer(raw_buffer.getbuffer(), dtype=dtype)
    waveform: Any = audio.astype(np.float32) / 32768.0
    return waveform


def _collect_transcription(
    model: Any,
    audio_source: Any,
    **kwargs: Any,
) -> tuple[str, object]:
    """Run ``model.transcribe`` and join all segment texts."""
    segments, info = model.transcribe(audio_source, **kwargs)
    text = " ".join(
        str(getattr(segment, "text", "")).strip() for segment in segments
    ).strip()
    return text, info


def _transcribe_with_compat(
    model: Any,
    temp_path: Path,
    **kwargs: Any,
) -> tuple[str, object]:
    """Transcribe a temp file, decoding locally if PyAV breaks av.open kwargs."""
    try:
        return _collect_transcription(model, str(temp_path), **kwargs)
    except TypeError as exc:
        if "metadata_errors" not in str(exc):
            raise
        logger.info(
            "PyAV compatibility fallback: decoding audio locally because "
            "faster-whisper's av.open(metadata_errors=...) is unsupported"
        )
        waveform = _decode_audio_compat(temp_path)
        return _collect_transcription(model, waveform, **kwargs)


def _transcribe_success_payload(
    model_name: str,
    text: str,
    info: object,
    *,
    blob_bytes: int,
    suffix: str,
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
        "vad_filter": False,
        "language_mode": "auto",
        "blob_bytes": blob_bytes,
        "suffix": suffix,
        "decoder_error": None,
    }


def _error_payload(
    model_name: str,
    *,
    error: str,
    reason: str,
    blob_bytes: int,
    suffix: str,
    decoder_error: str | None,
) -> dict[str, Any]:
    """Build the structured transcription error payload with exact diagnostics."""
    return {
        "available": True,
        "status": "error",
        "error": error,
        "backend": WHISPER_BACKEND,
        "model": model_name,
        "reason": reason,
        "text": None,
        "initial_prompt": WHISPER_INITIAL_PROMPT,
        "vad_filter": False,
        "language_mode": "auto",
        "blob_bytes": blob_bytes,
        "suffix": suffix,
        "decoder_error": decoder_error,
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
        raising. Empty audio raises ``ValueError``. Decoder/ffmpeg failures
        return ``status="error"`` with ``blob_bytes``, ``suffix`` and
        ``decoder_error`` diagnostics.
    """
    resolved_model = model_name or _model_name()
    status = whisper_status()
    if not status["available"]:
        return status
    if not audio_bytes:
        raise ValueError("empty audio body")
    suffix = _audio_suffix(content_type)
    blob_bytes = len(audio_bytes)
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
            suffix=suffix,
            delete=False,
        ) as handle:
            handle.write(audio_bytes)
            temp_path = Path(handle.name)
        try:
            model = _get_model(model_cls, resolved_model)
        except Exception as exc:
            reason = (
                f"local whisper model load failed: {exc} "
                f"(blob_bytes={blob_bytes}, suffix={suffix})"
            )
            logger.warning("Local Whisper error: %s", reason)
            return _error_payload(
                resolved_model,
                error="model_load_failed",
                reason=reason,
                blob_bytes=blob_bytes,
                suffix=suffix,
                decoder_error=None,
            )
        try:
            text, info = _transcribe_with_compat(
                model,
                temp_path,
                language=None,
                initial_prompt=WHISPER_INITIAL_PROMPT,
                beam_size=5,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=False,
            )
        except Exception as exc:
            reason = (
                f"local whisper transcription failed: {exc} "
                f"(blob_bytes={blob_bytes}, suffix={suffix}; ffmpeg/decoder error)"
            )
            logger.warning("Local Whisper decode error: %s", reason)
            return _error_payload(
                resolved_model,
                error="decode_failed",
                reason=reason,
                blob_bytes=blob_bytes,
                suffix=suffix,
                decoder_error=str(exc),
            )
        return _transcribe_success_payload(
            resolved_model,
            text,
            info,
            blob_bytes=blob_bytes,
            suffix=suffix,
        )
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass
