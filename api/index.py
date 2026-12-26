"""Vercel serverless entry point for the hosted Nepglish editor.

Exposes the same FastAPI app that ``scripts/ui_demo.py`` serves locally:
``/api/health``, ``/api/options``, ``/api/inspect``, ``/api/transcribe``,
``/api/real53`` and ``/api/real53/{row_id}``.

The static landing page and the editor page live in ``site/`` (served by
Vercel's static CDN); this function only answers ``/api/*``.
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nepglish_norm.ui_app import app  # noqa: E402,F401
