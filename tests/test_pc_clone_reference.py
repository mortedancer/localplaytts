"""pc-run-fixes #1: clone reference must resolve against the data dir, not the cwd.

The real QwenTTS adapter runs: queue -> QwenTTS.generate -> _dispatch -> the
model's ``generate_voice_clone``. Only the model object (what
``Qwen3TTSModel.from_pretrained`` would return) is a stub; it opens ``ref_audio``
exactly like qwen-tts does (``open`` relative to the process cwd), so a
relative path fails here the same way it failed on the PC (0/18).
"""
from __future__ import annotations

import math
import random
import struct
import time
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.storage.migrate_paths import migrate_media_paths
from localplaytts.storage.repo import AppStore
from localplaytts.paths import DataLayout, resolve_media_path, store_media_path
from localplaytts.tts.qwen import QwenTTS
from localplaytts.xai.transport import MockTransport


def _xai(*_a, **_k):
    return {"choices": [{"message": {"content": "{}"}}], "usage": {}}


def _pcm_wav(path: Path, seconds: float, sample_rate: int = 24000) -> Path:
    n = int(sample_rate * seconds)
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n):
            frames += struct.pack("<h", int(8000 * math.sin(2 * math.pi * 180 * i / sample_rate)))
        w.writeframes(bytes(frames))
    return path


def speechlike(text: str, sr: int = 24000, sec_per_char: float = 0.07):
    """Deterministic speech-shaped float audio: syllable-rate AM over a voiced tone."""
    rnd = random.Random(len(text))
    n = int(max(0.6, len(text) * sec_per_char) * sr)
    out = []
    for i in range(n):
        t = i / sr
        env = 0.5 + 0.5 * math.sin(2 * math.pi * 4.0 * t)
        out.append(0.3 * env * math.sin(2 * math.pi * 160 * t) + 0.02 * (rnd.random() - 0.5))
    return out


class FakeQwenModel:
    """Stands in for Qwen3TTSModel at the model-call boundary only."""

    def __init__(self):
        self.calls = []

    def generate_voice_clone(self, text, language=None, ref_audio=None, ref_text=None, **kw):
        # qwen-tts loads the reference with a plain open() -> cwd-relative.
        with open(ref_audio, "rb") as fh:
            head = fh.read(4)
        assert head == b"RIFF"
        self.calls.append({"text": text, "ref_audio": ref_audio, "ref_text": ref_text, **kw})
        return [speechlike(text)], 24000


@pytest.fixture
def qwen_with_fake_model(monkeypatch):
    fake = FakeQwenModel()

    def fake_load(self, mode, size_key, repo):  # from_pretrained boundary
        self._model = fake

    monkeypatch.setattr(QwenTTS, "_load", fake_load)
    backend = QwenTTS(model_size="1.7B", stress_lora_path="")
    return backend, fake


def _wait(client, job_id, timeout=15.0):
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = client.get("/api/v1/jobs/%s" % job_id).json()
        if last.get("status") in {"done", "error", "cancelled"}:
            return last
        time.sleep(0.05)
    return last


def test_clone_from_ui_upload_works_from_another_cwd(tmp_path, monkeypatch, qwen_with_fake_model):
    backend, fake = qwen_with_fake_model
    data_dir = tmp_path / "data"
    elsewhere = tmp_path / "somewhere_else"
    elsewhere.mkdir()
    ref = _pcm_wav(tmp_path / "ref.wav", 5.0)
    app = create_app(
        data_dir=data_dir,
        settings_override={"tts_backend": "qwen", "tts_retry_attempts": 1},
        xai_transport=MockTransport(_xai),
        tts_backend=backend,
    )
    # The API process runs from a different folder than the data dir (as on the PC).
    monkeypatch.chdir(elsewhere)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Клон"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Лопахин: Отстань. Надоел.\n", "fmt": "txt"})
        ch = client.get("/api/v1/projects/%s/characters" % pid).json()[0]
        with ref.open("rb") as fh:
            up = client.post(
                "/api/v1/projects/%s/characters/%s/reference" % (pid, ch["id"]),
                files={"file": ("ref.wav", fh, "audio/wav")},
                data={"transcript": "Это мой голос."},
            )
        assert up.status_code == 200, up.text
        stored = up.json()["voice_profile"]["reference_audio_path"]
        # Stored form stays project-relative, posix.
        assert stored == "audio/reference/%s.wav" % ch["id"]
        assert not (elsewhere / stored).exists()
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]}).json()
        done = _wait(client, job["id"])
        assert done["status"] == "done", done
        line = client.get("/api/v1/projects/%s/lines/%s" % (pid, lid)).json()
        assert line["status"] == "ready"
    assert len(fake.calls) >= 1
    used = Path(fake.calls[0]["ref_audio"])
    assert used.is_absolute()
    assert used == (data_dir / "projects" / pid / stored)
    assert fake.calls[0]["ref_text"] == "Это мой голос."


