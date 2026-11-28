"""pc-run-fixes #6: persisted TTS backend (env > settings.json > mock) and
restart/stop without a pid file (find our own process by port, never a foreign one).

Box rule: no default ports (4120/4173/4174) are bound or probed here — FALLBACK_PORTS
is pointed at OS-assigned free ports.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.config import Settings
from localplaytts.ops import cli, services
from localplaytts.ops.context import ManageContext
from localplaytts.ops.ports import port_is_free, port_listener_pid, process_exists
from localplaytts.tts.mock import MockTTS

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return int(p)


@pytest.fixture
def ctx(tmp_path, monkeypatch) -> ManageContext:
    var, data = tmp_path / "var", tmp_path / "data"
    var.mkdir()
    data.mkdir()
    monkeypatch.setenv("LOCALPLAYTTS_VAR_DIR", str(var))
    monkeypatch.setenv("LOCALPLAYTTS_DATA_DIR", str(data))
    for key in ("LOCALPLAYTTS_API_PORT", "LOCALPLAYTTS_WEB_PORT", "LOCALPLAYTTS_DEV_PORT", "LOCALPLAYTTS_PORT",
                "LOCALPLAYTTS_HOST", "LOCALPLAYTTS_API_URL", "VITE_API_URL", "LOCALPLAYTTS_PREVIEW_PORT",
                "LOCALPLAYTTS_TTS_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    # Never look at the real PC ports from the box.
    monkeypatch.setattr(services, "FALLBACK_PORTS", {"api": (), "web": (), "dev": ()})
    c = ManageContext(ROOT, var_dir=var)
    c.data_dir = data
    return c


def _wait_listen(port: int, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not port_is_free("127.0.0.1", port) and port_listener_pid(port, host="127.0.0.1"):
            return
        time.sleep(0.1)
    raise AssertionError("nothing listens on %s" % port)


VITE_LIKE = (
    "import sys, http.server, socketserver\n"
    "port = int(sys.argv[1])\n"
    "socketserver.TCPServer.allow_reuse_address = True\n"
    "http.server.HTTPServer(('127.0.0.1', port), http.server.SimpleHTTPRequestHandler).serve_forever()\n"
)


def _spawn_vite_like(port: int) -> subprocess.Popen:
    # Command line mentions vite and cwd is <repo>/web — what belongs_to_project accepts.
    return subprocess.Popen(
        [sys.executable, "-c", VITE_LIKE, str(port), "vite", "preview"],
        cwd=str(ROOT / "web"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )


# ---------------------------------------------------------------- stop / restart

def test_stop_api_without_pid_file_finds_it_by_port(ctx, tmp_path):
    port = _free_port()
    env = dict(os.environ, LOCALPLAYTTS_TTS_BACKEND="mock", PYTHONPATH=str(ROOT / "src"))
    proc = subprocess.Popen(
        [sys.executable, "-m", "localplaytts", "--host", "127.0.0.1", "--port", str(port),
         "--data-dir", str(tmp_path / "apidata")],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    try:
        _wait_listen(port)
        assert not ctx.pid_path("api").exists()
        lines = []
        code = services.stop_service(ctx, "api", lines=lines, host="127.0.0.1", port=port)
        assert code == 0, lines
        assert "no pid file, found our process" in "\n".join(lines)
        proc.wait(timeout=10)
        assert port_listener_pid(port, host="127.0.0.1") is None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_restart_web_without_pid_file_uses_the_port_it_found(ctx, monkeypatch):
    real_port = _free_port()      # plays the PC's 4174
    default_port = _free_port()   # plays the default 4173
    monkeypatch.setattr(services, "FALLBACK_PORTS", {"api": (), "web": (real_port,), "dev": ()})
    proc = _spawn_vite_like(real_port)
    started = {}

    def fake_start(c, name, host, port, lines=None):
        started.update(name=name, port=port)
        return 0

    monkeypatch.setattr(services, "start_service", fake_start)
    try:
        _wait_listen(real_port)
        lines = []
        code = services.restart_service(ctx, "web", "127.0.0.1", default_port, lines=lines)
        assert code == 0, lines
        proc.wait(timeout=10)
        assert started == {"name": "web", "port": real_port}
        text = "\n".join(lines)
        assert "found our process pid=%s on port %s" % (proc.pid, real_port) in text
        assert "restarting on the same port %s" % real_port in text
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_stop_without_pid_file_never_kills_a_foreign_listener(ctx):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            return

    server = HTTPServer(("127.0.0.1", 0), H)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        lines = []
        assert services.stop_service(ctx, "web", lines=lines, host="127.0.0.1", port=port) == 0
        text = "\n".join(lines)
        assert "another process" in text and "leaving it alone" in text
        assert process_exists(os.getpid())
        assert not port_is_free("127.0.0.1", port)
    finally:
        server.shutdown()
        server.server_close()


def test_stop_with_nothing_running_is_quiet(ctx):
    lines = []
    assert services.stop_service(ctx, "web", lines=lines, host="127.0.0.1", port=_free_port()) == 0
    assert "already stopped" in lines[-1]


def test_cli_passes_port_to_stop_and_restart(ctx, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "stop_service", lambda c, n, lines=None, host="", port=None: calls.append(("stop", n, port)) or 0)
    monkeypatch.setattr(cli, "restart_service",
                        lambda c, n, h, p, lines=None, port_explicit=False, force=False, drain_timeout=60: calls.append(("restart", n, p, port_explicit)) or 0)
    monkeypatch.setattr(cli, "ManageContext", lambda root=None: ctx)
    assert cli.main(["stop", "web", ]) == 0
    assert cli.main(["restart", "web", "--port", "4999"]) == 0
    assert calls == [("stop", "web", 4174), ("restart", "web", 4999, True)]


# ---------------------------------------------------------------- backend persistence

def test_backend_precedence_env_over_settings_over_default(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_TTS_BACKEND", raising=False)
    s = Settings(tmp_path)
    assert (s.get("tts_backend"), s.get("tts_backend_source")) == ("mock", "default")
    s.update({"tts_backend": "qwen"})
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["tts_backend"] == "qwen"
    s2 = Settings(tmp_path)
    assert (s2.get("tts_backend"), s2.get("tts_backend_source")) == ("qwen", "settings")
    monkeypatch.setenv("LOCALPLAYTTS_TTS_BACKEND", "mock")
    s3 = Settings(tmp_path)
    assert (s3.get("tts_backend"), s3.get("tts_backend_source")) == ("mock", "env")
    # Saving other settings never writes the env value over the saved choice.
    s3.update({"tts_retry_attempts": 3})
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["tts_backend"] == "qwen"
    with pytest.raises(ValueError):
        s3.update({"tts_backend": "piper"})


def test_api_patch_backend_saved_for_next_start(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALPLAYTTS_TTS_BACKEND", raising=False)
    app = create_app(data_dir=tmp_path, tts_backend=MockTTS())
    with TestClient(app) as client:
        body = client.patch("/api/v1/settings", json={"tts_backend": "qwen"}).json()
        assert body["tts_backend"] == "mock"  # running backend unchanged
        assert body["tts_backend_saved"] == "qwen"
        assert body["tts_backend_restart_required"] is True
        assert client.get("/api/v1/system/status").json()["backend"] == "mock"
        assert client.patch("/api/v1/settings", json={"tts_backend": "nope"}).status_code == 400
    s = Settings(tmp_path)
    assert (s.get("tts_backend"), s.get("tts_backend_source")) == ("qwen", "settings")


def test_manage_start_backend_flag_and_backend_command(ctx, monkeypatch, capsys):
    monkeypatch.setattr(cli, "ManageContext", lambda root=None: ctx)
    monkeypatch.setattr(cli, "start_service", lambda *a, **k: 0)
    assert cli.main(["start", "api", "--backend", "qwen"]) == 0
    saved = json.loads((ctx.data_dir / "settings.json").read_text(encoding="utf-8"))
    assert saved["tts_backend"] == "qwen"
    assert cli.main(["backend"]) == 0
    out = capsys.readouterr().out
    assert "qwen (source: settings)" in out
    monkeypatch.setenv("LOCALPLAYTTS_TTS_BACKEND", "mock")
    assert cli.main(["backend"]) == 0
    assert "overrides" in capsys.readouterr().out


def test_backend_note_and_offline_env(ctx, monkeypatch):
    (ctx.data_dir / "settings.json").write_text(json.dumps({"tts_backend": "qwen"}), encoding="utf-8")
    assert "qwen (from settings" in services._backend_note(ctx, {})
    assert "from environment variable" in services._backend_note(ctx, {"LOCALPLAYTTS_TTS_BACKEND": "qwen"})


def test_manage_ps1_is_a_pass_through_wrapper():
    text = (ROOT / "scripts" / "manage.ps1").read_text(encoding="utf-8")
    assert "@args" in text and "manage.py" in text
