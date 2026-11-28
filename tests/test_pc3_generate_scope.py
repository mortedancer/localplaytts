"""pc-run-fixes-3 #2: POST /generate with an unknown scope is a 400, not a whole-project run."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from tests.conftest import RU_HEADERS, api_detail


@pytest.fixture
def client(data_dir):
    app = create_app(data_dir=data_dir, settings_override={"tts_backend": "mock"}, tts_backend=MockTTS())
    with TestClient(app) as c:
        yield c


def _project(c):
    pid = c.post("/api/v1/projects", json={"name": "Scope"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": "Кира: Сколько?\nФёдор: Чего сколько?\nКира: Времени.\n", "fmt": "txt"})
    lines = c.get("/api/v1/projects/%s/lines" % pid).json()
    return pid, lines


@pytest.mark.parametrize("scope", ["lines", "all", "", "PROJECT", "play"])
def test_unknown_scope_is_400_and_nothing_queued(client, scope):
    pid, lines = _project(client)
    r = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": scope, "target_ids": [lines[0]["id"]]})
    assert r.status_code == 400, r.text
    assert "scope" in api_detail(r)
    assert client.get("/api/v1/projects/%s/jobs" % pid).json() == []
    assert all(l["status"] != "queued" for l in client.get("/api/v1/projects/%s/lines" % pid).json())


def test_line_scope_without_targets_stays_a_noop(client):
    """Empty target_ids keep the old behaviour (an empty “nothing to speak” job), never the project."""
    pid, _ = _project(client)
    r = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": []})
    assert r.status_code == 200 and r.json()["target_ids"] == []


def test_valid_scopes_still_work(client):
    pid, lines = _project(client)
    r = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lines[1]["id"]]})
    assert r.status_code == 200 and r.json()["target_ids"] == [lines[1]["id"]]
    r = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project"})
    assert r.status_code == 200 and len(r.json()["target_ids"]) == len(lines)
