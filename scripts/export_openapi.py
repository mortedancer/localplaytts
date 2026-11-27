#!/usr/bin/env python3
"""Write docs/openapi.json from the FastAPI app (no server, no GPU, temp data dir)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

from localplaytts.api.app import create_app  # noqa: E402
from localplaytts.tts.mock import MockTTS  # noqa: E402
from localplaytts.xai.transport import MockTransport  # noqa: E402


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="localplaytts-openapi-"))
    app = create_app(
        data_dir=tmp,
        settings_override={"tts_backend": "mock"},
        xai_transport=MockTransport(lambda u, h, b: {"choices": [], "usage": {}}),
        tts_backend=MockTTS(),
    )
    dest = ROOT / "docs" / "openapi.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(dest)


if __name__ == "__main__":
    main()
