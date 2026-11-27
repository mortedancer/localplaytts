from __future__ import annotations

import math
from pathlib import Path

from localplaytts.audio.wavutil import write_pcm16_mono


def _tone(path: Path, freq: float = 440.0, seconds: float = 0.25, sr: int = 24000, amp: float = 0.4) -> None:
    n = int(sr * seconds)
    samples = [int(amp * 32767 * math.sin(2 * math.pi * freq * i / sr)) for i in range(n)]
    write_pcm16_mono(path, samples, sr)


def _pid(client, name="КлипАудио"):
    return client.post("/api/v1/projects", json={"name": name}).json()["id"]


def test_clip_audio_from_clip_path(client, data_dir):
    pid = _pid(client)
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "sfx", "name": "FX"}).json()
    audio = data_dir / "projects" / pid / "audio" / "clips" / "direct.wav"
    _tone(audio, 330)
    clip = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "прямой", "start_time": 0, "duration": 0.25, "audio_path": "audio/clips/direct.wav"},
    ).json()
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip["id"]))
    assert res.status_code == 200, res.text
    assert res.content[:4] == b"RIFF"
    assert res.headers["content-type"].startswith("audio/wav")


def test_clip_audio_falls_back_to_line(client, data_dir):
    pid = _pid(client, "КлипРеплика")
    client.post(
        "/api/v1/projects/%s/import" % pid,
        data={"text": "Иван: Одна фраза для файла.\n", "fmt": "txt"},
    )
    job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "project", "target_ids": []}).json()
    import time
    body = {}
    for _ in range(80):
        body = client.get("/api/v1/jobs/%s" % job["id"]).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            break
        time.sleep(0.05)
    assert body.get("status") == "done"
    lines = client.get("/api/v1/projects/%s/lines" % pid).json()
    line = next(ln for ln in lines if ln.get("audio_path"))
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "sfx", "name": "Другая"}).json()
    clip = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "из реплики", "start_time": 0, "duration": 1, "line_id": line["id"]},
    ).json()
    assert not clip.get("audio_path")
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip["id"]))
    assert res.status_code == 200, res.text
    assert res.content[:4] == b"RIFF"


def test_clip_audio_falls_back_to_track(client, data_dir):
    pid = _pid(client, "КлипТрек")
    audio = data_dir / "projects" / pid / "audio" / "clips" / "track.wav"
    _tone(audio, 550)
    tr = client.post(
        "/api/v1/projects/%s/tracks" % pid,
        json={"type": "music", "name": "Музыка", "audio_path": "audio/clips/track.wav"},
    ).json()
    clip = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "без своего файла", "start_time": 0, "duration": 0.25},
    ).json()
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip["id"]))
    assert res.status_code == 200, res.text
    assert res.content[:4] == b"RIFF"


def test_clip_audio_404_when_missing(client):
    pid = _pid(client, "КлипНетФайла")
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "sfx"}).json()
    clip = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "пусто", "start_time": 0, "duration": 1, "audio_path": "audio/clips/nope.wav"},
    ).json()
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip["id"]))
    assert res.status_code == 404


def test_clip_audio_rejects_path_escape(client, data_dir):
    pid = _pid(client, "КлипОбход")
    secret = data_dir / "secret.wav"
    _tone(secret, 120)
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "sfx"}).json()
    clip = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "обход", "start_time": 0, "duration": 0.25, "audio_path": "../../secret.wav"},
    ).json()
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip["id"]))
    assert res.status_code == 404
    # Absolute path outside the project is also rejected.
    clip2 = client.post(
        "/api/v1/projects/%s/tracks/%s/clips" % (pid, tr["id"]),
        json={"name": "абс", "start_time": 0, "duration": 0.25, "audio_path": str(secret)},
    ).json()
    res2 = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, clip2["id"]))
    assert res2.status_code == 404


def test_clip_audio_unknown_clip(client):
    pid = _pid(client, "КлипНет")
    res = client.get("/api/v1/projects/%s/clips/%s/audio" % (pid, "missing-id"))
    assert res.status_code == 404
