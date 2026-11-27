"""Upload wav/mp3/flac onto a music/SFX/atmosphere track; ffmpeg → 24 kHz wav."""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from localplaytts.audio.wavutil import write_pcm16_mono, generate_mock_tone


def _make_wav(path: Path, seconds: float = 0.4, rate: int = 16000) -> None:
    samples = generate_mock_tone("tone", 1, rate, seconds)
    write_pcm16_mono(path, samples, rate)


def _wav_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as wf:
        return wf.getframerate()


def test_upload_wav_becomes_24k_clip(client, tmp_path, data_dir):
    pid = client.post("/api/v1/projects", json={"name": "Загрузка"}).json()["id"]
    track = client.post(
        "/api/v1/projects/%s/tracks" % pid,
        json={"type": "music", "name": "Музыка"},
    )
    assert track.status_code == 201, track.text
    tid = track.json()["id"]
    src = tmp_path / "night.wav"
    _make_wav(src, seconds=0.5, rate=16000)
    res = client.post(
        "/api/v1/projects/%s/tracks/%s/clips/upload" % (pid, tid),
        files={"file": ("Ночь в усадьбе.wav", src.read_bytes(), "audio/wav")},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["track_id"] == tid
    assert body["name"] == "Ночь в усадьбе.wav"
    assert body["audio_path"] and body["audio_path"].endswith(".wav")
    assert abs(float(body["duration"]) - 0.5) < 0.05
    stored = Path(data_dir) / "projects" / pid / body["audio_path"]
    assert stored.is_file()
    assert _wav_rate(stored) == 24000


def test_upload_mp3_and_reject_voice_track(client, tmp_path):
    if not shutil.which("ffmpeg"):
        return
    pid = client.post("/api/v1/projects", json={"name": "MP3"}).json()["id"]
    voice = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "voice", "name": "Голос"})
    assert voice.status_code == 201
    src_wav = tmp_path / "a.wav"
    _make_wav(src_wav, seconds=0.3, rate=22050)
    mp3 = tmp_path / "a.mp3"
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src_wav), str(mp3)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    bad = client.post(
        "/api/v1/projects/%s/tracks/%s/clips/upload" % (pid, voice.json()["id"]),
        files={"file": ("a.mp3", mp3.read_bytes(), "audio/mpeg")},
    )
    assert bad.status_code == 400

    sfx = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "sfx", "name": "SFX"}).json()
    ok = client.post(
        "/api/v1/projects/%s/tracks/%s/clips/upload" % (pid, sfx["id"]),
        files={"file": ("ветер.mp3", mp3.read_bytes(), "audio/mpeg")},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["name"] == "ветер.mp3"
    assert float(ok.json()["duration"]) > 0.2


def test_upload_rejects_unknown_type(client, tmp_path):
    pid = client.post("/api/v1/projects", json={"name": "Тип"}).json()["id"]
    tr = client.post("/api/v1/projects/%s/tracks" % pid, json={"type": "atmosphere", "name": "Атмосфера"}).json()
    res = client.post(
        "/api/v1/projects/%s/tracks/%s/clips/upload" % (pid, tr["id"]),
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert res.status_code == 400
