from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient


def _wait(client: TestClient, job_id: str) -> dict:
    for _ in range(80):
        body = client.get("/api/v1/jobs/%s" % job_id).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            return body
        time.sleep(0.05)
    return body


def test_marked_text_timecodes_and_mix(client):
    pid = client.post("/api/v1/projects", json={"name": "Экспорт"}).json()["id"]
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Сцена 1\nИван: Первая фраза.\nМария: Вторая фраза.\n", "fmt": "txt"},
    )
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    job = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "project", "target_ids": []},
    ).json()
    assert _wait(client, job["id"])["status"] == "done"

    marked = client.get("/api/v1/projects/%s/export/marked-text" % pid)
    assert marked.status_code == 200
    assert "Иван:" in marked.text and "Мария:" in marked.text

    csv = client.get("/api/v1/projects/%s/export/timecodes?format=csv" % pid)
    assert csv.status_code == 200
    assert "start_ms" in csv.text and "Иван" in csv.text

    js = client.get("/api/v1/projects/%s/export/timecodes?format=json" % pid)
    assert js.status_code == 200
    data = json.loads(js.text)
    assert data["cues"] and "start_ms" in data["cues"][0]

    srt = client.get("/api/v1/projects/%s/export/timecodes?format=srt" % pid)
    assert srt.status_code == 200
    assert "-->" in srt.text

    mix = client.post("/api/v1/projects/%s/export/audio?mode=mix" % pid)
    assert mix.status_code == 200
    assert mix.content[:4] == b"RIFF"
    per_line = client.post("/api/v1/projects/%s/export/audio?mode=per-line" % pid)
    assert per_line.status_code == 200
    assert len(per_line.json()["files"]) >= 2
