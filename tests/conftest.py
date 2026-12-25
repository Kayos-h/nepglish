"""Shared pytest fixtures for the nepglish_norm test suite."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _clear_translate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests deterministic even if the developer has a translation API configured."""
    for key in (
        "TRANSLATE_API_BASE",
        "TRANSLATE_API_KEY",
        "TRANSLATE_MODEL",
        "TRANSLATE_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)
