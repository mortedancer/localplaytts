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

# --- HARD GUARD: no live Runpod call from tests, ever ------------------------------------------
# Clear every RUNPOD_* / endpoint variable, force the offline mode (mock transport, localhost
# api_base) and block *.runpod.ai|io in this process for any HTTP client. A test that even
# tried fails (see _no_runpod_calls).
import os  # noqa: E402

for _k in list(os.environ):
    if _k.startswith("RUNPOD_") or _k.startswith("LOCALPLAYTTS_RUNPOD_"):
        del os.environ[_k]
os.environ["LOCALPLAYTTS_RUNPOD_OFFLINE"] = "1"
os.environ["LOCALPLAYTTS_RUNPOD_TRANSPORT"] = "mock"
# pc-run-fixes-9: the same for xAI — mock transport by default, *.x.ai blocked for any client,
# a test that tried fails (see _no_runpod_calls).
os.environ["LOCALPLAYTTS_XAI_OFFLINE"] = "1"
os.environ["LOCALPLAYTTS_XAI_TRANSPORT"] = "mock"

from localplaytts.tts import runpod_guard  # noqa: E402

runpod_guard.install_socket_guard()

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport


@pytest.fixture(autouse=True)
def _no_runpod_calls(request):
    before = len(runpod_guard.attempts)
    xbefore = len(runpod_guard.xai_attempts)
    assert os.environ.get("LOCALPLAYTTS_XAI_OFFLINE") == "1"
    yield
    new = runpod_guard.attempts[before:]
    if new and not request.node.get_closest_marker("runpod_guard_probe"):
        pytest.fail("outbound Runpod call attempted from a test: %s" % ", ".join(new[:3]))
    del runpod_guard.attempts[before:]
    xnew = runpod_guard.xai_attempts[xbefore:]
    if xnew and not request.node.get_closest_marker("runpod_guard_probe"):
        pytest.fail("outbound xAI call attempted from a test: %s" % ", ".join(xnew[:3]))
    del runpod_guard.xai_attempts[xbefore:]


def pytest_configure(config):
    config.addinivalue_line("markers", "runpod_guard_probe: the test triggers the Runpod guard on purpose")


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


def api_detail(resp):
    """User-facing error message, whether FastAPI `detail` is a string or `{code,message}`."""
    body = resp.json() if hasattr(resp, "json") else resp
    if not isinstance(body, dict):
        return "" if body is None else str(body)
    detail = body.get("detail")
    if isinstance(detail, dict):
        return str(detail.get("message") or "")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        return " ".join(
            (item.get("msg") if isinstance(item, dict) else str(item)) for item in detail
        )
    return "" if detail is None else str(detail)


def api_code(resp):
    body = resp.json() if hasattr(resp, "json") else resp
    if not isinstance(body, dict):
        return None
    detail = body.get("detail")
    if isinstance(detail, dict):
        return detail.get("code")
    return body.get("code")


RU_HEADERS = {"X-UI-Locale": "ru"}
