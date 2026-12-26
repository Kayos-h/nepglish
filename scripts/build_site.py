"""Copy the self-contained editor HTML into ``site/app/index.html``.

The landing page lives in ``site/``; the editor is the same single-file UI
served by the FastAPI app (``nepglish_norm/data/ui_demo.html``). Run this
after editing the editor HTML, before deploying the static site.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    src = ROOT / "nepglish_norm" / "data" / "ui_demo.html"
    dst = ROOT / "site" / "app" / "index.html"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"copied {src.relative_to(ROOT)} -> {dst.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
