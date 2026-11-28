"""Yuzi #2: «Перепроверить» a voiced scene — the generation check on the audio as it is."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio.wavutil import write_pcm16_mono
from localplaytts.tts.mock import MockTTS


def _wait(c, url, key="state", done=("done",)):
    end = time.monotonic() + 30
    while time.monotonic() < end:
        r = c.get(url).json()
        if isinstance(r, list):
            if r and all(j["status"] in ("done", "error", "cancelled", "partial") for j in r):
                return r
        elif r.get(key) in done:
            return r
        time.sleep(0.05)
    raise AssertionError("timeout " + url)


def test_recheck_marks_silent_take_and_clears_after_fix(data_dir):
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        pid = c.post("/api/v1/projects", json={"name": "Кухня"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": "Сцена 1\nАнна: Доброе утро, как спалось сегодня?\nБорис: Спал как убитый до самого обеда.\n", "fmt": "txt"})
        for ch in c.get("/api/v1/projects/%s/characters" % pid).json():
            c.patch("/api/v1/projects/%s/characters/%s" % (pid, ch["id"]), json={"voice_profile": {"mode": "custom_voice", "qwen_speaker": "Ryan"}})
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []})
        _wait(c, "/api/v1/projects/%s/jobs" % pid)
        lines = c.get("/api/v1/projects/%s/lines" % pid).json()
        voiced = [l for l in lines if l.get("audio_path")]
        assert len(voiced) == 2
        # spoil one take on disk: 2 s of silence
        bad = voiced[1]
        path = data_dir / "projects" / pid / bad["audio_path"]
        if not path.exists():
            path = next(data_dir.rglob(bad["audio_path"].split("/")[-1]))
        original = path.read_bytes()
        write_pcm16_mono(path, [0.0] * 48000, 24000)
        st = c.post("/api/v1/projects/%s/recheck" % pid, json={}).json()
        assert st["total"] == 2
        st = _wait(c, "/api/v1/projects/%s/recheck" % pid)
        assert st["done"] == 2 and [s["line_id"] for s in st["suspects"]] == [bad["id"]]
        got = {l["id"]: l for l in c.get("/api/v1/projects/%s/lines" % pid).json()}
        assert got[bad["id"]]["params"]["garble_suspect"]["reason"]
        assert got[bad["id"]]["status"] == "ready"  # audio and status are kept
        assert "garble_suspect" not in (got[voiced[0]["id"]]["params"] or {})
        # fixed take → the mark goes away; only the given lines are checked
        path.write_bytes(original)
        c.post("/api/v1/projects/%s/recheck" % pid, json={"line_ids": [bad["id"]]})
        st = _wait(c, "/api/v1/projects/%s/recheck" % pid)
        assert st["total"] == 1 and st["suspects"] == []
        got = {l["id"]: l for l in c.get("/api/v1/projects/%s/lines" % pid).json()}
        assert "garble_suspect" not in got[bad["id"]]["params"]


def test_recheck_unknown_project_404(data_dir):
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})) as c:
        assert c.post("/api/v1/projects/nope/recheck", json={}).status_code == 404
        assert c.get("/api/v1/projects/nope/recheck").json()["state"] == "idle"
