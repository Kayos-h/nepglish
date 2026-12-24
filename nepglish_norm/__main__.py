"""Module entry point for ``python -m nepglish_norm``."""

from __future__ import annotations

import sys

from nepglish_norm.cli import main

if __name__ == "__main__":
    sys.exit(main())
