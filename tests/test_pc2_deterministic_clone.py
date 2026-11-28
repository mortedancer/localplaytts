"""pc-run-fixes-2 #1 (BLOCKER from the PC run 27.11b): the torch deterministic mode broke
clone synthesis (torch 2.11: ``_unsafe_index found unexpected index type Float`` in the
Mimi reference encoder padding) and one failing line killed the whole job with a raw trace.

The real QwenTTS adapter and queue run; torch is a small stand-in module that behaves like
the real one for the global deterministic switch, and the model raises exactly the PC
error while that switch is on.
"""
from __future__ import annotations

import math
import random
import struct
import sys
import time
import types
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.config import _default_settings
from localplaytts.tts.qwen import QwenTTS
from localplaytts.xai.transport import MockTransport

PC_ERROR = "_unsafe_index found unexpected index type Float"


def speechlike(text: str, sr: int = 24000):
    rnd = random.Random(len(text))
    n = int(max(0.6, len(text) * 0.07) * sr)
    return [0.3 * (0.5 + 0.5 * math.sin(2 * math.pi * 4 * i / sr)) * math.sin(2 * math.pi * 160 * i / sr)
            + 0.02 * (rnd.random() - 0.5) for i in range(n)]


def _wav(path: Path, seconds: float = 4.0, sr: int = 24000) -> Path:
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 180 * i / sr)))
                               for i in range(int(sr * seconds))))
    return path


def _fake_torch():
    t = types.ModuleType("torch")
    t._det = False
    t._warn = False

    def use(flag, warn_only=False):
        t._det, t._warn = bool(flag), bool(warn_only) if flag else False

    t.use_deterministic_algorithms = use
    t.are_deterministic_algorithms_enabled = lambda: t._det
    t.is_deterministic_algorithms_warn_only_enabled = lambda: t._warn
    t.manual_seed = lambda s: None
    t.cuda = types.SimpleNamespace(is_available=lambda: False, manual_seed_all=lambda s: None)
    t.backends = types.SimpleNamespace(cudnn=types.SimpleNamespace(deterministic=False, benchmark=True))
    return t


class PcLikeModel:
    """generate_voice_clone fails like Mimi's F.pad(replicate) under deterministic mode."""

    def __init__(self, torch_mod, broken_texts=()):
        self.torch = torch_mod
        self.calls = []
        self.broken = set(broken_texts)

    def generate_voice_clone(self, text, language=None, ref_audio=None, ref_text=None, **kw):
        self.calls.append({"text": text, "det": self.torch._det})
        if text in self.broken:
            raise RuntimeError("CUDA error: device-side assert triggered\nTraceback (most recent call last):\n  File ...")
        if self.torch._det:
            raise RuntimeError(PC_ERROR)
        return [speechlike(text)], 24000


@pytest.fixture
def env(monkeypatch, tmp_path):
    torch_mod = _fake_torch()
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    monkeypatch.delenv("LOCALPLAYTTS_QWEN_DETERMINISTIC", raising=False)
    model = PcLikeModel(torch_mod)

    def fake_load(self, mode, size_key, repo):  # from_pretrained boundary only
        self._model = model

    monkeypatch.setattr(QwenTTS, "_load", fake_load)
    return types.SimpleNamespace(torch=torch_mod, model=model, tmp=tmp_path)


def _app(env, backend=None, **override):
    backend = backend or QwenTTS(model_size="1.7B")
    app = create_app(
        data_dir=env.tmp / "data",
        settings_override=dict({"tts_backend": "qwen"}, **override),
        xai_transport=MockTransport(lambda *a, **k: {"choices": [{"message": {"content": "{}"}}], "usage": {}}),
        tts_backend=backend,
    )
    return app, backend


