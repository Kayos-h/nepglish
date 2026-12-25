"""Launch the local ``nepglish_norm`` v0.4.0 playground UI (FastAPI + HTML/JS).

Usage::

    python scripts/ui_demo.py
    python scripts/ui_demo.py --port 8010
    python scripts/ui_demo.py --host 127.0.0.1 --fixture tests/fixtures/heldout_real_v3.jsonl

Then open http://127.0.0.1:8000 in a browser. The server binds to localhost
only by default and has no external CDN or Node/npm build step. Output 2 uses
the offline local fine-tuned NLLB model in ``models/nllb-ne-en-ft/`` when its
weights are present (no API key/cloud calls), falling back to the deterministic
``to_english`` gloss mapper otherwise. Output 1 includes the toggleable
deterministic ED-1 typo recovery layer (D41), and Local Whisper upload
diagnostics/recording safeguards are reported in the mic status line.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from nepglish_norm.ui_app import create_app  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="ui_demo.py",
        description="Run the local nepglish_norm playground and Real53 reviewer UI.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="bind address (default: 127.0.0.1, localhost only)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="TCP port (default: 8000)",
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=None,
        help=(
            "path to heldout_real_v3.jsonl for the Real53 Reviewer "
            "(default: tests/fixtures/heldout_real_v3.jsonl in this checkout)"
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse args and serve the FastAPI app with uvicorn."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    fixture: Path | None = args.fixture if isinstance(args.fixture, Path) else None
    app = create_app(real53_path=fixture)
    uvicorn.run(app, host=str(args.host), port=int(args.port), log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
