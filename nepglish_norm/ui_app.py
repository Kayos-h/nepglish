"""FastAPI local demo backend for the ``nepglish_norm`` v0.4.0 playground.

Run locally with::

    python scripts/ui_demo.py
    # or: uvicorn nepglish_norm.ui_app:app --host 127.0.0.1 --port 8000

Endpoints:
    GET  /                    self-contained HTML/CSS/JS page
    GET  /api/health          liveness/version
    GET  /api/options         UI metadata (engines, modes, presets, defaults)
    POST /api/inspect         normalize + per-token provenance
    GET  /api/real53          load the 53 labeled real rows + v4 outputs
    PUT  /api/real53/{row_id} save one edited draft expected label
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import nepglish_norm
from nepglish_norm.inspector import build_options, inspect_text
from nepglish_norm.normalize import CONFIDENCE_THRESHOLD
from nepglish_norm.real53_review import (
    DEFAULT_REAL53_PATH,
    load_real53_rows,
    metadata_path_for,
    save_real53_label,
)
from nepglish_norm.transcribe import (
    MAX_AUDIO_BYTES,
    transcribe_audio,
    whisper_status,
)
from nepglish_norm.translate import translation_status

UiMode = Literal["standard", "pre_tts", "post_asr"]
UiPvdChoice = Literal["v4_default", "v4_no_surface", "seed_legacy", "corpus_v3_legacy"]


class InspectRequest(BaseModel):
    """Request body for POST /api/inspect."""

    text: str = Field(default="", max_length=100_000)
    mode: UiMode = "standard"
    pvd_choice: UiPvdChoice = "v4_default"
    confidence_threshold: float = Field(
        default=CONFIDENCE_THRESHOLD, ge=0.50, le=0.90
    )
    context_disambiguate: bool = False
    corpus_context: bool = False


class ExpectedUpdate(BaseModel):
    """Request body for PUT /api/real53/{row_id}."""

    expected: str = Field(min_length=1, max_length=20_000)


def _load_ui_html() -> str:
    """Read the self-contained HTML page from package data."""
    resource = resources.files("nepglish_norm").joinpath("data").joinpath("ui_demo.html")
    return resource.read_text(encoding="utf-8")


def create_app(*, real53_path: Path | None = None) -> FastAPI:
    """Build the FastAPI app; ``real53_path`` allows tests to use a temp fixture."""
    fixture_path = real53_path if real53_path is not None else DEFAULT_REAL53_PATH
    app = FastAPI(
        title="nepglish_norm Playground",
        version=nepglish_norm.__version__,
        description="Local interactive playground and token inspector for nepglish_norm.",
    )

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        """Serve the self-contained single-page UI."""
        return HTMLResponse(_load_ui_html())

    @app.get("/api/health")
    def health() -> dict[str, str]:
        """Return basic liveness and version metadata."""
        return {"status": "ok", "version": nepglish_norm.__version__}

    @app.get("/api/options")
    def options() -> dict[str, Any]:
        """Return UI options (engines, modes, presets, defaults, fixture status)."""
        payload = build_options()
        payload["real53"] = {
            "available": fixture_path.exists(),
            "metadata_available": metadata_path_for(fixture_path).exists(),
            "file": fixture_path.name,
        }
        payload["local_whisper"] = whisper_status()
        payload["translation"] = translation_status()
        return payload

    @app.post("/api/inspect")
    def inspect(request: InspectRequest) -> dict[str, Any]:
        """Normalize text and return output plus per-token provenance."""
        try:
            return inspect_text(
                request.text,
                mode=request.mode,
                pvd_choice=request.pvd_choice,
                confidence_threshold=request.confidence_threshold,
                context_disambiguate=request.context_disambiguate,
                corpus_context=request.corpus_context,
            )
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/transcribe")
    async def transcribe(request: Request) -> dict[str, Any]:
        """Transcribe recorded audio with optional local faster-whisper.

        If faster-whisper is not installed, returns HTTP 200 with a clear
        ``available: false`` JSON status so the UI can gracefully keep Browser
        Web Speech mode active. When available, reads raw audio bytes
        (WebM/Opus or WAV) up to ``MAX_AUDIO_BYTES``.
        """
        status = whisper_status()
        if not status["available"]:
            return status
        audio = await request.body()
        if len(audio) > MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"audio upload exceeds {MAX_AUDIO_BYTES} bytes",
            )
        if not audio:
            raise HTTPException(status_code=400, detail="empty audio body")
        try:
            return transcribe_audio(
                audio, content_type=request.headers.get("content-type")
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/real53")
    def get_real53() -> dict[str, Any]:
        """Load the 53 labeled real Latin/mixed rows with v4 default outputs."""
        try:
            return load_real53_rows(fixture_path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.put("/api/real53/{row_id}")
    def put_real53(row_id: str, payload: ExpectedUpdate) -> dict[str, Any]:
        """Save one edited draft expected label back to the Real53 fixture."""
        if not payload.expected.strip():
            raise HTTPException(
                status_code=422, detail="expected label must not be empty or whitespace"
            )
        try:
            return save_real53_label(fixture_path, row_id, payload.expected)
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail=f"Unknown Real53 row_id: {row_id}"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return app


app = create_app()
