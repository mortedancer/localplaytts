from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.base import TTSRequest, TTSResult
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport

def _xai(*_a, **_k):
    return {"choices": [{"message": {"content": "{}"}}], "usage": {}}



def _wait_job(client: TestClient, job_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = client.get("/api/v1/jobs/%s" % job_id).json()
        if last.get("status") in {"done", "error", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


class SlowTTS(MockTTS):
    def __init__(self, delay: float = 0.25):
        super().__init__()
        self.delay = delay

    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        time.sleep(self.delay)
        return super().generate(request, dest)


def _app(data_dir: Path, backend=None):
    return create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=MockTransport(_xai),
        tts_backend=backend or MockTTS(),
    )


def test_pause_blocks_new_jobs_until_resume(data_dir):
    backend = SlowTTS(delay=0.2)
    with TestClient(_app(data_dir, backend)) as client:
        paused = client.post("/api/v1/queue/pause")
        assert paused.status_code == 200, paused.text
        assert paused.json()["paused"] is True

        pid = client.post("/api/v1/projects", json={"name": "Пауза"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: Длинная достаточно реплика для синтеза.\n", "fmt": "txt"},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        time.sleep(0.4)
        mid = client.get("/api/v1/jobs/%s" % job["id"]).json()
        assert mid["status"] == "queued", mid
        state = client.get("/api/v1/queue/state").json()
        assert state["paused"] is True
        assert state["queued"] >= 1

        resumed = client.post("/api/v1/queue/resume")
        assert resumed.status_code == 200
        assert resumed.json()["paused"] is False
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done


def test_retry_creates_a_new_force_job(data_dir):
    backend = MockTTS()
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Повтор"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Оля: Повтори меня, пожалуйста.\n", "fmt": "txt"},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        first = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        assert _wait_job(client, first["id"])["status"] == "done"
        retried = client.post("/api/v1/jobs/%s/retry" % first["id"])
        assert retried.status_code == 200, retried.text
        body = retried.json()
        assert body["id"] != first["id"]
        assert body.get("force") in (1, True, "1")
        assert body["scope"] == "line"
        done = _wait_job(client, body["id"])
        assert done["status"] == "done", done
        jobs = client.get("/api/v1/projects/%s/jobs" % pid).json()
        assert len(jobs) >= 2


def test_line_params_reach_mock_tts(data_dir):
    backend = MockTTS()
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Параметры"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Иван: Проверка параметров синтеза.\n", "fmt": "txt"},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lid),
            json={
                "params": {
                    "instruct": "говори шёпотом",
                    "temperature": 0.42,
                    "top_p": 0.77,
                    "speed": 1.15,
                    "seed": 99,
                },
                "seed": 99,
            },
        )
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid], "force": True},
        ).json()
        assert _wait_job(client, job["id"])["status"] == "done"
        req = backend.last_request
        assert req is not None
        assert req.instruct == "говори шёпотом"
        assert req.temperature == 0.42
        assert req.top_p == 0.77
        assert req.rate == 1.15
        assert req.seed == 99
