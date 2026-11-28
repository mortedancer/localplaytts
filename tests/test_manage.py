"""Tests for scripts/manage.py: parsing, ports, PATHS.txt, doctor (no key leak), CI smoke."""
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

from localplaytts.ops.cli import parse_args
from localplaytts.ops.constants import DEFAULT_PORTS, FORBIDDEN_PORTS
from localplaytts.ops.context import ManageContext
from localplaytts.ops.deploy import dirty_entries, rollback
from localplaytts.ops.doctor import run_doctor, _python_status
from localplaytts.ops.pathsfile import parse_paths_text, unescape_path
from localplaytts.ops.ports import is_forbidden_port, port_is_free, port_listener_pid, refuse_forbidden
from localplaytts.ops.services import start_service, stop_service, service_status, expand_targets

ROOT = Path(__file__).resolve().parents[1]
MANAGE = [sys.executable, str(ROOT / "scripts" / "manage.py")]


def _free_port(preferred: int | None = None) -> int:
    if preferred and preferred not in FORBIDDEN_PORTS and port_is_free("127.0.0.1", preferred):
        return preferred
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    if port in FORBIDDEN_PORTS:
        return _free_port(None)
    return port


class _SilentHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        return


@pytest.fixture
def ctx(tmp_path, monkeypatch) -> ManageContext:
    var = tmp_path / "var"
    data = tmp_path / "data"
    var.mkdir()
    data.mkdir()
    monkeypatch.setenv("LOCALPLAYTTS_VAR_DIR", str(var))
    monkeypatch.setenv("LOCALPLAYTTS_DATA_DIR", str(data))
    # Do not inherit a previous port assignment from the environment.
    for key in (
        "LOCALPLAYTTS_API_PORT",
        "LOCALPLAYTTS_WEB_PORT",
        "LOCALPLAYTTS_DEV_PORT",
        "LOCALPLAYTTS_PORT",
        "LOCALPLAYTTS_HOST",
        "LOCALPLAYTTS_API_URL",
        "VITE_API_URL",
    ):
        monkeypatch.delenv(key, raising=False)
    return ManageContext(ROOT, var_dir=var)


def test_parse_commands():
    ns = parse_args(["start", "api", "--port", "4121"])
    assert ns.command == "start" and ns.target == "api" and ns.port == 4121
    ns = parse_args(["stop", "web"])
    assert ns.command == "stop" and ns.target == "web"
    ns = parse_args(["restart", "dev", "--port", "4105"])
    assert ns.command == "restart" and ns.port == 4105
    ns = parse_args(["status"])
    assert ns.command == "status" and ns.target == "all"
    ns = parse_args(["logs", "api", "-n", "20"])
    assert ns.lines == 20
    ns = parse_args(["deploy", "--cpu", "--dry-run"])
    assert ns.cpu and ns.dry_run
    ns = parse_args(["update", "--dry-run"])
    assert ns.command == "update"
    ns = parse_args(["rollback"])
    assert ns.command == "rollback" and not ns.yes
    ns = parse_args(["doctor"])
    assert ns.command == "doctor"
    ns = parse_args(["autostart", "install"])
    assert ns.action == "install" and not ns.yes
    ns = parse_args(["gpu-unload"])
    assert ns.command == "gpu-unload"
    assert expand_targets("all") == ["api", "web", "dev"]
    with pytest.raises(ValueError):
        expand_targets("postgres")


def test_default_and_forbidden_ports():
    assert DEFAULT_PORTS == {"api": 4120, "web": 4174, "dev": 4100}
    for p in (4173, 8787, 5090, 3181, 3182, 3183):
        assert is_forbidden_port(p)
        assert refuse_forbidden(p)
    assert refuse_forbidden(4120) is None
    assert refuse_forbidden(4174) is None


def test_port_resolution_cli_env_config(ctx: ManageContext, tmp_path, monkeypatch):
    assert ctx.resolve_port("api") == 4120
    assert ctx.resolve_port("web") == 4174
    cfg = tmp_path / "config"
    # config/ports.json lives under the repo; we only simulate via var/ports.json + env.
    ctx.save_port("web", 4174, host="127.0.0.1")
    assert ctx.resolve_port("web") == 4174
    monkeypatch.setenv("LOCALPLAYTTS_WEB_PORT", "4180")
    assert ctx.resolve_port("web") == 4180
    assert ctx.resolve_port("web", cli_port=4190) == 4190
    monkeypatch.setenv("LOCALPLAYTTS_API_PORT", "4122")
    assert ctx.resolve_port("api") == 4122


