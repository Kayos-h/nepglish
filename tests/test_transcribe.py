"""Tests for nepglish_norm.transcribe (optional local faster-whisper backend)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nepglish_norm import transcribe
from nepglish_norm.transcribe import (
    MAX_AUDIO_BYTES,
    WHISPER_INITIAL_PROMPT,
    _audio_suffix,
    transcribe_audio,
    whisper_status,
)


@pytest.fixture(autouse=True)
def _clear_model_cache() -> Any:
    transcribe._MODEL_CACHE.clear()
    yield
    transcribe._MODEL_CACHE.clear()


def test_faster_whisper_installed_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe.importlib.util, "find_spec", lambda _name: None)
    assert transcribe._faster_whisper_installed() is False

    monkeypatch.setattr(
        transcribe.importlib.util,
        "find_spec",
        lambda _name: (_ for _ in ()).throw(ImportError("broken")),
    )
    assert transcribe._faster_whisper_installed() is False

    monkeypatch.setattr(
        transcribe.importlib.util,
        "find_spec",
        lambda _name: (_ for _ in ()).throw(ValueError("bad spec")),
    )
    assert transcribe._faster_whisper_installed() is False

    monkeypatch.setattr(transcribe.importlib.util, "find_spec", lambda _name: object())
    assert transcribe._faster_whisper_installed() is True


def test_whisper_status_unavailable_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: False)
    status = whisper_status()
    assert status["available"] is False
    assert status["status"] == "unavailable"
    assert status["backend"] == "faster-whisper"
    assert status["model"] == "small"
    assert status["text"] is None
    assert "faster-whisper is not installed" in status["reason"]
    assert "pip install faster-whisper" in status["reason"]
    assert "CPU int8" in status["reason"]
    assert "no CUDA required" in status["reason"]
    assert status["initial_prompt"] == WHISPER_INITIAL_PROMPT


def test_whisper_status_available_and_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    monkeypatch.setenv("NEPGLISH_WHISPER_MODEL", "medium")
    monkeypatch.setenv("NEPGLISH_WHISPER_DEVICE", "cuda")
    monkeypatch.setenv("NEPGLISH_WHISPER_COMPUTE_TYPE", "float16")
    status = whisper_status()
    assert status["available"] is True
    assert status["status"] == "available"
    assert status["model"] == "medium"
    assert status["device"] == "cuda"
    assert status["compute_type"] == "float16"
    assert status["reason"] is None
    assert status["text"] is None

    monkeypatch.setenv("NEPGLISH_WHISPER_MODEL", "   ")
    monkeypatch.setenv("NEPGLISH_WHISPER_DEVICE", "")
    monkeypatch.setenv("NEPGLISH_WHISPER_COMPUTE_TYPE", " ")
    assert transcribe._model_name() == "small"
    assert transcribe._device() == "cpu"
    assert transcribe._compute_type() == "int8"


@pytest.mark.parametrize(
    ("content_type", "suffix"),
    [
        ("audio/webm;codecs=opus", ".webm"),
        ("audio/wav", ".wav"),
        ("audio/x-wav", ".wav"),
        ("audio/ogg;codecs=opus", ".ogg"),
        ("audio/mp4", ".mp4"),
        ("audio/mpeg", ".mp3"),
        ("audio/mp3", ".mp3"),
        (None, ".webm"),
        ("application/octet-stream", ".webm"),
        ("", ".webm"),
    ],
)
def test_audio_suffix(content_type: str | None, suffix: str) -> None:
    assert _audio_suffix(content_type) == suffix


def test_transcribe_unavailable_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: False)
    result = transcribe_audio(b"webm-bytes", content_type="audio/webm")
    assert result["available"] is False
    assert result["status"] == "unavailable"
    assert result["text"] is None
    assert "faster-whisper is not installed" in result["reason"]
    # Even empty audio returns the graceful unavailable status first.
    empty_result = transcribe_audio(b"")
    assert empty_result["available"] is False
    assert empty_result["status"] == "unavailable"


def test_transcribe_available_empty_audio_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    with pytest.raises(ValueError, match="empty audio body"):
        transcribe_audio(b"")


def _fake_whisper_module(
    *,
    created: list[tuple[str, str, str]],
    transcribe_calls: list[dict[str, Any]],
    fail_init: bool = False,
    fail_transcribe: bool = False,
    missing_model_cls: bool = False,
    minimal_info: bool = False,
) -> SimpleNamespace:
    class FakeSegment:
        def __init__(self, text: str) -> None:
            self.text = text

    class FakeInfo:
        language = "ne"
        language_probability = 0.97
        duration = 1.5

    class FakeModel:
        def __init__(self, model_name: str, *, device: str, compute_type: str) -> None:
            if fail_init:
                raise RuntimeError("model load failed")
            created.append((model_name, device, compute_type))

        def transcribe(self, path: str, **kwargs: Any) -> tuple[list[FakeSegment], object]:
            transcribe_calls.append({"path": path, **kwargs})
            assert Path(path).exists()
            if fail_transcribe:
                raise RuntimeError("decode failed")
            segments = [
                FakeSegment(" मेरो नाम राम हो "),
                FakeSegment("mero account ko balance kati cha "),
            ]
            info = object() if minimal_info else FakeInfo()
            return segments, info

    if missing_model_cls:
        return SimpleNamespace(OtherThing=object)
    return SimpleNamespace(WhisperModel=FakeModel)


def test_transcribe_success_cache_prompt_and_temp_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[tuple[str, str, str]] = []
    calls: list[dict[str, Any]] = []
    fake_module = _fake_whisper_module(created=created, transcribe_calls=calls)
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: fake_module)
    monkeypatch.delenv("NEPGLISH_WHISPER_MODEL", raising=False)
    monkeypatch.delenv("NEPGLISH_WHISPER_DEVICE", raising=False)
    monkeypatch.delenv("NEPGLISH_WHISPER_COMPUTE_TYPE", raising=False)

    result = transcribe_audio(b"webm-bytes", content_type="audio/webm;codecs=opus")
    assert result["available"] is True
    assert result["status"] == "ok"
    assert result["backend"] == "faster-whisper"
    assert result["model"] == "small"
    assert result["reason"] is None
    assert result["text"] == "मेरो नाम राम हो mero account ko balance kati cha"
    assert result["language"] == "ne"
    assert result["language_probability"] == pytest.approx(0.97)
    assert result["duration"] == pytest.approx(1.5)
    assert result["initial_prompt"] == WHISPER_INITIAL_PROMPT
    assert created == [("small", "cpu", "int8")]
    assert len(calls) == 1
    call = calls[0]
    assert call["language"] == "ne"
    assert call["initial_prompt"] == WHISPER_INITIAL_PROMPT
    assert call["beam_size"] == 5
    assert call["temperature"] == 0.0
    assert call["condition_on_previous_text"] is False
    assert call["vad_filter"] is True
    assert call["path"].endswith(".webm")
    assert not Path(call["path"]).exists()  # temp file cleaned up

    # Second call reuses the cached model and picks the WAV temp suffix.
    second = transcribe_audio(b"wav-bytes", content_type="audio/wav", model_name="small")
    assert second["status"] == "ok"
    assert created == [("small", "cpu", "int8")]
    assert len(calls) == 2
    assert calls[1]["path"].endswith(".wav")
    assert not Path(calls[1]["path"]).exists()


def test_transcribe_minimal_info_fields_and_model_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[tuple[str, str, str]] = []
    calls: list[dict[str, Any]] = []
    fake_module = _fake_whisper_module(
        created=created, transcribe_calls=calls, minimal_info=True
    )
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: fake_module)
    monkeypatch.setenv("NEPGLISH_WHISPER_DEVICE", "cuda")
    monkeypatch.setenv("NEPGLISH_WHISPER_COMPUTE_TYPE", "float16")
    result = transcribe_audio(b"wav", content_type="audio/wav", model_name="medium")
    assert result["status"] == "ok"
    assert result["model"] == "medium"
    assert result["language"] is None
    assert result["language_probability"] is None
    assert result["duration"] is None
    assert created == [("medium", "cuda", "float16")]


def test_transcribe_import_error_and_missing_whisper_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)

    def raise_import(_name: str) -> object:
        raise ImportError("broken optional package")

    monkeypatch.setattr(transcribe.importlib, "import_module", raise_import)
    result = transcribe_audio(b"audio")
    assert result["available"] is False
    assert result["status"] == "unavailable"
    assert "could not be imported" in result["reason"]
    assert result["text"] is None

    fake_module = SimpleNamespace(OtherThing=object)
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: fake_module)
    missing = transcribe_audio(b"audio")
    assert missing["available"] is False
    assert missing["status"] == "unavailable"
    assert "WhisperModel is missing" in missing["reason"]


def test_transcribe_model_load_and_decode_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[tuple[str, str, str]] = []
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)

    failing_init = _fake_whisper_module(
        created=created, transcribe_calls=calls, fail_init=True
    )
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: failing_init)
    result = transcribe_audio(b"audio", content_type="audio/ogg")
    assert result["available"] is True
    assert result["status"] == "error"
    assert "model load failed" in result["reason"]
    assert result["text"] is None
    assert created == []  # failed init was not cached

    decode_created: list[tuple[str, str, str]] = []
    decode_calls: list[dict[str, Any]] = []
    failing_decode = _fake_whisper_module(
        created=decode_created,
        transcribe_calls=decode_calls,
        fail_transcribe=True,
    )
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: failing_decode)
    decode_result = transcribe_audio(b"audio", model_name="tiny")
    assert decode_result["status"] == "error"
    assert "decode failed" in decode_result["reason"]
    assert decode_created == [("tiny", "cpu", "int8")]
    assert all(not Path(call["path"]).exists() for call in decode_calls)


def test_constants_and_module_contract() -> None:
    assert MAX_AUDIO_BYTES == 25 * 1024 * 1024
    assert "Nepali-English code-mixed" in WHISPER_INITIAL_PROMPT
    assert "mero account ko balance kati cha" in WHISPER_INITIAL_PROMPT
    assert transcribe.WHISPER_BACKEND == "faster-whisper"
