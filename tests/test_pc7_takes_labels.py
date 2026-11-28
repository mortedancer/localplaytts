"""pc-run-fixes-7 D6: «Дубли» say what each take is (engine, voice, generation tempo, source)
and a take can carry a user label. MOCK ONLY."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS


def _wait(c, pid):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if jobs and all(j["status"] in ("done", "error", "cancelled", "partial") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError("queue did not finish")


def test_takes_carry_engine_voice_tempo_source_and_a_label(data_dir):
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid = c.post("/api/v1/projects", json={"name": "Дубли"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": "Сцена 1\nАнна: Доброе утро, как спалось?\n", "fmt": "txt"})
        line = next(ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json() if ln["character_id"])
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]]})
        _wait(c, pid)
        cur = next(x for x in c.get("/api/v1/projects/%s/lines" % pid).json() if x["id"] == line["id"])
        c.patch("/api/v1/projects/%s/lines/%s" % (pid, line["id"]), json={"params": dict(cur["params"], rate=1.5)})
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]], "force": True})
        _wait(c, pid)
        ln = next(x for x in c.get("/api/v1/projects/%s/lines" % pid).json() if x["id"] == line["id"])
        takes = ln["params"]["takes"]
        assert len(takes) == 2
        new, old = takes
        assert new["engine"] == "mock" and new["source"] in ("generation", "cache") and new["rate"] == 1.5
        assert old["engine"] == "mock" and old.get("rate") in (None, 1.0)
        r = c.patch("/api/v1/projects/%s/lines/%s/takes" % (pid, line["id"]), json={"audio_path": old["audio_path"], "label": "  ровнее  "})
        assert r.status_code == 200
        assert r.json()["params"]["takes"][1]["label"] == "ровнее"
        assert r.json()["audio_path"] == ln["audio_path"]                     # the current take is not changed
        r = c.patch("/api/v1/projects/%s/lines/%s/takes" % (pid, line["id"]), json={"audio_path": old["audio_path"], "label": ""})
        assert "label" not in r.json()["params"]["takes"][1]
        assert c.patch("/api/v1/projects/%s/lines/%s/takes" % (pid, line["id"]),
                       json={"audio_path": "audio/clips/nope.wav", "label": "x"}).status_code == 404