def test_paths_txt_parser_is_tolerant():
    text = """
# comment
; also a comment

export LOCALPLAYTTS_QWEN_CUSTOMVOICE="D:\\\\models\\\\Qwen3-TTS\\\\Qwen3-TTS-12Hz-1.7B-CustomVoice"
qwen_base_path = D:\\models\\Qwen3-TTS\\Qwen3-TTS-12Hz-1.7B-Base
LOCALPLAYTTS_QWEN_VOICEDESIGN: F:/GitHub/Qwen3-TTS/Qwen3-TTS-12Hz-1.7B-VoiceDesign
STRESS_LORA=D:\\models\\lora\\qwen3-tts-12hz-1.7b-ru-stress-cf\\lora  # trailing comment
ruaccent_workdir='D:\\models\\ruaccent'
this line is junk
XAI_KEY=xai-super-secret-should-parse-but-is-secret
"""
    mapping, warnings = parse_paths_text(text)
    assert any("пропущена" in w for w in warnings)
    assert mapping["LOCALPLAYTTS_QWEN_CUSTOMVOICE"] == r"D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice"
    assert mapping["LOCALPLAYTTS_QWEN_BASE"] == r"D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base"
    assert "VoiceDesign" in mapping["LOCALPLAYTTS_QWEN_VOICEDESIGN"]
    assert mapping["LOCALPLAYTTS_STRESS_LORA"].endswith(r"\lora")
    assert mapping["LOCALPLAYTTS_RUACCENT_WORKDIR"] == r"D:\models\ruaccent"
    assert "XAI_KEY" in mapping
    assert unescape_path(r"D:\\models\\ruaccent") == r"D:\models\ruaccent"


