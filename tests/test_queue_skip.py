"""Queue integration: skip unpronounceable lines; strip stress without a LoRA."""
from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport

# pc-run-fixes-10 (review): the tracked copy, not a box-only absolute path (fails on Windows)
FIXTURE = Path(__file__).parent / "fixtures" / "xai_full_vishnevy_sad_fixture.json"
ACUTE = "\u0301"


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


def _app(data_dir: Path, backend=None, settings=None):
    override = {"tts_backend": "mock"}
    if settings:
        override.update(settings)
    return create_app(
        data_dir=data_dir,
        settings_override=override,
        xai_transport=MockTransport(_xai),
        tts_backend=backend or MockTTS(),
    )


def _fixture_marked() -> list[str]:
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    content = json.loads(fx["response"]["choices"][0]["message"]["content"])
    return [ln["marked_text"] for ln in content["lines"]]


def test_unpronounceable_lines_are_skipped_and_not_enqueued(data_dir):
    backend = MockTTS()
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Пропуск"}).json()["id"]
        script = (
            "Герой: Есть что сказать вслух.\n"
            "Герой: ...\n"
            "Герой: заглушка ремарки\n"
            "Герой: Дуняша.\n"
            "Герой: только имя\n"
        )
        client.post("/api/v1/projects/%s/import" % pid, data={"text": script, "fmt": "txt"})
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        assert len(lines) >= 5
        fixture = _fixture_marked()
        # Patch: one normal line, punctuation, fixture stage (line 12), name-only, long stage (line 5)
        payloads = [
            {"marked_text": "Герой. Есть что сказать вслух."},
            {"marked_text": "..."},
            {"marked_text": fixture[11]},  # line 12 in the live run
            {"marked_text": "Герой."},
            {"marked_text": fixture[4]},  # line 5
        ]
        for line, body in zip(lines, payloads):
            r = client.patch("/api/v1/projects/%s/lines/%s" % (pid, line["id"]), json=body)
            assert r.status_code == 200, r.text

        before = list(backend.requests)
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "project", "target_ids": []},
        ).json()
        assert job["status"] != "error", job
        # Unpronounceable lines must not sit in the job target list.
        assert job["status"] in {"queued", "running", "done"}
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done
        # Only the first (speakable) line is a target.
        assert done.get("target_ids") == [lines[0]["id"]], done

        refreshed = client.get("/api/v1/projects/%s/lines" % pid).json()
        by_id = {ln["id"]: ln for ln in refreshed}
        assert by_id[lines[0]["id"]]["status"] == "ready"
        for lid in (lines[1]["id"], lines[2]["id"], lines[3]["id"], lines[4]["id"]):
            assert by_id[lid]["status"] == "skipped", by_id[lid]
            assert not by_id[lid].get("audio_path")

        new_reqs = backend.requests[len(before):]
        assert len(new_reqs) >= 1
        for req in new_reqs:
            text = req.text or ""
            assert "stage_direction" not in text.lower()
            assert "Епиходов с букетом" not in text


def test_all_unpronounceable_job_finishes_without_tts(data_dir):
    backend = MockTTS()
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Тишина"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: заглушка\n", "fmt": "txt"},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lid),
            json={"marked_text": "[stage_direction: Дуняша входит, подаёт Лопахину квас.]"},
        )
        before = len(backend.requests)
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        assert job["status"] == "done", job
        assert job["message"] == "пропущено: нечего произносить"
        assert job.get("produced_clip_ids") in (None, [], "")
        line = client.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()
        assert line["status"] == "skipped"
        assert len(backend.requests) == before


def test_heading_and_stage_types_are_skipped(data_dir):
    backend = MockTTS()
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Типы"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: Реплика одна.\nГерой: Реплика две.\n", "fmt": "txt"},
        )
        lines = client.get("/api/v1/projects/%s/lines" % pid).json()
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lines[1]["id"]),
            json={"line_type": "stage"},
        )
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "project", "target_ids": []},
        ).json()
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done
        refreshed = {ln["id"]: ln for ln in client.get("/api/v1/projects/%s/lines" % pid).json()}
        assert refreshed[lines[0]["id"]]["status"] == "ready"
        assert refreshed[lines[1]["id"]]["status"] == "skipped"


def test_custom_voice_without_lora_strips_stress(data_dir):
    backend = MockTTS()
    stressed = "Дуня" + ACUTE + "ша, замо" + ACUTE + "к и зам+ок."
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Ударения"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: текст\n", "fmt": "txt"},
        )
        chars = client.get("/api/v1/projects/%s/characters" % pid).json()
        assert chars
        client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, chars[0]["id"]),
            json={"voice_profile": {"mode": "custom_voice", "qwen_speaker": "Ryan"}},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lid),
            json={"marked_text": stressed},
        )
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done
        assert backend.last_request is not None
        sent = backend.last_request.text
        assert ACUTE not in sent, sent
        assert "+о" not in sent and "+о" not in (sent or "")
        assert "замок" in sent
        assert "Дуняша" in sent


def test_clone_with_lora_keeps_stress(data_dir):
    backend = MockTTS()
    stressed = "Дуня" + ACUTE + "ша, замо" + ACUTE + "к."
    lora = data_dir / "fake-stress-lora"
    lora.mkdir()
    app = _app(data_dir, backend, settings={"qwen_stress_lora_path": str(lora)})
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "LoRA"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: текст\n", "fmt": "txt"},
        )
        chars = client.get("/api/v1/projects/%s/characters" % pid).json()
        client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, chars[0]["id"]),
            json={"voice_profile": {"mode": "clone"}},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lid),
            json={"marked_text": stressed},
        )
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done
        sent = backend.last_request.text
        assert "Дуня" + ACUTE + "ша" in sent, sent
        assert "замо" + ACUTE + "к" in sent


def test_clone_without_lora_strips_stress(data_dir):
    backend = MockTTS()
    stressed = "Это Дуня" + ACUTE + "ша."
    with TestClient(_app(data_dir, backend)) as client:
        pid = client.post("/api/v1/projects", json={"name": "Clone без LoRA"}).json()["id"]
        client.post(
            "/api/v1/projects/%s/import" % pid,
            data={"text": "Герой: текст\n", "fmt": "txt"},
        )
        chars = client.get("/api/v1/projects/%s/characters" % pid).json()
        client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, chars[0]["id"]),
            json={"voice_profile": {"mode": "Base clone"}},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        client.patch(
            "/api/v1/projects/%s/lines/%s" % (pid, lid),
            json={"marked_text": stressed},
        )
        job = client.post(
            "/api/v1/projects/%s/generate" % pid,
            json={"scope": "line", "target_ids": [lid]},
        ).json()
        done = _wait_job(client, job["id"])
        assert done["status"] == "done", done
        assert ACUTE not in backend.last_request.text
