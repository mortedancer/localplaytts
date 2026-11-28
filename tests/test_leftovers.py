"""Stage-2 leftover fixes: session spend, key status, system status."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from localplaytts.xai.session import LOCAL_TZ, day_start, log_cost, session_spend
from tests.conftest import RU_HEADERS


def test_xai_key_status_empty_does_not_leak_key(client, monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    res = client.get("/api/v1/settings/xai-key/status", headers=RU_HEADERS)
    assert res.status_code == 200
    body = res.json()
    assert body["has_key"] is False
    assert body["configured"] is False
    assert body["verified"] is False
    assert body.get("format_ok") is None
    assert "не задан" in body["label"]
    dumped = res.text.lower()
    assert "xai-" not in dumped
    assert "key" not in body or "has_key" in body
    assert "key" not in {k.lower() for k in body if k not in {"has_key"}}


def test_xai_key_status_saved_unverified_no_network(client):
    put = client.put("/api/v1/settings/xai-key", json={"key": "xai-local-test-key-not-real"}, headers=RU_HEADERS)
    assert put.status_code == 200, put.text
    body = put.json()
    assert body["has_key"] is True
    assert body["format_ok"] is True
    assert body["verified"] is False
    assert "не проверен" in body["label"]
    assert "активен" not in body["label"].lower()
    blob = put.text.lower()
    assert "xai-local-test-key-not-real" not in blob

    status = client.get("/api/v1/settings/xai-key/status", headers=RU_HEADERS).json()
    assert status["has_key"] is True
    assert status["verified"] is False
    assert "не проверен" in status["label"]
    assert "xai-local-test-key-not-real" not in str(status)


def test_system_status_reports_mock_backend(client, monkeypatch):
    # The PC has a real NVIDIA GPU; pin the GPU probe so the assertions about
    # "no GPU" hold on any machine (CI box or the maintainer's PC with RTX).
    import localplaytts.api.app as app_module

    monkeypatch.setattr(
        app_module, "gpu_status", lambda: {"available": False, "label": "нет данных", "gpu_name": None}
    )
    res = client.get("/api/v1/system/status", headers=RU_HEADERS)
    assert res.status_code == 200
    body = res.json()
    assert body["backend"] == "mock"
    assert body["version"]
    assert body["gpu_available"] is False
    assert body["gpu_label"] == "нет данных"
    assert body.get("device") in (None, "нет данных")
    assert "Piper" not in str(body)


def test_xai_session_sums_actual_or_estimated(client):
    empty = client.get("/api/v1/xai/session")
    assert empty.status_code == 200
    zero = empty.json()
    assert zero["session_spent_usd"] == 0
    assert zero["count"] == 0
    assert zero["period"] == "day"

    pid = client.post("/api/v1/projects", json={"name": "Сессия"}).json()["id"]
    store = client.app.state.store
    today = datetime.now(LOCAL_TZ).isoformat()
    yesterday = (datetime.now(LOCAL_TZ) - timedelta(days=2)).isoformat()
    store.add_xai_log(
        pid, mode="full", timestamp=today, actual_cost=0.11, estimated_cost=0.99, status="sent",
    )
    store.add_xai_log(
        pid, mode="stress", timestamp=today, actual_cost=None, estimated_cost=0.07, status="sent",
    )
    store.add_xai_log(
        pid, mode="full", timestamp=yesterday, actual_cost=9.99, estimated_cost=9.99, status="sent",
    )
    res = client.get("/api/v1/xai/session", params={"project_id": pid})
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 2
    assert body["session_spent_usd"] == 0.18  # 0.11 actual + 0.07 estimated fallback
    # Yesterday's 9.99 must not be included.
    assert body["session_spent_usd"] < 1


def test_session_spend_helper_prefers_actual():
    start = day_start()
    logs = [
        {"timestamp": start.isoformat(), "actual_cost": 0.0, "estimated_cost": 1.5},
        {"timestamp": start.isoformat(), "actual_cost": None, "estimated_cost": 0.25},
    ]
    assert log_cost(logs[0]) == 0.0
    assert log_cost(logs[1]) == 0.25
    out = session_spend(logs, since=start)
    assert out["session_spent_usd"] == 0.25
    assert out["count"] == 2
