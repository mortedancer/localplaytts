"""xai_markup_scope: estimate/create scope = scene / selection / project; empty ids → 400."""
from __future__ import annotations

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport
from tests.conftest import RU_HEADERS, api_detail


PLAY = (
    "Сцена 1 ПУДРА\n"
    "Кира: Доброе утро, Федя.\n"
    "Фёдор: Привет.\n"
    "Сцена 2 КУХНЯ\n"
    "Кира: Чайник вскипел.\n"
)


def _app(data_dir):
    tr = MockTransport(lambda u, h, b: {
        "choices": [{"message": {"content": "{\"lines\": []}"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })
    return create_app(data_dir=data_dir, settings_override={
        "tts_backend": "mock", "xai_confirm_threshold_usd": 10,
        "xai_confirm_threshold_tokens": 10_000_000,
    }, xai_transport=tr, tts_backend=MockTTS())


def _project(c):
    pid = c.post("/api/v1/projects", json={"name": "До утра"}).json()["id"]
    assert c.post("/api/v1/projects/%s/import" % pid, data={"text": PLAY, "fmt": "txt"}).status_code == 200
    scenes = c.get("/api/v1/projects/%s/scenes" % pid).json()
    lines = c.get("/api/v1/projects/%s/lines" % pid).json()
    return pid, scenes, lines


def test_empty_ids_without_scope_is_400(data_dir):
    with TestClient(_app(data_dir)) as c:
        pid, _, _ = _project(c)
        r = c.post("/api/v1/projects/%s/xai/estimate" % pid, json={"mode": "full"})
        assert r.status_code == 400, r.text
        assert "scope=project" in api_detail(r)
        r2 = c.post("/api/v1/projects/%s/xai/requests" % pid, json={"mode": "full", "confirm": True})
        assert r2.status_code == 400


def test_scope_project_uses_all_ids(data_dir):
    with TestClient(_app(data_dir)) as c:
        pid, scenes, lines = _project(c)
        r = c.post("/api/v1/projects/%s/xai/estimate" % pid, json={"mode": "full", "scope": "project"})
        assert r.status_code == 200, r.text
        est = r.json()
        assert est["scope"] == "project"
        assert est["line_count"] == len(lines)
        assert est["scene_count"] == len(scenes)
        assert est["selection_ids"] == [l["id"] for l in lines]


def test_scope_scene_uses_only_that_scene(data_dir):
    with TestClient(_app(data_dir)) as c:
        pid, scenes, lines = _project(c)
        s1 = scenes[0]["id"]
        ids = [l["id"] for l in lines if l.get("scene_id") == s1]
        r = c.post("/api/v1/projects/%s/xai/estimate" % pid,
                   json={"mode": "full", "scope": "scene", "line_ids": ids})
        assert r.status_code == 200, r.text
        est = r.json()
        assert est["scope"] == "scene"
        assert est["line_count"] == len(ids)
        assert est["scene_count"] == 1
        assert set(est["selection_ids"]) == set(ids)
        titles = est.get("scene_titles") or []
        assert any("ПУДРА" in t for t in titles)


def test_selection_uses_given_list(data_dir):
    with TestClient(_app(data_dir)) as c:
        pid, _, lines = _project(c)
        ids = [lines[0]["id"], lines[1]["id"]]
        r = c.post("/api/v1/projects/%s/xai/estimate" % pid,
                   json={"mode": "selection-only", "scope": "selection", "line_ids": ids})
        assert r.status_code == 200, r.text
        est = r.json()
        assert est["scope"] == "selection"
        assert est["line_count"] == 2
        assert est["selection_ids"] == ids
