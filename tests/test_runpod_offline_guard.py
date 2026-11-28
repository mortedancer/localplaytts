"""HARD GUARD: tests (and e2e servers / box runners, same env) can never reach Runpod.

conftest.py clears RUNPOD_*, sets LOCALPLAYTTS_RUNPOD_OFFLINE=1 and installs the socket guard;
these tests prove each layer. They trigger the guard on purpose (marker runpod_guard_probe)."""
from __future__ import annotations

import os
import socket
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts import runpod_guard
from localplaytts.tts.base import TTSRequest
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.runpod_fish import (
    MockRunpodTransport, RunpodFatalError, RunpodFishTTS, UrllibTransport, transport_from_env,
)

pytestmark = pytest.mark.runpod_guard_probe


def test_env_is_clean_and_offline():
    assert runpod_guard.offline()
    assert not [k for k in os.environ if k.startswith("RUNPOD_") or k.startswith("LOCALPLAYTTS_RUNPOD_ENDPOINT")]


def test_any_http_client_to_runpod_is_blocked():
    n = len(runpod_guard.attempts)
    with pytest.raises(OSError):
        socket.getaddrinfo("api.runpod.ai", 443)
    with pytest.raises(OSError):
        socket.create_connection(("api.runpod.io", 443), timeout=1)
    with pytest.raises((urllib.error.URLError, OSError)):
        urllib.request.urlopen("https://api.runpod.ai/v2/abc/health", timeout=2)  # noqa: S310
    assert len(runpod_guard.attempts) >= n + 3
    assert all("runpod" in a for a in runpod_guard.attempts[n:])


def test_real_transport_refuses_non_loopback_while_offline():
    with pytest.raises(runpod_guard.RunpodBlockedError):
        UrllibTransport().request("POST", "https://api.runpod.ai/v2/ep/run", {}, {"input": {}}, 5)
    with pytest.raises(runpod_guard.RunpodBlockedError):
        UrllibTransport().request("GET", "https://example.com/x", {}, None, 5)


def test_backend_is_mock_with_localhost_base_even_if_settings_say_live(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALPLAYTTS_RUNPOD_TRANSPORT", "live")
    assert isinstance(transport_from_env(), MockRunpodTransport)       # offline wins
    tr = MockRunpodTransport()
    be = RunpodFishTTS({"runpod_fish_endpoint_id": "abc123xyz", "runpod_fish_poll_s": 0.2,
                        "runpod_fish_api_base": "https://api.runpod.ai/v2"},
                       key_provider=lambda: "rp_FAKE", transport=tr, sleep=lambda s: None)
    be.generate(TTSRequest(text="Проверка.", seed=1), tmp_path / "a.wav")
    assert tr.calls and all(c["url"].startswith(runpod_guard.MOCK_API_BASE) for c in tr.calls)


def test_backend_with_real_transport_only_reaches_localhost(tmp_path, monkeypatch):
    """Even the real urllib transport is pointed at the forced localhost base (nothing listens
    on :9) — and a Runpod URL given to it directly is refused before any socket is opened."""
    seen = []
    real = UrllibTransport.request

    def spy(self, method, url, headers, body, timeout):
        seen.append(url)
        return real(self, method, url, headers, body, timeout)

    monkeypatch.setattr(UrllibTransport, "request", spy)
    be = RunpodFishTTS({"runpod_fish_endpoint_id": "abc123xyz", "runpod_fish_api_base": "https://api.runpod.ai/v2"},
                       key_provider=lambda: "rp_FAKE", transport=UrllibTransport(), sleep=lambda s: None)
    with pytest.raises(Exception):
        be.generate(TTSRequest(text="Проверка.", seed=1), tmp_path / "a.wav")
    assert seen == ["http://127.0.0.1:9/v2/abc123xyz/run"]


def test_env_key_ignored_and_app_reports_mock(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNPOD_API_KEY", "rp_FROM_ENV_should_be_ignored")
    d = tmp_path / "data"
    d.mkdir()
    with TestClient(create_app(data_dir=d, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        st = c.get("/api/v1/runpod/status").json()
        assert st["transport"] == "MockRunpodTransport"
        assert st["key"]["has_key"] is False


def test_dotenv_skips_runpod_keys_offline(tmp_path, monkeypatch):
    from localplaytts.__main__ import load_dotenv

    env = tmp_path / ".env"
    env.write_text("RUNPOD_API_KEY=rp_x\nLOCALPLAYTTS_RUNPOD_ENDPOINT_ID=ep\nLOCALPLAYTTS_GUARD_PROBE=ok\n", encoding="utf-8")
    monkeypatch.delenv("LOCALPLAYTTS_GUARD_PROBE", raising=False)
    load_dotenv(str(env))
    assert os.environ.get("LOCALPLAYTTS_GUARD_PROBE") == "ok"
    assert "RUNPOD_API_KEY" not in os.environ and "LOCALPLAYTTS_RUNPOD_ENDPOINT_ID" not in os.environ
    monkeypatch.delenv("LOCALPLAYTTS_GUARD_PROBE", raising=False)


def test_conftest_fails_a_test_that_tried():
    """A test that merely swallows the blocked call still FAILS (autouse fixture in conftest)."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    probe_dir = Path(__file__).parent / "_guard_probe_tmp"
    probe_dir.mkdir(exist_ok=True)
    try:
        (probe_dir / "test_probe.py").write_text(
            "import socket\n"
            "def test_sneaky():\n"
            "    try:\n"
            "        socket.getaddrinfo('api.runpod.ai', 443)\n"
            "    except OSError:\n"
            "        pass\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                            str(probe_dir / "test_probe.py")], capture_output=True, text=True, timeout=120,
                           cwd=str(Path(__file__).parents[1]))
        out = r.stdout + r.stderr
        assert r.returncode != 0, out
        assert "outbound Runpod call attempted" in out and "api.runpod.ai" in out
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)
