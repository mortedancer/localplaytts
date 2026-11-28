"""ui-integration: regenerating a line gives a new audio_path (timeline cache bust) and keeps the old take (pc-run-fixes-6: up to 5)."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport


def _xai(*_a, **_k):
    return {"choices": [{"message": {"content": "{}"}}], "usage": {}}


def _wait(client, job_id, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get("/api/v1/jobs/%s" % job_id).json()
        if s.get("status") in {"done", "error", "cancelled"}:
            return s
        time.sleep(0.05)
    raise AssertionError("job timeout")


def test_regenerate_changes_audio_path_and_clip_follows(data_dir):
    app = create_app(data_dir=data_dir, settings_override={"tts_backend": "mock"},
                     xai_transport=MockTransport(_xai), tts_backend=MockTTS())
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Версии"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid,
                    data={"text": "Анна: Первая реплика для проверки версий.\n", "fmt": "txt"})
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]}).json()
        assert _wait(client, job["id"])["status"] == "done"
        first = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["audio_path"]
        assert first.startswith("audio/clips/%s_" % lid)
        proj_dir = data_dir / "projects" / pid
        assert (proj_dir / first).is_file()

        job2 = client.post("/api/v1/projects/%s/generate" % pid,
                           json={"scope": "line", "target_ids": [lid], "force": True}).json()
        assert _wait(client, job2["id"])["status"] == "done"
        second = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["audio_path"]
        assert second != first
        assert (proj_dir / second).is_file()
        # pc-run-fixes-6: the previous take is kept (up to 5 takes) so it can be picked again
        assert (proj_dir / first).is_file(), "previous take is kept"
        takes = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["params"]["takes"]
        assert [t["audio_path"] for t in takes] == [second, first]

        tracks = client.get("/api/v1/projects/%s/tracks" % pid).json()
        clip_paths = [c.get("audio_path") for t in tracks for c in (t.get("clips") or []) if c.get("line_id") == lid]
        assert clip_paths == [second]
        audio = client.get("/api/v1/projects/%s/lines/%s/audio" % (pid, lid))
        assert audio.status_code == 200 and audio.content[:4] == b"RIFF"


def test_pan_law_matches_web_audio_stereo_panner():
    """Clip panner = mono equal-power; track panner = Web Audio stereo law (unity at centre)."""
    import math
    from localplaytts.export.render import combined_pan_gains
    l, r = combined_pan_gains(0.0, 0.0)
    assert abs(l - math.sqrt(0.5)) < 1e-9 and abs(r - math.sqrt(0.5)) < 1e-9
    l, r = combined_pan_gains(0.0, -1.0)  # track hard left folds the right channel into the left
    assert abs(l - 2 * math.sqrt(0.5)) < 1e-9 and abs(r) < 1e-9
    l, r = combined_pan_gains(-1.0, 0.0)
    assert abs(l - 1.0) < 1e-9 and abs(r) < 1e-9
    l, r = combined_pan_gains(0.0, 1.0)
    assert abs(l) < 1e-9 and abs(r - 2 * math.sqrt(0.5)) < 1e-9


def test_strip_spoken_remarks_finding_10():
    from localplaytts.tts.textprep import strip_spoken_remarks
    names = ["Дуняша", "Лопахин", "Епиходов"]
    assert strip_spoken_remarks("Не могу одобрить нашего климата. (Вздыхает.) Не могу.", names) == "Не могу одобрить нашего климата. Не могу."
    assert strip_spoken_remarks("[спо́койно] Дуня́ша. А собаки всю ночь не спали.", names) == "[спо́койно] А собаки всю ночь не спали."
    assert strip_spoken_remarks("Лопахин (прислушивается): Нет, ничего.", names) == "Нет, ничего."
    assert strip_spoken_remarks("Нет. Я не пойду.", names) == "Нет. Я не пойду."
    assert strip_spoken_remarks("Что ты, Дуняша, такая... [пауза:0.5] Ну?", names) == "Что ты, Дуняша, такая... [пауза:0.5] Ну?"
    assert strip_spoken_remarks("[stage_direction: уходит] Прощайте.", names) == "Прощайте."
    assert strip_spoken_remarks("Дуняша.", names) == "Дуняша."