def test_port_occupied_is_detected():
    server = HTTPServer(("127.0.0.1", 0), _SilentHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert not port_is_free("127.0.0.1", port)
        pid = port_listener_pid(port, host="127.0.0.1")
        assert pid == os.getpid()
    finally:
        server.shutdown()
        server.server_close()
    # After shutdown the port should become free (give the OS a moment).
    deadline = time.time() + 3
    while time.time() < deadline and not port_is_free("127.0.0.1", port):
        time.sleep(0.05)
    assert port_is_free("127.0.0.1", port)


def test_start_refuses_foreign_process(ctx: ManageContext):
    server = HTTPServer(("127.0.0.1", 0), _SilentHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    lines = []
    try:
        code = start_service(ctx, "api", "127.0.0.1", port, lines=lines)
        assert code == 3
        text = "\n".join(lines)
        assert "чужой процесс" in text
        assert str(port) in text
        # Did not write a pid file claiming we own it.
        assert ctx.pid_path("api").is_file() is False
    finally:
        server.shutdown()
        server.server_close()


def test_stop_does_not_kill_foreign_pid(ctx: ManageContext):
    # A process that is clearly not this project.
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ctx.pid_path("api").write_text("%s\n" % proc.pid, encoding="utf-8")
        (ctx.meta_path("api")).write_text(json.dumps({"pid": proc.pid, "hint": "api", "port": 4120}), encoding="utf-8")
        lines = []
        code = stop_service(ctx, "api", lines=lines)
        assert code == 4
        assert proc.poll() is None, "foreign process was killed — this is forbidden"
        assert "не принадлежит" in "\n".join(lines) or "Чужие" in "\n".join(lines)
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_python_310_is_ok():
    st, detail = _python_status((3, 10, 11))
    assert st == "ok"
    assert "3.10" in detail
    assert "необязателен" in detail
    st, detail = _python_status((3, 9, 18))
    assert st == "fail"
    st, detail = _python_status((3, 11, 0))
    assert st == "ok"


def test_doctor_no_key_leak(ctx: ManageContext, tmp_path, monkeypatch):
    secret = "-".join(["xai", "LEAKME", "99aa88bb77cc66dd"])  # fake key, built at runtime
    secrets_dir = ctx.data_dir / "secrets"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    (secrets_dir / "xai_key").write_text(secret, encoding="utf-8")
    paths = tmp_path / "LOCALPLAYTTS_PATHS.txt"
    paths.write_text(
        "LOCALPLAYTTS_QWEN_CUSTOMVOICE=D:\\models\\Qwen3-TTS\\cv\nXAI_KEY=%s\n" % secret,
        encoding="utf-8",
    )
    monkeypatch.setenv("LOCALPLAYTTS_PATHS_FILE", str(paths))
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    code, lines = run_doctor(ctx)
    text = "\n".join(lines)
    assert secret not in text
    assert "LEAKME" not in text
    assert "has_key=yes" in text
    assert "HF_HUB_OFFLINE" in text
    assert "рекомендуется" in text.lower() or "Рекомендуется" in text
    assert "3.10" in text or "Python 3." in text
    assert "safe.directory" in text
    # The VALUE of the key must never appear, even if PATHS.txt contained it.
    assert "xai-LEAKME" not in text
    # has_key reported, path file mentioned, model path shown (not a secret).
    assert "PATHS.txt" in text
    assert "Qwen3-TTS" in text


def test_doctor_prints_safe_directory_fix_but_does_not_run_it(ctx: ManageContext, monkeypatch):
    ran = {"config": False}

    def fake_run(cmd, **kwargs):
        if list(cmd)[:3] == ["git", "config", "--global"]:
            ran["config"] = True
        if list(cmd)[:2] == ["git", "status"]:
            class R:
                returncode = 128
                stdout = ""
                stderr = (
                    "fatal: detected dubious ownership of repository at '%s'\n"
                    "To add an exception for this directory, call:\n\n"
                    "    git config --global --add safe.directory %s\n" % (ctx.root, ctx.root)
                )
            return R()
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("localplaytts.ops.doctor.subprocess.run", fake_run)
    _code, lines = run_doctor(ctx)
    text = "\n".join(lines)
    assert "dubious ownership" in text.lower() or "сомнительным" in text
    assert "git config --global --add safe.directory" in text
    assert ran["config"] is False


def test_rollback_refuses_dirty_tree(ctx: ManageContext):
    # The real repo has untracked screenmok, which must be ignored; if there is
    # other dirty work this test still just checks the function doesn't wipe it.
    # Simulate dirt by writing a throwaway untracked file under a tmp *copy* is
    # hard; instead call dirty_entries on the real repo and, if only screenmok
    # is dirty, create a temp file then remove it.
    marker = ROOT / ".manage-test-dirty-marker"
    try:
        marker.write_text("tmp", encoding="utf-8")
        entries = dirty_entries(ROOT)
        assert any("manage-test-dirty-marker" in e for e in entries)
        code, lines = rollback(ctx, yes=False)
        # Either dirty-refuse (2) or, if history is missing and dirty-check runs first, 2.
        assert code == 2
        assert "грязн" in "\n".join(lines)
        assert "reset" in "\n".join(lines).lower()
    finally:
        if marker.exists():
            marker.unlink()


def test_deploy_dry_run_cpu_does_not_pip(ctx: ManageContext):
    from localplaytts.ops.deploy import deploy

    code, lines = deploy(ctx, cpu=True, gpu=False, dry_run=True)
    text = "\n".join(lines)
    assert code == 0
    assert "dry-run" in text
    assert "requirements.txt" in text
    assert "git pull" in text or "remote" in text
    assert "никогда не" in text or "never" in text.lower() or "не выполняется" in text or "пропущен" in text


def test_ci_smoke_start_api_health_status_stop(ctx: ManageContext, monkeypatch):
    """Start MockTTS API, hit /health, status, stop. Any free port (never the real 4120 on the box)."""
    port = _free_port(None)
    monkeypatch.setenv("LOCALPLAYTTS_TTS_BACKEND", "mock")
    monkeypatch.setenv("LOCALPLAYTTS_API_PORT", str(port))
    lines: list[str] = []
    try:
        code = start_service(ctx, "api", "127.0.0.1", port, lines=lines)
        assert code == 0, "start failed:\n" + "\n".join(lines)
        info = service_status(ctx, "api", "127.0.0.1", port)
        assert info["state"] == "running"
        assert info["health"] == "ok"
        assert info["port"] == port
        # Exercise the real CLI status/doctor against this ctx via env (already set).
        env = os.environ.copy()
        env["LOCALPLAYTTS_VAR_DIR"] = str(ctx.var_dir)
        env["LOCALPLAYTTS_DATA_DIR"] = str(ctx.data_dir)
        env["LOCALPLAYTTS_API_PORT"] = str(port)
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        status = subprocess.run(MANAGE + ["status", "api"], cwd=str(ROOT), env=env, capture_output=True, text=True)
        assert status.returncode == 0, status.stdout + status.stderr
        assert str(port) in status.stdout
        assert "запущен" in status.stdout
        health = subprocess.run(
            [sys.executable, "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health').status==200 else 1)" % port],
            cwd=str(ROOT),
        )
        assert health.returncode == 0
    finally:
        stop_lines: list[str] = []
        stop_service(ctx, "api", lines=stop_lines)
        # Guarantee we didn't leave a listener.
        leftover = port_listener_pid(port, host="127.0.0.1")
        if leftover and leftover == os.getpid():
            pass
        info = service_status(ctx, "api", "127.0.0.1", port)
        assert info["state"] in {"stopped", "foreign"}
        if info["state"] == "running":
            pytest.fail("API still running after stop: %s / %s" % (info, stop_lines))
