"""pc-run-fixes-7 D2: `manage restart web` on Windows refused to stop its own preview — web.pid
held the `cmd.exe /c npm.cmd run preview` wrapper, whose command line has no project path.
Now start stores the real node/vite pid (+ wrapper and tree in the meta) and stop kills the
whole tree; a legacy pid file with the wrapper is accepted when a process under it is ours.
Mocks for the Windows chain, plus one real POSIX wrapper → vite-like child. No default ports."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from localplaytts.ops import services
from localplaytts.ops.context import ManageContext
from localplaytts.ops.ports import port_listener_pid, process_exists, process_tree

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ctx(tmp_path, monkeypatch) -> ManageContext:
    var = tmp_path / "var"
    var.mkdir()
    monkeypatch.setenv("LOCALPLAYTTS_VAR_DIR", str(var))
    monkeypatch.setattr(services, "FALLBACK_PORTS", {"api": (), "web": (), "dev": ()})
    return ManageContext(ROOT, var_dir=var)


class FakeOS:
    """cmd.exe (100) → npm (101) → node vite (102); a foreign tree 200 → 201."""

    def __init__(self):
        self.tree = {100: [101], 101: [102], 102: [], 200: [201], 201: []}
        self.alive = {100, 101, 102, 200, 201}
        self.ours = {102}
        self.killed = []

    def children(self, pid):
        return [c for c in self.tree.get(pid, []) if c in self.alive]

    def install(self, mp):
        mp.setattr(services, "process_exists", lambda pid: pid in self.alive)
        mp.setattr(services, "belongs_to_project", lambda pid, root, expected_hint="": pid in self.ours and pid in self.alive)
        mp.setattr(services, "process_cmdline", lambda pid: {100: "cmd.exe /c npm.cmd run preview"}.get(pid, "node"))

        def tree(pid, limit=64):
            out, todo = [], [pid]
            while todo:
                p = todo.pop(0)
                if p in self.alive and p not in out:
                    out.append(p)
                    todo.extend(self.children(p))
            return out
        mp.setattr(services, "process_tree", tree)

        def term(pid):
            self.killed.append(pid)
            self.alive.discard(pid)
        mp.setattr(services, "_terminate", term)
        mp.setattr(services, "_kill_hard", term)
        mp.setattr(services, "port_listener_pid", lambda port, host="": 102 if 102 in self.alive else None)


def test_legacy_wrapper_pid_is_ours_through_its_child_and_the_tree_dies(ctx, monkeypatch):
    fake = FakeOS()
    fake.install(monkeypatch)
    services.write_pid(ctx.pid_path("web"), 100)  # what the PC had: the cmd.exe wrapper
    out = []
    assert services.stop_service(ctx, "web", lines=out) == 0, out
    assert set(fake.killed) == {100, 101, 102}
    assert not ctx.pid_path("web").exists()
    assert "дерево" in out[-1]


def test_foreign_tree_is_refused(ctx, monkeypatch):
    fake = FakeOS()
    fake.install(monkeypatch)
    services.write_pid(ctx.pid_path("web"), 200)
    out = []
    assert services.stop_service(ctx, "web", lines=out) == 4
    assert fake.killed == [] and ctx.pid_path("web").exists()
    assert "не принадлежит" in out[-1]


def test_start_records_the_vite_pid_and_stop_kills_wrapper_and_tree(ctx, monkeypatch):
    fake = FakeOS()
    fake.alive -= {100, 101, 102}  # nothing runs yet
    fake.install(monkeypatch)
    monkeypatch.setattr(services, "port_is_free", lambda host, port: True)
    monkeypatch.setattr(services, "maybe_build_web", lambda ctx_, url, out: 0)

    def popen(cmd, cwd, log_path, env):
        fake.alive |= {100, 101, 102}
        return 100
    monkeypatch.setattr(services, "_popen", popen)
    monkeypatch.setattr(services, "wait_http", lambda url, timeout=25.0, checker=None: True)
    if not (ROOT / "web" / "node_modules").is_dir():
        pytest.skip("web/node_modules missing")
    out = []
    assert services.start_service(ctx, "web", "127.0.0.1", 45999, lines=out) == 0, out
    assert services.read_pid(ctx.pid_path("web")) == 102
    meta = services.read_meta(ctx, "web")
    assert meta["wrapper_pid"] == 100 and meta["tree"] == [100, 101, 102] and meta["pid"] == 102
    assert "обёртка npm pid=100" in out[-1]
    out = []
    assert services.restart_service(ctx, "web", "127.0.0.1", 45999, lines=out) == 0, out
    assert {100, 101, 102} <= set(fake.killed)
    assert any("остановлен (был pid=102; дерево: 100, 101" in line for line in out), out


VITE_LIKE = (
    "import sys, http.server\n"
    "http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()\n"
)
WRAPPER = (
    "import os, subprocess, sys\n"
    "subprocess.call([sys.executable, '-c', os.environ['CHILD_CODE'], os.environ['CHILD_PORT'], 'vite', 'preview'],"
    " cwd=os.environ['CHILD_CWD'])\n"
)


@pytest.mark.skipif(os.name == "nt", reason="POSIX process tree")
def test_real_wrapper_and_vite_child_are_both_stopped(ctx, tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    wrap = tmp_path / "wrap.py"
    wrap.write_text(WRAPPER, encoding="utf-8")
    env = dict(os.environ, CHILD_CODE=VITE_LIKE, CHILD_PORT=str(port), CHILD_CWD=str(ROOT / "web"))
    proc = subprocess.Popen([sys.executable, str(wrap)], cwd=str(tmp_path), env=env, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 15
        while time.time() < deadline and not port_listener_pid(port, host="127.0.0.1"):
            time.sleep(0.1)
        child = port_listener_pid(port, host="127.0.0.1")
        assert child and child != proc.pid and child in process_tree(proc.pid)
        assert not services.belongs_to_project(proc.pid, ROOT, expected_hint="web")  # wrapper alone: not proof
        services.write_pid(ctx.pid_path("web"), proc.pid)
        out = []
        assert services.stop_service(ctx, "web", lines=out) == 0, out
        proc.wait(timeout=10)
        deadline = time.time() + 5
        while time.time() < deadline and process_exists(child):
            time.sleep(0.1)
        assert not process_exists(child)
    finally:
        if proc.poll() is None:
            proc.kill()
