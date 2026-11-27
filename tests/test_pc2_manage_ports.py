"""pc-run-fixes-2 #3: 4173 is forbidden; `restart web` without --port never touches
the foreign vite there.

Box rule: nothing binds or probes 4173/4174 here — port_listener_pid is faked and
records which ports would have been probed.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from localplaytts.ops import cli, services
from localplaytts.ops.constants import DEFAULT_PORTS, FALLBACK_PORTS, FORBIDDEN_PORTS, FORBIDDEN_PORT_HINT
from localplaytts.ops.context import ManageContext
from localplaytts.ops.ports import refuse_forbidden

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ctx(tmp_path, monkeypatch) -> ManageContext:
    var, data = tmp_path / "var", tmp_path / "data"
    var.mkdir()
    data.mkdir()
    monkeypatch.setenv("LOCALPLAYTTS_VAR_DIR", str(var))
    monkeypatch.setenv("LOCALPLAYTTS_DATA_DIR", str(data))
    for key in ("LOCALPLAYTTS_API_PORT", "LOCALPLAYTTS_WEB_PORT", "LOCALPLAYTTS_DEV_PORT", "LOCALPLAYTTS_PORT",
                "LOCALPLAYTTS_HOST", "LOCALPLAYTTS_PREVIEW_PORT"):
        monkeypatch.delenv(key, raising=False)
    c = ManageContext(ROOT, var_dir=var)
    c.data_dir = data
    return c


def test_4173_is_forbidden_and_not_a_default():
    assert 4173 in FORBIDDEN_PORTS and "4173" in FORBIDDEN_PORT_HINT
    assert refuse_forbidden(4173)
    assert DEFAULT_PORTS["web"] not in FORBIDDEN_PORTS
    for name, ports in FALLBACK_PORTS.items():
        assert not set(ports) & FORBIDDEN_PORTS, name


def test_candidate_ports_never_include_4173(ctx):
    assert 4173 not in services.candidate_ports(ctx, "web")
    assert 4173 not in services.candidate_ports(ctx, "web", 4173)
    # Old meta / saved ports from before the change.
    services.write_meta(ctx, "web", {"port": 4173})
    ctx.save_port("web", 4173)
    assert 4173 not in services.candidate_ports(ctx, "web")
    # The stale saved 4173 is ignored: web resolves to the (allowed) default.
    assert ctx.resolve_port("web") == DEFAULT_PORTS["web"]


def test_restart_web_without_port_does_not_touch_foreign_vite(ctx, monkeypatch):
    probed, killed, started = [], [], []

    def fake_listener(port, host=""):
        probed.append(int(port))
        return 99999 if int(port) == 4173 else None  # a foreign vite on 4173

    monkeypatch.setattr(services, "port_listener_pid", fake_listener)
    monkeypatch.setattr(services, "belongs_to_project", lambda *a, **k: False)
    monkeypatch.setattr(services, "_terminate", lambda pid: killed.append(pid))
    monkeypatch.setattr(services, "_kill_hard", lambda pid: killed.append(pid))
    monkeypatch.setattr(services, "start_service",
                        lambda c, n, h, p, lines=None: started.append((n, p)) or 0)
    monkeypatch.setattr(cli, "ManageContext", lambda root=None: ctx)
    assert cli.main(["restart", "web"]) == 0
    assert 4173 not in probed
    assert killed == []
    assert started and started[0][1] != 4173


def test_start_on_4173_is_refused(ctx):
    lines = []
    code = services.start_service(ctx, "web", "127.0.0.1", 4173, lines=lines)
    assert code != 0
    assert "4173" in "\n".join(lines)
