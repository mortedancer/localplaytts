"""POST /admin/drain blocks new paid jobs; manage restart waits or --force."""
from __future__ import annotations

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.ops import services
from localplaytts.ops.cli import build_parser
from localplaytts.tts.runpod_fish import MockRunpodTransport
from tests.conftest import api_code


def _paid_client(data_dir):
    app = create_app(
        data_dir=data_dir,
        settings_override={
            "tts_backend": "runpod_fish",
            "runpod_fish_endpoint_id": "drain-ep",
            "runpod_fish_poll_s": 0.05,
        },
        runpod_transport=MockRunpodTransport(),
    )
    return TestClient(app)


def _project_with_line(c: TestClient) -> str:
    pid = c.post("/api/v1/projects", json={"name": "Drain"}).json()["id"]
    r = c.post(f"/api/v1/projects/{pid}/import", data={"text": "Сцена 1\nКира: Это румяна.\n", "fmt": "txt"})
    assert r.status_code == 200, r.text
    return pid


def test_drain_status_resume_and_paid_generate_409(data_dir):
    with _paid_client(data_dir) as c:
        st = c.get("/api/v1/admin/drain")
        assert st.status_code == 200, st.text
        assert st.json()["draining"] is False
        assert st.json()["safe_to_restart"] is True

        started = c.post("/api/v1/admin/drain")
        assert started.status_code == 200, started.text
        body = started.json()
        assert body["draining"] is True
        assert body["since"]
        assert body["safe_to_restart"] is True

        pid = _project_with_line(c)
        body = {"scope": "project", "target_ids": [], "force": True}
        est = c.post(f"/api/v1/projects/{pid}/generate/estimate", json=body)
        assert est.status_code == 200, est.text
        assert est.json().get("paid") or est.json().get("needs_confirm")
        token = est.json().get("confirm_token")
        gen = c.post(f"/api/v1/projects/{pid}/generate", json=dict(body, confirm_token=token))
        assert gen.status_code == 409, gen.text
        assert api_code(gen) == "error.api_draining"

        nxt = c.get("/api/v1/admin/drain").json()
        assert nxt["draining"] is True
        assert nxt["active_jobs"] == 0

        res = c.post("/api/v1/admin/drain/resume")
        assert res.status_code == 200
        assert res.json()["draining"] is False
        est2 = c.post(f"/api/v1/projects/{pid}/generate/estimate", json=body).json()
        gen2 = c.post(f"/api/v1/projects/{pid}/generate", json=dict(body, confirm_token=est2.get("confirm_token")))
        assert gen2.status_code == 200, gen2.text


def test_drain_reports_active_job_not_safe(data_dir):
    with _paid_client(data_dir) as c:
        pid = _project_with_line(c)
        assert c.post("/api/v1/queue/pause").status_code == 200
        body = {"scope": "project", "target_ids": [], "force": True}
        est = c.post(f"/api/v1/projects/{pid}/generate/estimate", json=body).json()
        gen = c.post(f"/api/v1/projects/{pid}/generate", json=dict(body, confirm_token=est.get("confirm_token")))
        assert gen.status_code == 200, gen.text
        dr = c.post("/api/v1/admin/drain").json()
        assert dr["draining"] is True
        assert dr["active_jobs"] >= 1
        assert dr["active"] >= 1
        assert dr["safe_to_restart"] is False
        # a second paid generate is refused while the first is still queued
        est2 = c.post(f"/api/v1/projects/{pid}/generate/estimate", json=body).json()
        gen2 = c.post(f"/api/v1/projects/{pid}/generate", json=dict(body, confirm_token=est2.get("confirm_token")))
        assert gen2.status_code == 409
        assert api_code(gen2) == "error.api_draining"
        c.post("/api/v1/queue/resume")


def test_drain_and_wait_timeout_and_force(monkeypatch):
    monkeypatch.setattr(services, "check_health", lambda *a, **k: "ok")
    monkeypatch.setattr(services, "_admin_json", lambda *a, **k: (200, {"active": 2, "safe_to_restart": False}, ""))
    lines: list[str] = []
    assert services.drain_and_wait("http://127.0.0.1:9", timeout=0.2, force=False, lines=lines) == 1
    assert any("timed out" in x for x in lines)
    lines2: list[str] = []
    assert services.drain_and_wait("http://127.0.0.1:9", timeout=0.2, force=True, lines=lines2) == 0
    assert any("--force" in x for x in lines2)


def test_drain_and_wait_skips_when_api_down(monkeypatch):
    monkeypatch.setattr(services, "check_health", lambda *a, **k: "down")
    lines: list[str] = []
    assert services.drain_and_wait("http://127.0.0.1:9", timeout=1, force=False, lines=lines) == 0
    assert any("not running" in x for x in lines)


def test_drain_and_wait_safe(monkeypatch):
    monkeypatch.setattr(services, "check_health", lambda *a, **k: "ok")
    monkeypatch.setattr(services, "_admin_json", lambda *a, **k: (200, {"active": 0, "safe_to_restart": True}, ""))
    lines: list[str] = []
    assert services.drain_and_wait("http://127.0.0.1:9", timeout=2, force=False, lines=lines) == 0
    assert any("safe to restart" in x for x in lines)


def test_manage_restart_accepts_force_and_drain_timeout():
    ns = build_parser().parse_args(["restart", "api", "--force", "--drain-timeout", "15"])
    assert ns.command == "restart" and ns.force is True and ns.drain_timeout == 15
