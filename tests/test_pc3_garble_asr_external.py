"""pc-run-fixes-3 #3: the garble ASR tier must not stay off silently.

On the PC the app venv has no faster_whisper (only C:\\pys\\Python310 has it). The status
and doctor now say so, and ``tts_garble_asr_python`` runs ASR in that external python as
a subprocess worker. Here the «external python» is this interpreter with a FAKE
faster_whisper on PYTHONPATH — no packages, no models.
"""
from __future__ import annotations

import array
import math
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.ops.context import ManageContext
from localplaytts.ops import doctor
from localplaytts.tts import garble
from localplaytts.tts.garble import asr_status, garble_problem
from localplaytts.tts.mock import MockTTS

SR = 24000


def _tone(seconds=1.2):
    out = []
    for i in range(int(seconds * SR)):
        t = i / SR
        f0 = 140 + 20 * math.sin(2 * math.pi * 2 * t)
        out.append(int(8000 * sum(math.sin(k * 2 * math.pi * f0 * t) / k for k in (1, 2, 3)) / 1.9))
    return array.array("h", out)


@pytest.fixture(autouse=True)
def _clean():
    garble.reset_state()
    yield
    garble.reset_state()


@pytest.fixture
def fake_whisper(tmp_path, monkeypatch):
    pkg = tmp_path / "fakepkgs"
    pkg.mkdir()
    (pkg / "faster_whisper.py").write_text(textwrap.dedent('''
        import os, types, wave
        class WhisperModel:
            def __init__(self, name, device="cpu", compute_type="int8", local_files_only=False):
                assert local_files_only is True
                with open(os.environ["FAKE_ASR_LOG"], "a", encoding="utf-8") as f:
                    f.write("load %s %s\\n" % (name, device))
            def transcribe(self, path, language="ru", beam_size=1):
                with wave.open(path) as w:
                    assert w.getframerate() == 16000 and w.getnchannels() == 1
                text = open(os.environ["FAKE_ASR_TEXT"], encoding="utf-8").read()
                return [types.SimpleNamespace(text=text)], None
    '''), encoding="utf-8")
    log = tmp_path / "asr.log"
    log.write_text("", encoding="utf-8")
    heard = tmp_path / "heard.txt"
    heard.write_text("", encoding="utf-8")  # the status probe (pc-run-fixes-4) transcribes too
    monkeypatch.setenv("PYTHONPATH", str(pkg))
    monkeypatch.setenv("FAKE_ASR_LOG", str(log))
    monkeypatch.setenv("FAKE_ASR_TEXT", str(heard))
    return {"log": log, "heard": heard}


EXT = {"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium", "tts_garble_asr_python": sys.executable}


def test_status_off_none_and_unavailable_warnings(monkeypatch):
    assert asr_status({})["mode"] == "off" and asr_status({})["warning"] is None
    st = asr_status({"tts_garble_check_enabled": True})
    assert st["mode"] == "none" and "only heuristics" in st["warning"]
    monkeypatch.setattr(garble, "_inprocess_available", lambda: False)  # the PC venv
    st = asr_status({"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium"})
    assert st["mode"] == "unavailable"
    assert "faster_whisper is not in the app environment" in st["warning"] and "tts_garble_asr_python" in st["warning"]


def test_external_python_missing_is_a_warning_and_heuristics_decide(tmp_path):
    cfg = dict(EXT, tts_garble_asr_python=str(tmp_path / "nope" / "python.exe"))
    st = asr_status(cfg)
    assert st["mode"] == "unavailable" and "not found" in st["warning"]
    assert garble_problem("Ты в час ночи", _tone(), SR, cfg) is None  # heuristics: clean tone passes


def test_external_python_without_faster_whisper(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "")
    st = asr_status(EXT)
    assert st["mode"] == "unavailable" and "faster_whisper" in st["warning"]


def test_external_worker_transcribes_and_is_reused(fake_whisper):
    assert asr_status(EXT)["mode"] == "external"
    fake_whisper["heard"].write_text("Сначала. МОНОТО СОНОНОНО", encoding="utf-8")
    p = garble_problem("С начала минут двадцать.", _tone(), SR, EXT)
    assert p and "recognized" in p
    fake_whisper["heard"].write_text("Сначала минут 20.", encoding="utf-8")
    assert garble_problem("С нача́ла мину́т два́дцать.", _tone(), SR, EXT) is None
    # One worker process, one model load for the probe and both lines.
    assert fake_whisper["log"].read_text(encoding="utf-8").splitlines() == ["load medium cpu"]


def test_worker_restarts_after_crash(fake_whisper):
    fake_whisper["heard"].write_text("Сколько?", encoding="utf-8")
    assert garble_problem("Сколько?", _tone(), SR, EXT) is None
    for w in garble._EXTERNAL.values():
        w.proc.kill()
        w.proc.wait()
    assert garble_problem("Сколько?", _tone(), SR, EXT) is None
    assert garble.asr_status(EXT)["mode"] == "external"
    assert len(fake_whisper["log"].read_text(encoding="utf-8").splitlines()) == 2


def test_system_status_carries_the_warning(data_dir, monkeypatch):
    monkeypatch.setattr(garble, "_inprocess_available", lambda: False)
    app = create_app(data_dir=data_dir, tts_backend=MockTTS(),
                     settings_override={"tts_backend": "mock", "tts_garble_check_enabled": True,
                                        "tts_garble_asr_model": "medium"})
    with TestClient(app) as c:
        st = c.get("/api/v1/system/status").json()["garble_asr"]
        logs = c.get("/api/v1/logs").json() if c.get("/api/v1/logs").status_code == 200 else None
    assert st["mode"] == "unavailable" and "tts_garble_asr_python" in st["warning"]
    if isinstance(logs, list):
        assert any("Garble detector" in str(x) for x in logs)


def test_status_off_by_default(data_dir):
    app = create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override={"tts_backend": "mock"})
    with TestClient(app) as c:
        st = c.get("/api/v1/system/status").json()["garble_asr"]
    assert st["mode"] == "off" and st["warning"] is None


def test_doctor_line(tmp_path, monkeypatch, fake_whisper):
    data = tmp_path / "data"
    data.mkdir()
    var = tmp_path / "var"
    var.mkdir()
    from localplaytts.config import Settings

    Settings(data).update({"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium"})
    ctx = ManageContext(tmp_path, var_dir=var)
    ctx.data_dir = data
    monkeypatch.setenv("PYTHONPATH", "")  # the «venv» (this python) has no faster_whisper
    st, detail = doctor.garble_asr_line(ctx)
    assert st == doctor.WARN and "faster_whisper" in detail and "tts_garble_asr_python" in detail
    Settings(data).update({"tts_garble_asr_python": sys.executable})
    monkeypatch.setenv("PYTHONPATH", str(fake_whisper["log"].parent / "fakepkgs"))
    garble.reset_state()
    st, detail = doctor.garble_asr_line(ctx)
    assert st == doctor.OK and "external python" in detail
