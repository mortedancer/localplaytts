#!/usr/bin/env python3
"""LocalPlayTTS process manager (start/stop/status/deploy/doctor).

Thin launcher: prefers the project .venv, but can run from any Python 3.10+.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from localplaytts.ops.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
