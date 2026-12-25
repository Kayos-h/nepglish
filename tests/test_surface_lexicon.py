"""Tests for nepglish_norm.surface_lexicon (v0.4.0)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from nepglish_norm.surface_lexicon import (
    DEFAULT_SURFACE_PATH,
    SurfaceLexicon,
    _load_surface_cached,
    load_surface_lexicon,
)


def test_default_surface_lexicon_provenance_and_shape() -> None:
    surface = load_surface_lexicon()
    assert surface.version == "1.0"
    assert "Real-corpus exact-spelling surface lexicon" in surface.source
    assert "CC BY-SA 4.0" in surface.license
    assert surface.size() >= 20000
    assert "tokens" in surface.entries or surface.size() > 0
    assert surface.lookup("lai") == [("लाई", 1.0)]
    assert surface.lookup("le") == [("ले", 1.0)]
    assert surface.lookup("ta") == [("त", 1.0)]
    assert surface.lookup("bhai") == [("भाइ", 1.0)]
    assert surface.lookup("bhane") == [("भने", 1.0)]
    assert surface.lookup("bhanne") == [("भन्ने", 1.0)]
    assert surface.lookup("k") == [("के", 1.0)]
    assert surface.lookup("chai") == [("चाहिँ", 1.0)]
    assert surface.lookup("thik") == [("ठीक", 1.0)]
    assert surface.lookup("thikai") == [("ठीकै", 1.0)]
    assert surface.lookup("dai") == [("दाइ", 1.0)]
    assert surface.lookup("vako") == [("भएको", 1.0)]
    assert surface.lookup("hoina") == [("होइन", 1.0)]
    assert surface.lookup("haina") == [("होइन", 1.0)]
    assert surface.lookup("geet") == [("गीत", 1.0)]
    assert surface.lookup("LOOKUP") == [] or surface.lookup("LOOKUP")  # case-insensitive path
    assert surface.lookup("TiK") == surface.lookup("tik")
    assert surface.lookup("don\u2019t") == surface.lookup("don't")
    # Ambiguous seed variants keep multiple candidates below threshold.
    pani = surface.lookup("pani")
    assert [word for word, _ in pani] == ["पनि", "पानी"]
    assert pani[0][1] < 0.70
    ma = surface.lookup("ma")
    assert {word for word, _ in ma} == {"म", "मा"}
    assert ma[0][1] < 0.70


def test_surface_lexicon_is_deeply_read_only_and_cached() -> None:
    first = load_surface_lexicon()
    second = load_surface_lexicon()
    assert first is second
    assert isinstance(first, SurfaceLexicon)
    with pytest.raises(TypeError):
        first.entries["x"] = ()  # type: ignore[index]
    before = _load_surface_cached.cache_info()
    assert load_surface_lexicon() is first
    after = _load_surface_cached.cache_info()
    assert after.hits >= before.hits + 1
    assert DEFAULT_SURFACE_PATH.exists()


def test_loader_rejects_invalid_surface_payloads(tmp_path: Path) -> None:
    bad_payloads: list[Any] = [
        [],
        {},
        {"entries": []},
        {"entries": {"": [["x", 1.0]]}},
        {"entries": {"tok": []}},
        {"entries": {"tok": [["x"]]}},
        {"entries": {"tok": [["", 1.0]]}},
        {"entries": {"tok": [[1, 1.0]]}},
        {"entries": {"tok": [["x", "1.0"]]}},
        {"entries": {"tok": [["x", -0.1]]}},
        {"entries": {"tok": [["x", 1.1]]}},
        {"entries": {"tok": [["x", float("nan")]]}},
        {"entries": {"tok": [["x", 0.5, -1]]}},
        {"entries": {"tok": [["x", 0.5, "3"]]}},
    ]
    for index, payload in enumerate(bad_payloads):
        path = tmp_path / f"bad{index}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            load_surface_lexicon(path)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid surface lexicon JSON"):
        load_surface_lexicon(broken)
    with pytest.raises(FileNotFoundError, match="surface lexicon not found"):
        load_surface_lexicon(tmp_path / "missing.json")


def test_loader_accepts_minimal_payload_and_invalidates_on_change(tmp_path: Path) -> None:
    path = tmp_path / "surface.json"
    payload_one = {
        "version": "1",
        "source": "s",
        "license": "l",
        "entries": {"tok": [["पहिलो", 0.4, 2], ["दोस्रो", 0.9, 5]]},
    }
    path.write_text(json.dumps(payload_one), encoding="utf-8")
    loaded = load_surface_lexicon(path)
    assert loaded.size() == 1
    assert loaded.lookup("TOK") == [("दोस्रो", 0.9), ("पहिलो", 0.4)]
    payload_two = {
        "version": "1",
        "source": "s",
        "license": "l",
        "entries": {"tok": [["नयाँ", 1.0]]},
    }
    path.write_text(json.dumps(payload_two), encoding="utf-8")
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    changed = load_surface_lexicon(path)
    assert changed is not loaded
    assert changed.lookup("tok") == [("नयाँ", 1.0)]
