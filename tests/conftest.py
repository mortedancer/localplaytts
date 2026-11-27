from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Allow running pytest without installing the package.
ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def _default_xai_handler(url, headers, json_body):
    user = json_body["messages"][-1]["content"]
    # Echo a trivial JSON so accept/diff has a parseable body.
    return {
        "id": "mock",
        "choices": [{"message": {"role": "assistant", "content": "{\"lines\": []}"}}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
    }


@pytest.fixture
def xai_transport():
    return MockTransport(_default_xai_handler)


@pytest.fixture
def app(data_dir, xai_transport):
    return create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock", "xai_confirm_threshold_usd": 0.05},
        xai_transport=xai_transport,
        tts_backend=MockTTS(),
    )


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c
