"""Shared pytest fixtures for the nepglish_norm test suite."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

MISSING_LOCAL_MODEL = str(
    Path(tempfile.gettempdir()) / "nepglish_nllb_no_model_configured_for_tests"
)


@pytest.fixture(autouse=True)
def _offline_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests deterministic/offline unless a test explicitly enables a local model."""
    for key in (
        "TRANSLATE_API_BASE",
        "TRANSLATE_API_KEY",
        "TRANSLATE_MODEL",
        "TRANSLATE_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NEPGLISH_NLLB_MODEL_DIR", MISSING_LOCAL_MODEL)
