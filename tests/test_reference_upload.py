from __future__ import annotations

import struct
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts.mock import MockTTS
from localplaytts.xai.transport import MockTransport

def _xai(*_a, **_k):
    return {"choices": [{"message": {"content": "{}"}}], "usage": {}}



def _pcm_wav(path: Path, seconds: float, sample_rate: int = 24000) -> Path:
    n = int(sample_rate * seconds)
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        # Quiet sine-ish pattern so ffmpeg/ffprobe accept it.
        frames = bytearray()
        for i in range(n):
            frames += struct.pack("<h", int(8000 * ((i % 40) / 40.0 - 0.5)))
        w.writeframes(bytes(frames))
    return path


def _client(data_dir: Path) -> TestClient:
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "mock"},
        xai_transport=MockTransport(_xai),
        tts_backend=MockTTS(),
    )
    return TestClient(app)


def _project_with_character(client: TestClient) -> tuple[str, str]:
    pid = client.post("/api/v1/projects", json={"name": "Голос"}).json()["id"]
    ch = client.post(
        "/api/v1/projects/%s/characters" % pid,
        json={"name": "Раневская", "voice_profile": {"mode": "clone"}},
    ).json()
    return pid, ch["id"]


def test_reference_upload_accepts_5s_and_stores_path(data_dir, tmp_path):
    wav = _pcm_wav(tmp_path / "ok.wav", 5.0)
    with _client(data_dir) as client:
        pid, cid = _project_with_character(client)
        with wav.open("rb") as fh:
            res = client.post(
                "/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                files={"file": ("ref.wav", fh, "audio/wav")},
                data={"transcript": "Привет, это референс."},
            )
        assert res.status_code == 200, res.text
        body = res.json()
        vp = body["voice_profile"]
        assert vp["reference_audio_path"]
        assert vp.get("reference_transcript") == "Привет, это референс."
        assert vp.get("mode") == "clone"
        got = client.get("/api/v1/projects/%s/characters/%s/reference" % (pid, cid))
        assert got.status_code == 200
        assert got.headers["content-type"].startswith("audio/")
        assert len(got.content) > 1000


def test_reference_upload_rejects_1s(data_dir, tmp_path):
    wav = _pcm_wav(tmp_path / "short.wav", 1.0)
    with _client(data_dir) as client:
        pid, cid = _project_with_character(client)
        with wav.open("rb") as fh:
            res = client.post(
                "/api/v1/projects/%s/characters/%s/reference" % (pid, cid),
                files={"file": ("short.wav", fh, "audio/wav")},
            )
        assert res.status_code == 422, res.text
        character = client.get("/api/v1/projects/%s/characters/%s" % (pid, cid)).json()
        assert not (character.get("voice_profile") or {}).get("reference_audio_path")
