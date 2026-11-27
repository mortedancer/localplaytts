from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport


def _wait_job(client: TestClient, job_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get("/api/v1/jobs/%s" % job_id).json()
        if last.get("status") in {"done", "error", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


def test_generate_is_cached_on_second_run(client):
    pid = client.post("/api/v1/projects", json={"name": "Кэш"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": "Иван: Один и тот же текст.\n", "fmt": "txt"})
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    lid = lines[0]["id"]
    job1 = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "line", "target_ids": [lid]},
    ).json()
    done1 = _wait_job(client, job1["id"])
    assert done1["status"] == "done", done1
    line = client.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()
    assert line["status"] == "ready"
    assert line["audio_path"]
    first_audio = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid))
    assert first_audio.status_code == 200
    bytes1 = first_audio.content

    job2 = client.post(
        "/api/v1/projects/%s/generate" % pid,
        json={"scope": "line", "target_ids": [lid]},
    ).json()
    done2 = _wait_job(client, job2["id"])
    assert done2["status"] == "done", done2
    assert done2["cache_hits"] >= 1
    bytes2 = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid)).content
    assert bytes1 == bytes2


def test_same_seed_is_reproducible(client):
    pid = client.post("/api/v1/projects", json={"name": "Seed"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": "Оля: Повтор.\n", "fmt": "txt"})
    lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
    client.patch("/api/v1/projects/%s/lines/%s" % (pid, lid), json={"seed": 42})
    j1 = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid], "force": True}).json()
    assert _wait_job(client, j1["id"])["status"] == "done"
    a = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid)).content
    j2 = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid], "force": True}).json()
    assert _wait_job(client, j2["id"])["status"] == "done"
    b = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid)).content
    assert a == b


class SlowTTS(MockTTS):
    def __init__(self, delay: float = 0.25):
        super().__init__()
        self.delay = delay
        self.started = 0

    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        self.started += 1
        time.sleep(self.delay)
        return super().generate(request, dest)


def test_queue_cancel(data_dir):
    backend = SlowTTS(delay=0.3)
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=MockTransport(lambda u, h, b: {"choices": [{"message": {"content": "{}"}}], "usage": {}}),
        tts_backend=backend,
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Отмена"}).json()["id"]
        text = "\n".join("Герой: реплика номер %s длинная достаточно." % i for i in range(8))
        client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "project", "target_ids": []},
        ).json()
        time.sleep(0.15)
        cancelled = client.post("/api/v1/jobs/%s/cancel" % job["id"])
        assert cancelled.status_code == 200
        done = _wait_job(client, job["id"], timeout=10)
        assert done["status"] == "cancelled", done
        # Some lines may have been produced, but the job did not run to completion.
        assert done.get("progress", 1) < 1 or done["status"] == "cancelled"
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        ready = [ln for ln in lines if ln["status"] == "ready"]
        assert len(ready) < len(lines)