def test_missing_reference_is_a_readable_error(tmp_path, monkeypatch, qwen_with_fake_model):
    backend, fake = qwen_with_fake_model
    app = create_app(
        data_dir=tmp_path / "data",
        settings_override={"tts_backend": "qwen"},
        xai_transport=MockTransport(_xai),
        tts_backend=backend,
    )
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Нет файла"}).json()["id"]
        client.post("/api/v1/projects/%s/import" % pid, data={"text": "Лопахин: Текст реплики.\n", "fmt": "txt"})
        ch = client.get("/api/v1/projects/%s/characters" % pid).json()[0]
        client.patch(
            "/api/v1/projects/%s/characters/%s" % (pid, ch["id"]),
            json={"voice_profile": {"mode": "clone", "reference_audio_path": "audio/reference/nope.wav"}},
        )
        lid = client.get("/api/v1/projects/%s/lines" % pid).json()[0]["id"]
        job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [lid]}).json()
        done = _wait(client, job["id"])
    assert done["status"] == "error"
    assert "Reference file not found" in (done.get("error") or "")
    assert "FileNotFoundError" not in (done.get("error") or "")
    assert fake.calls == []


def test_startup_migration_is_idempotent(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    layout = DataLayout(data_dir)
    store = AppStore(layout)
    proj = store.create_project("Миграция")
    pid = proj["id"]
    layout.ensure_project(pid)
    pdir = layout.project_dir(pid)
    (pdir / "audio" / "reference").mkdir(parents=True, exist_ok=True)
    _pcm_wav(pdir / "audio" / "reference" / "a.wav", 3.2)
    _pcm_wav(pdir / "audio" / "reference" / "b.wav", 3.2)
    # Legacy workaround from the PC run: path relative to the repo/cwd.
    repo = tmp_path / "repo"
    (repo / "data" / "smoke").mkdir(parents=True)
    legacy = _pcm_wav(repo / "data" / "smoke" / "e2e_base_clone.wav", 3.2)
    a = store.add_character(pid, "А", voice_profile={"mode": "clone", "reference_audio_path": "audio\\reference\\a.wav"})
    b = store.add_character(pid, "Б", voice_profile={"mode": "clone", "reference_audio_path": str((pdir / "audio" / "reference" / "b.wav").resolve())})
    c = store.add_character(pid, "В", voice_profile={"mode": "clone", "reference_audio_path": "data\\smoke\\e2e_base_clone.wav"})
    d = store.add_character(pid, "Г", voice_profile={"mode": "clone", "reference_audio_path": "audio/reference/a.wav"})

    first = migrate_media_paths(store, cwd=repo)
    by_char = {x["character_id"]: x["new"] for x in first}
    assert by_char[a["id"]] == "audio/reference/a.wav"
    assert by_char[b["id"]] == "audio/reference/b.wav"
    assert Path(by_char[c["id"]]) == legacy.resolve()
    assert d["id"] not in by_char  # already canonical
    assert migrate_media_paths(store, cwd=repo) == []  # idempotent
    # Every stored reference now resolves to a real file from any cwd.
    monkeypatch.chdir(tmp_path)
    for ch in store.list_characters(pid):
        p = resolve_media_path(layout, pid, ch["voice_profile"]["reference_audio_path"])
        assert p is not None and p.is_file(), ch
    store.close()


def test_store_media_path_roundtrip(tmp_path):
    layout = DataLayout(tmp_path / "data")
    pdir = layout.project_dir("p1")
    (pdir / "audio").mkdir(parents=True)
    inside = pdir / "audio" / "x.wav"
    inside.write_bytes(b"RIFF")
    assert store_media_path(layout, "p1", inside) == "audio/x.wav"
    outside = tmp_path / "y.wav"
    outside.write_bytes(b"RIFF")
    assert Path(store_media_path(layout, "p1", outside)).is_absolute()
    assert resolve_media_path(layout, "p1", "audio\\x.wav") == inside
    assert resolve_media_path(layout, "p1", None) is None
