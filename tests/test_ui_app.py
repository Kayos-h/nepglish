"""Tests for nepglish_norm.ui_app (FastAPI local UI backend) and scripts/ui_demo.py."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nepglish_norm import translate, ui_app
from nepglish_norm.ui_app import create_app
from scripts import ui_demo

ROOT = Path(__file__).resolve().parent.parent
REAL_FIXTURE = ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl"
REAL_METADATA = ROOT / "tests" / "fixtures" / "heldout_real_v3.metadata.json"


def _copy_real_fixture(tmp_path: Path) -> tuple[Path, Path]:
    fixture = tmp_path / "heldout_real_v3.jsonl"
    metadata = tmp_path / "heldout_real_v3.metadata.json"
    shutil.copy(REAL_FIXTURE, fixture)
    shutil.copy(REAL_METADATA, metadata)
    return fixture, metadata


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    fixture, _metadata = _copy_real_fixture(tmp_path)
    return TestClient(create_app(real53_path=fixture))


def test_index_serves_self_contained_ui(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    for expected in (
        "nepglish_norm",
        "Playground",
        "Real53 Reviewer",
        "Token inspector",
        "v4 default (surface_lexicon on)",
        "v4 without surface_lexicon",
        "seed legacy",
        "corpus v3 legacy",
        "corpus_context",
        "Confidence threshold",
        "Save &amp; Next",
        "Output 1",
        "Normalized Nepali + English",
        "Output 2",
        "Pure English",
        "deterministic gloss",
        "englishModeBadge",
        "glossBadge",
        "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English",
        "copyOutput1",
        "copyOutput2",
        "micButton",
        "micModeBadge",
        "speechLang",
        "ne-NP",
        "en-IN",
        "en-US",
        "localWhisperToggle",
        "Local Whisper",
        "Start mic",
        "pip install faster-whisper",
        (
            "Web Speech API requires Google cloud access (blocked in Brave/some "
            "VPNs/shields). Try Chrome/Edge with shields off, or use Local Whisper."
        ),
    ):
        assert expected in html
    assert 'src="http' not in html
    assert 'href="http' not in html
    assert "cdn." not in html


def test_health_and_options(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "version": "0.4.0"}

    options = client.get("/api/options")
    assert options.status_code == 200
    payload = options.json()
    assert payload["package_version"] == "0.4.0"
    assert [engine["id"] for engine in payload["engines"]] == [
        "v4_default",
        "v4_no_surface",
        "seed_legacy",
        "corpus_v3_legacy",
    ]
    assert [mode["label"] for mode in payload["modes"]] == [
        "Standard",
        "--speech-mode pre_tts",
        "--speech-mode post_asr",
    ]
    assert len(payload["presets"]) == 5
    assert payload["real53"] == {
        "available": True,
        "metadata_available": True,
        "file": "heldout_real_v3.jsonl",
    }
    whisper = payload["local_whisper"]
    assert whisper["backend"] == "faster-whisper"
    assert whisper["status"] in {"available", "unavailable"}
    assert "initial_prompt" in whisper
    assert "Nepali-English code-mixed" in whisper["initial_prompt"]
    assert payload["translation"] == {
        "configured": False,
        "mode": "gloss",
        "backend": "deterministic_lexicon_v1",
        "model": None,
        "fallback_badge": (
            "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English"
        ),
        "system_prompt": (
            "Translate the following Nepali and English code-mixed text into clear, "
            "natural English. Preserve technical English terms and proper nouns "
            "accurately. Output only the English translation."
        ),
    }


def test_inspect_route_standard_and_speech(client: TestClient) -> None:
    required_text = (
        "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle"
    )
    response = client.post(
        "/api/inspect",
        json={
            "text": required_text,
            "mode": "standard",
            "pvd_choice": "v4_default",
            "confidence_threshold": 0.7,
            "context_disambiguate": False,
            "corpus_context": False,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["output"] == (
        "भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle"
    )
    assert "पानी को bottle" in data["output"]
    assert data["english_output"] == {
        "text": "what did brother say? how much is my account's balance. bottle of water",
        "unmapped": [],
        "unmapped_count": 0,
        "translated_words": 10,
        "english_words": 3,
        "backend": "deterministic_lexicon_v1",
        "mode": "gloss",
        "status": "gloss_no_config",
        "model": None,
        "badge": "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English",
        "reason": None,
    }
    assert "bottle of water" in data["english_output"]["text"]
    assert "pani of bottle" not in data["english_output"]["text"]
    assert "water of bottle" not in data["english_output"]["text"]
    assert data["mode"] == "standard"
    assert data["engine"]["choice"] == "v4_default"
    assert data["stats"] == {"tokens": 15, "replaced": 10, "unresolved": 0}
    assert data["counts"]["resolved_surface"] == 9
    assert data["counts"]["context"] == 1
    assert data["counts"]["english"] == 3
    assert data["counts"]["unresolved_below"] == 0
    pani = next(token for token in data["tokens"] if token["input"].lower() == "pani")
    assert pani["rule"] == "context"
    assert pani["category"] == "context"
    assert pani["status"] == "Context-disambiguated (water cue)"
    assert pani["chosen"] == "पानी"
    assert pani["output"] == "पानी"
    assert {candidate["word"] for candidate in pani["candidates"]} >= {"पनि", "पानी"}
    assert "water-context cue" in pani["reason"]
    assert data["unresolved"] == []

    speech = client.post(
        "/api/inspect",
        json={
            "text": "aaja 10:30 baje meeting cha, mero balance ₹250 cha 😊",
            "mode": "pre_tts",
            "pvd_choice": "v4_default",
            "confidence_threshold": 0.7,
            "context_disambiguate": False,
            "corpus_context": False,
        },
    )
    assert speech.status_code == 200
    speech_data = speech.json()
    assert speech_data["output"] == (
        "आज १० बजे ३० मिनेट meeting छ, मेरो balance रुपैयाँ २५० छ"
    )
    assert speech_data["speech_transformed"] is True
    assert len(speech_data["notes"]) == 2
    assert speech_data["english_output"]["text"] == (
        "meeting is today 10:30, my balance is rupees 250"
    )
    assert speech_data["english_output"]["unmapped"] == []

    context = client.post(
        "/api/inspect",
        json={
            "text": "pani ko bottle",
            "mode": "standard",
            "pvd_choice": "v4_default",
            "confidence_threshold": 0.7,
            "context_disambiguate": False,
            "corpus_context": True,
        },
    )
    assert context.status_code == 200
    context_data = context.json()
    assert context_data["output"] == "पानी को bottle"
    assert context_data["tokens"][0]["rule"] == "corpus_context"

    defaults = client.post("/api/inspect", json={"text": "mero naam"})
    assert defaults.status_code == 200
    assert defaults.json()["output"] == "मेरो नाम"
    assert defaults.json()["engine"]["confidence_threshold"] == 0.7

    empty = client.post("/api/inspect", json={"text": ""})
    assert empty.status_code == 200
    assert empty.json()["tokens"] == []
    assert empty.json()["output"] == ""


def test_inspect_route_validation_errors(client: TestClient) -> None:
    assert client.post("/api/inspect", json={"text": "mero", "mode": "bogus"}).status_code == 422
    assert (
        client.post(
            "/api/inspect", json={"text": "mero", "pvd_choice": "nope"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/inspect", json={"text": "mero", "confidence_threshold": 0.49}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/inspect", json={"text": "mero", "confidence_threshold": 0.91}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/inspect",
            json={"text": "mero", "confidence_threshold": 0.5},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/inspect",
            json={"text": "mero", "confidence_threshold": 0.9},
        ).status_code
        == 200
    )


def test_inspect_route_maps_inspector_errors(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def raise_value_error(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise ValueError("synthetic bad request")

    monkeypatch.setattr(ui_app, "inspect_text", raise_value_error)
    response = client.post("/api/inspect", json={"text": "mero"})
    assert response.status_code == 400
    assert response.json()["detail"] == "synthetic bad request"

    def raise_file_error(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise FileNotFoundError("missing pvd")

    monkeypatch.setattr(ui_app, "inspect_text", raise_file_error)
    response = client.post("/api/inspect", json={"text": "mero"})
    assert response.status_code == 400
    assert response.json()["detail"] == "missing pvd"


def test_real53_routes_load_save_and_errors(client: TestClient, tmp_path: Path) -> None:
    fixture, metadata = _copy_real_fixture(tmp_path)
    response = client.get("/api/real53")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 53
    assert data["fixture_path"] == str(fixture)
    assert data["label_status"] == "assistant_drafted_pending_human_verification"
    first = data["rows"][0]
    assert len(first["model_output"]) > 0

    updated_expected = "नयाँ परीक्षण लेबल"
    saved = client.put(f"/api/real53/{first['row_id']}", json={"expected": updated_expected})
    assert saved.status_code == 200
    saved_data = saved.json()
    assert saved_data["saved"] is True
    assert saved_data["metadata_updated"] is True
    assert saved_data["row"]["row_id"] == first["row_id"]
    assert saved_data["row"]["expected"] == updated_expected
    assert saved_data["row"]["model_output"] == first["model_output"]
    after_bytes = fixture.read_bytes()
    assert saved_data["fixture_sha256"] == hashlib.sha256(after_bytes).hexdigest()
    assert saved_data["fixture_bytes"] == len(after_bytes)
    metadata_payload = json.loads(metadata.read_text(encoding="utf-8"))
    assert metadata_payload["fixture_sha256"] == saved_data["fixture_sha256"]
    assert metadata_payload["fixture_bytes"] == len(after_bytes)

    # Reload reflects the saved label and the exact-update is idempotent.
    reloaded = client.get("/api/real53").json()
    assert reloaded["rows"][0]["expected"] == updated_expected
    again = client.put(f"/api/real53/{first['row_id']}", json={"expected": updated_expected})
    assert again.status_code == 200

    assert client.put("/api/real53/unknown-row", json={"expected": "x"}).status_code == 404
    assert client.put(f"/api/real53/{first['row_id']}", json={"expected": "   "}).status_code == 422
    assert client.put(f"/api/real53/{first['row_id']}", json={"expected": ""}).status_code == 422
    assert client.put(f"/api/real53/{first['row_id']}", json={}).status_code == 422


def test_real53_route_errors_for_non_labeled_row_and_bad_fixture(tmp_path: Path) -> None:
    fixture = tmp_path / "tiny.jsonl"
    rows = [
        {
            "input": "मेरो नाम",
            "expected": "मेरो नाम",
            "category": "real_devanagari",
            "row_id": "dev1",
        },
        {
            "input": "mero naam",
            "expected": "मेरो नाम",
            "category": "real_latin",
            "row_id": "lat1",
        },
    ]
    fixture.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    client = TestClient(create_app(real53_path=fixture))
    loaded = client.get("/api/real53")
    assert loaded.status_code == 200
    assert loaded.json()["total"] == 1
    assert loaded.json()["rows"][0]["row_id"] == "lat1"
    non_labeled = client.put("/api/real53/dev1", json={"expected": "x"})
    assert non_labeled.status_code == 400
    assert "not in the Real53" in non_labeled.json()["detail"]

    missing = TestClient(create_app(real53_path=tmp_path / "missing.jsonl"))
    missing_get = missing.get("/api/real53")
    assert missing_get.status_code == 503
    assert "Real53 fixture not found" in missing_get.json()["detail"]
    missing_put = missing.put("/api/real53/lat1", json={"expected": "x"})
    assert missing_put.status_code == 503

    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("{not json}\n", encoding="utf-8")
    bad = TestClient(create_app(real53_path=malformed))
    malformed_response = bad.get("/api/real53")
    assert malformed_response.status_code == 500
    assert "invalid JSON" in malformed_response.json()["detail"]

    options = bad.get("/api/options")
    assert options.status_code == 200
    assert options.json()["real53"]["available"] is True
    assert options.json()["real53"]["metadata_available"] is False


def test_options_reports_missing_fixture(tmp_path: Path) -> None:
    client = TestClient(create_app(real53_path=tmp_path / "missing.jsonl"))
    options = client.get("/api/options")
    assert options.status_code == 200
    assert options.json()["real53"] == {
        "available": False,
        "metadata_available": False,
        "file": "missing.jsonl",
    }


def test_ui_demo_parser_and_main_without_starting_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    parser = ui_demo._build_parser()
    defaults = parser.parse_args([])
    assert defaults.host == "127.0.0.1"
    assert defaults.port == 8000
    assert defaults.fixture is None

    fixture = tmp_path / "heldout_real_v3.jsonl"
    args = parser.parse_args(["--host", "127.0.0.1", "--port", "8010", "--fixture", str(fixture)])
    assert args.host == "127.0.0.1"
    assert args.port == 8010
    assert args.fixture == fixture

    captured: dict[str, object] = {}

    def fake_create_app(*, real53_path: Path | None = None) -> str:
        captured["real53_path"] = real53_path
        return "fake-app"

    def fake_run(app: object, *, host: str, port: int, log_level: str) -> None:
        captured["app"] = app
        captured["host"] = host
        captured["port"] = port
        captured["log_level"] = log_level

    monkeypatch.setattr(ui_demo, "create_app", fake_create_app)
    monkeypatch.setattr(ui_demo.uvicorn, "run", fake_run)
    exit_code = ui_demo.main(["--port", "8123", "--fixture", str(fixture)])
    assert exit_code == 0
    assert captured == {
        "real53_path": fixture,
        "app": "fake-app",
        "host": "127.0.0.1",
        "port": 8123,
        "log_level": "info",
    }

    exit_code_default = ui_demo.main([])
    assert exit_code_default == 0
    assert captured["real53_path"] is None


def test_inspect_route_colloquial_sentence_and_fixed_ko_reorder(client: TestClient) -> None:
    text = (
        "mero account ko paisa ka gayo , maile transaction gareko tiye "
        "usko khata mani ako xaina mero bata gai sakyo"
    )
    response = client.post("/api/inspect", json={"text": text})
    assert response.status_code == 200
    data = response.json()
    assert data["output"] == (
        "मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ "
        "उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो"
    )
    assert "कहाँ गयो" in data["output"]
    assert "गरेको थिएँ" in data["output"]
    assert "खाता मा नि" in data["output"]
    assert "गइसक्यो" in data["output"]
    assert data["unresolved"] == []
    english = data["english_output"]
    assert "account's went money's" not in english["text"]
    assert "my account's money" in english["text"]
    assert english["mode"] == "gloss"
    assert english["status"] == "gloss_no_config"
    assert english["badge"] == (
        "Deterministic gloss mode — configure TRANSLATE_API_KEY for natural English"
    )


def test_inspect_route_uses_natural_translation_when_api_configured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRANSLATE_API_BASE", "https://api.example.test/v1")
    monkeypatch.setenv("TRANSLATE_API_KEY", "test-secret")
    monkeypatch.setenv("TRANSLATE_MODEL", "test-model")
    captured: dict[str, object] = {}

    class FakeResponse:
        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    "Bhai, what did you say? How much is my account "
                                    "balance? Bottle of water."
                                )
                            }
                        }
                    ]
                }
            ).encode("utf-8")

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *_exc: object) -> bool:
            return False

    def fake_urlopen(request: object, timeout: float) -> FakeResponse:
        captured["url"] = getattr(request, "full_url", None)
        captured["timeout"] = timeout
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr(translate, "urlopen", fake_urlopen)
    text = "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle"
    response = client.post("/api/inspect", json={"text": text})
    assert response.status_code == 200
    data = response.json()
    assert data["output"] == (
        "भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle"
    )
    english = data["english_output"]
    assert english["text"] == (
        "Bhai, what did you say? How much is my account balance? Bottle of water."
    )
    assert english["mode"] == "natural"
    assert english["backend"] == "openai_compatible"
    assert english["status"] == "ok"
    assert english["model"] == "test-model"
    assert english["badge"] is None
    assert english["reason"] is None
    assert english["unmapped"] == []
    assert captured["url"] == "https://api.example.test/v1/chat/completions"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "test-model"
    assert payload["messages"][0]["content"] == translate.TRANSLATION_SYSTEM_PROMPT
    assert payload["messages"][1]["content"] == data["output"]


def test_transcribe_route_fallback_when_whisper_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unavailable = {
        "available": False,
        "status": "unavailable",
        "backend": "faster-whisper",
        "model": "small",
        "reason": "faster-whisper is not installed; Local Whisper mode is disabled.",
        "text": None,
        "initial_prompt": "Nepali-English code-mixed speech.",
    }
    monkeypatch.setattr(ui_app, "whisper_status", lambda: unavailable)

    response = client.post(
        "/api/transcribe",
        content=b"fake-webm-audio",
        headers={"content-type": "audio/webm;codecs=opus"},
    )
    assert response.status_code == 200
    assert response.json() == unavailable

    empty = client.post("/api/transcribe", content=b"")
    assert empty.status_code == 200
    assert empty.json() == unavailable

    options = client.get("/api/options")
    assert options.status_code == 200
    assert options.json()["local_whisper"] == unavailable


def test_transcribe_route_available_paths_and_errors(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    available = {
        "available": True,
        "status": "available",
        "backend": "faster-whisper",
        "model": "small",
        "reason": None,
        "text": None,
        "initial_prompt": "Nepali-English code-mixed speech.",
    }
    monkeypatch.setattr(ui_app, "whisper_status", lambda: available)
    calls: list[dict[str, object]] = []

    def fake_transcribe_audio(
        audio_bytes: bytes, *, content_type: str | None = None
    ) -> dict[str, object]:
        calls.append({"size": len(audio_bytes), "content_type": content_type})
        return {
            "available": True,
            "status": "ok",
            "backend": "faster-whisper",
            "model": "small",
            "reason": None,
            "text": "mero naam ram ho",
            "language": "ne",
            "language_probability": 0.95,
            "duration": 1.2,
            "initial_prompt": "Nepali-English code-mixed speech.",
        }

    monkeypatch.setattr(ui_app, "transcribe_audio", fake_transcribe_audio)
    ok = client.post(
        "/api/transcribe",
        content=b"abcd",
        headers={"content-type": "audio/wav"},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "ok"
    assert ok.json()["text"] == "mero naam ram ho"
    assert calls == [{"size": 4, "content_type": "audio/wav"}]

    monkeypatch.setattr(ui_app, "MAX_AUDIO_BYTES", 3)
    too_large = client.post(
        "/api/transcribe", content=b"abcd", headers={"content-type": "audio/webm"}
    )
    assert too_large.status_code == 413
    assert "exceeds 3 bytes" in too_large.json()["detail"]
    monkeypatch.setattr(ui_app, "MAX_AUDIO_BYTES", 25 * 1024 * 1024)

    empty = client.post("/api/transcribe", content=b"")
    assert empty.status_code == 400
    assert empty.json()["detail"] == "empty audio body"

    def raise_value_error(
        _audio: bytes, *, content_type: str | None = None
    ) -> dict[str, object]:
        raise ValueError("empty audio body from helper")

    monkeypatch.setattr(ui_app, "transcribe_audio", raise_value_error)
    bad = client.post("/api/transcribe", content=b"abc")
    assert bad.status_code == 400
    assert bad.json()["detail"] == "empty audio body from helper"
