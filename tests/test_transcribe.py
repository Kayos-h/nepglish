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
    assert result["vad_filter"] is False
    assert result["language_mode"] == "auto"
    assert result["blob_bytes"] == len(b"webm-bytes")
    assert result["suffix"] == ".webm"
    assert result["decoder_error"] is None
    assert created == [("small", "cpu", "int8")]
    assert len(calls) == 1
    call = calls[0]
    assert call["language"] is None
    assert call["initial_prompt"] == WHISPER_INITIAL_PROMPT
    assert call["beam_size"] == 5
    assert call["temperature"] == 0.0
    assert call["condition_on_previous_text"] is False
    assert call["vad_filter"] is False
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
    assert result["blob_bytes"] == 3
    assert result["suffix"] == ".wav"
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
    assert result["error"] == "model_load_failed"
    assert "model load failed" in result["reason"]
    assert "blob_bytes=5" in result["reason"]
    assert "suffix=.ogg" in result["reason"]
    assert result["text"] is None
    assert result["blob_bytes"] == 5
    assert result["suffix"] == ".ogg"
    assert result["decoder_error"] is None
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
    assert decode_result["error"] == "decode_failed"
    assert "decode failed" in decode_result["reason"]
    assert "ffmpeg/decoder error" in decode_result["reason"]
    assert decode_result["blob_bytes"] == 5
    assert decode_result["suffix"] == ".webm"
    assert decode_result["decoder_error"] == "decode failed"
    assert decode_result["vad_filter"] is False
    assert decode_created == [("tiny", "cpu", "int8")]
    assert all(not Path(call["path"]).exists() for call in decode_calls)


def test_constants_and_module_contract() -> None:
    assert MAX_AUDIO_BYTES == 25 * 1024 * 1024
    assert transcribe.audio_suffix("audio/wav") == ".wav"
    status = whisper_status()
    assert status["vad_filter"] is False
    assert status["language_mode"] == "auto"
    assert "Nepali-English code-mixed" in WHISPER_INITIAL_PROMPT
    assert "mero account ko balance kati cha" in WHISPER_INITIAL_PROMPT
    assert transcribe.WHISPER_BACKEND == "faster-whisper"


def test_decode_audio_compat_fallback_and_empty_frames(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    resampler_calls: list[dict[str, Any]] = []
    open_calls: list[dict[str, Any]] = []

    class FakeData(bytes):
        dtype = "<i2"

    class FakeFrame:
        def to_ndarray(self) -> FakeData:
            return FakeData(b"\x00\x01\x00\x02")

    class FakeContainer:
        def __enter__(self) -> FakeContainer:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def decode(self, *, audio: int = 0) -> Any:
            assert audio == 0
            return iter([FakeFrame()])

    class EmptyContainer(FakeContainer):
        def decode(self, *, audio: int = 0) -> Any:
            assert audio == 0
            return iter([])

    successful_opens = 0

    def fake_open(path: str, mode: str = "r", **kwargs: Any) -> FakeContainer:
        nonlocal successful_opens
        assert path.endswith(".webm")
        assert mode == "r"
        open_calls.append(dict(kwargs))
        if "metadata_errors" in kwargs:
            raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
        successful_opens += 1
        return FakeContainer() if successful_opens == 1 else EmptyContainer()

    def make_resampler(**kwargs: Any) -> object:
        resampler_calls.append(kwargs)
        return object()

    fake_av = SimpleNamespace(
        open=fake_open,
        audio=SimpleNamespace(resampler=SimpleNamespace(AudioResampler=make_resampler)),
    )

    class FakeArray:
        def __init__(self, data: Any) -> None:
            self.data = bytes(data)
            self.dtype = ""

        def astype(self, dtype: Any) -> FakeArray:
            self.dtype = str(dtype)
            return self

        def __truediv__(self, value: float) -> tuple[bytes, str, float]:
            return (self.data, self.dtype, value)

    fake_np = SimpleNamespace(
        float32="float32",
        frombuffer=lambda buffer, dtype=None: FakeArray(buffer),
    )
    fake_fw_audio = SimpleNamespace(
        _ignore_invalid_frames=lambda frames: frames,
        _group_frames=lambda frames, num_samples: frames,
        _resample_frames=lambda frames, resampler: frames,
    )

    def fake_import(name: str) -> Any:
        return {
            "av": fake_av,
            "numpy": fake_np,
            "faster_whisper.audio": fake_fw_audio,
        }[name]

    monkeypatch.setattr(transcribe.importlib, "import_module", fake_import)
    path = tmp_path / "audio.webm"
    path.write_bytes(b"fake")
    waveform = transcribe._decode_audio_compat(path)
    assert waveform == (b"\x00\x01\x00\x02", "float32", 32768.0)
    assert open_calls == [{"metadata_errors": "ignore"}, {}]
    assert resampler_calls == [{"format": "s16", "layout": "mono", "rate": 16000}]

    # A second call hits the empty container branch and raises a clear error.
    with pytest.raises(ValueError, match="decoded audio contained no frames"):
        transcribe._decode_audio_compat(path)


def test_transcribe_retries_with_waveform_when_av_metadata_errors_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sources: list[object] = []
    kwargs_seen: list[dict[str, Any]] = []
    fake_waveform = object()

    class CompatModel:
        def __init__(self, model_name: str, *, device: str, compute_type: str) -> None:
            del model_name, device, compute_type

        def transcribe(self, audio: object, **kwargs: Any) -> tuple[list[object], object]:
            sources.append(audio)
            kwargs_seen.append(dict(kwargs))
            if isinstance(audio, str):
                raise TypeError(
                    "open() got an unexpected keyword argument 'metadata_errors'"
                )
            return [SimpleNamespace(text=" decoded via waveform ")], SimpleNamespace(
                language="en", language_probability=0.9, duration=1.0
            )

    fake_module = SimpleNamespace(WhisperModel=CompatModel)
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: fake_module)
    monkeypatch.setattr(
        transcribe, "_decode_audio_compat", lambda _path: fake_waveform
    )
    result = transcribe_audio(b"webm-bytes", content_type="audio/webm")
    assert result["status"] == "ok"
    assert result["text"] == "decoded via waveform"
    assert result["language"] == "en"
    assert len(sources) == 2
    assert isinstance(sources[0], str) and sources[0].endswith(".webm")
    assert not Path(str(sources[0])).exists()  # temp file still cleaned up
    assert sources[1] is fake_waveform
    assert kwargs_seen[0]["language"] is None
    assert kwargs_seen[0]["vad_filter"] is False
    assert kwargs_seen[1]["language"] is None
    assert kwargs_seen[1]["vad_filter"] is False


def test_transcribe_reraises_other_type_errors_without_compat_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BadModel:
        def __init__(self, model_name: str, *, device: str, compute_type: str) -> None:
            del model_name, device, compute_type

        def transcribe(self, audio: object, **kwargs: Any) -> tuple[list[object], object]:
            del audio, kwargs
            raise TypeError("some unrelated type error")

    fake_module = SimpleNamespace(WhisperModel=BadModel)
    monkeypatch.setattr(transcribe, "_faster_whisper_installed", lambda: True)
    monkeypatch.setattr(transcribe.importlib, "import_module", lambda _name: fake_module)
    result = transcribe_audio(b"audio", content_type="audio/ogg")
    assert result["status"] == "error"
    assert result["error"] == "decode_failed"
    assert result["decoder_error"] == "some unrelated type error"
    assert result["blob_bytes"] == 5
    assert result["suffix"] == ".ogg"