def _project(client, env, text):
    pid = client.post("/api/v1/projects", json={"name": "Клон"}).json()["id"]
    client.post("/api/v1/projects/%s/import" % pid, data={"text": text, "fmt": "txt"})
    for ch in client.get("/api/v1/projects/%s/characters" % pid).json():
        with _wav(env.tmp / ("%s.wav" % ch["id"])).open("rb") as fh:
            r = client.post("/api/v1/projects/%s/characters/%s/reference" % (pid, ch["id"]),
                            files={"file": ("ref.wav", fh, "audio/wav")}, data={"transcript": "Это мой голос."})
            assert r.status_code == 200, r.text
    return pid


def _run(client, pid):
    ids = [l["id"] for l in client.get("/api/v1/projects/%s/lines" % pid).json() if l["line_type"] == "dialogue"]
    job = client.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": ids, "force": True}).json()
    body = {}
    for _ in range(300):
        body = client.get("/api/v1/jobs/%s" % job["id"]).json()
        if body.get("status") in {"done", "error", "cancelled"}:
            break
        time.sleep(0.03)
    return body, [client.get("/api/v1/projects/%s/lines/%s" % (pid, i)).json() for i in ids]


def test_default_is_off_and_clone_works(env):
    assert _default_settings()["qwen_deterministic"] is False
    assert QwenTTS().deterministic is False
    app, _ = _app(env)
    with TestClient(app) as client:
        assert client.get("/api/v1/settings").json()["qwen_deterministic"] is False
        pid = _project(client, env, "Кира: Слушаю тебя.\nФёдор: Иди сюда, я жду.\n")
        job, lines = _run(client, pid)
    assert job["status"] == "done", job
    assert all(l["status"] == "ready" for l in lines)
    assert env.model.calls and not any(c["det"] for c in env.model.calls)
    assert env.torch._det is False


def test_switch_applies_without_restart_and_clone_falls_back(env):
    app, backend = _app(env)
    with TestClient(app) as client:
        pid = _project(client, env, "Кира: Слушаю тебя.\n")
        assert client.patch("/api/v1/settings", json={"qwen_deterministic": True}).status_code == 200
        job, lines = _run(client, pid)
        # Same API process: the new setting reached the call (det=True on the first try) ...
        assert [c["det"] for c in env.model.calls] == [True, False]
        # ... the PC error did not break the line: the call was repeated without the mode.
        assert job["status"] == "done", job
        assert lines[0]["status"] == "ready"
        assert PC_ERROR in backend.last_determinism_fallback
        # The process-global torch switch is restored after every call.
        assert env.torch._det is False
        env.model.calls.clear()
        client.patch("/api/v1/settings", json={"qwen_deterministic": False})
        _run(client, pid)
        assert [c["det"] for c in env.model.calls] == [False]


def test_one_failing_line_does_not_kill_the_job(env):
    env.model.broken = {"Иди сюда, я жду."}
    app, _ = _app(env)
    with TestClient(app) as client:
        pid = _project(client, env, "Кира: Слушаю тебя.\nФёдор: Иди сюда, я жду.\nКира: Сейчас приду.\n")
        job, lines = _run(client, pid)
    assert [l["status"] for l in lines] == ["ready", "error", "ready"]
    err = lines[1]["params"]["tts_error"]
    assert err.startswith("Ошибка синтеза (RuntimeError): CUDA error: device-side assert triggered")
    assert "Traceback" not in err and "\n" not in err
    # pc-run-fixes-6 (do_utra #6): some lines done → «partial» with the failed lines listed
    assert job["status"] == "partial"
    assert "Ошибка синтеза в 1 репл." in job["error"] and "Traceback" not in job["error"]
    assert "готово 2 из 3" in job["message"]
    assert [f["line_id"] for f in job["failed_lines"]] == [lines[1]["id"]]
    assert job["failed_lines"][0]["kind"] == "error"
    assert len(job.get("produced_clip_ids") or []) == 2


def test_readable_error_for_the_pc_trace():
    from localplaytts.tts.generation_queue import readable_error

    text = readable_error(RuntimeError(PC_ERROR + "\n  File \"modeling_mimi.py\", line 284"))
    assert PC_ERROR in text and "Детерминированный режим torch" in text and "File" not in text
