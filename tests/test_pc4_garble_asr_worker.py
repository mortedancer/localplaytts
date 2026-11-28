"""pc-run-fixes-4: the external garble-ASR worker must really work, and fail LOUDLY.

On the PC (pc_run_2711c §9) the worker ran as a script from localplaytts/tts, so that folder
was sys.path[0] and our queue.py shadowed the stdlib ``queue`` imported by huggingface_hub:
every transcription failed with «No module named 'localplaytts'», while status/doctor said
«external / OK» (import-only probe), stderr went to DEVNULL and the heuristics ran silently.

Here the «PC python» is this interpreter started with ``-S`` (no site-packages → like
C:\\pys\\Python310 it cannot import localplaytts) and a FAKE faster_whisper on PYTHONPATH
that, like huggingface_hub, does ``import queue`` when a model is loaded.  The worker is
launched through the product code path (garble.asr_problem / asr_status), nothing is mocked
inside localplaytts.
"""
from __future__ import annotations

import array
import json
import logging
import math
import os
import stat
import sys
import textwrap
import time

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts import garble
from localplaytts.tts.mock import MockTTS

SR = 24000

FAKE_FW = textwrap.dedent('''
    import json, os, sys, types, wave
    sys.stderr.write("FAKE-FW-STDERR: faster_whisper imported\\n"); sys.stderr.flush()
    class WhisperModel:
        def __init__(self, name, device="cpu", compute_type="int8", local_files_only=False):
            assert local_files_only is True
            # What huggingface_hub/_snapshot_download does: the STDLIB queue must come back.
            import queue
            queue.Queue().put_nowait(1)
            _ = queue.Empty
            with open(os.environ["FAKE_ASR_LOG"], "a", encoding="utf-8") as f:
                f.write("load %s %s\\n" % (name, device))
        def transcribe(self, path, language="ru", beam_size=1):
            with open(os.environ["FAKE_ASR_SYSPATH"], "w", encoding="utf-8") as f:
                json.dump(sys.path, f)
            mode = open(os.environ["FAKE_ASR_MODE"], encoding="utf-8").read().strip()
            if mode == "fail":
                raise ModuleNotFoundError("No module named 'localplaytts'")
            with wave.open(path) as w:
                assert w.getframerate() == 16000 and w.getnchannels() == 1
            text = open(os.environ["FAKE_ASR_TEXT"], encoding="utf-8").read()
            return [types.SimpleNamespace(text=text)], None
''')


def _tone(seconds=1.2):
    out = []
    for i in range(int(seconds * SR)):
        t = i / SR
        f0 = 140 + 20 * math.sin(2 * math.pi * 2 * t)
        out.append(int(8000 * sum(math.sin(k * 2 * math.pi * f0 * t) / k for k in (1, 2, 3)) / 1.9))
    return array.array("h", out)


def _reset():
    reset = getattr(garble, "reset_state", None)
    if reset:
        reset()
        return
    for w in list(getattr(garble, "_EXTERNAL", {}).values()):  # pre-pc-run-fixes-4 code
        w.close()
    getattr(garble, "_EXTERNAL", {}).clear()
    getattr(garble, "_PROBE_CACHE", {}).clear()


@pytest.fixture(autouse=True)
def _clean():
    _reset()
    yield
    _reset()


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A PC-like external python (no site-packages) + fake faster_whisper doing `import queue`."""
    pkgs = tmp_path / "fakepkgs"
    pkgs.mkdir()
    (pkgs / "faster_whisper.py").write_text(FAKE_FW, encoding="utf-8")
    py = tmp_path / "pc-python"
    py.write_text("#!/bin/sh\nexec %s -S \"$@\"\n" % sys.executable, encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    files = {name: tmp_path / name for name in ("asr.log", "heard.txt", "mode.txt", "syspath.json")}
    files["asr.log"].write_text("", encoding="utf-8")
    files["heard.txt"].write_text("", encoding="utf-8")
    files["mode.txt"].write_text("ok", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(pkgs))
    monkeypatch.setenv("FAKE_ASR_LOG", str(files["asr.log"]))
    monkeypatch.setenv("FAKE_ASR_TEXT", str(files["heard.txt"]))
    monkeypatch.setenv("FAKE_ASR_MODE", str(files["mode.txt"]))
    monkeypatch.setenv("FAKE_ASR_SYSPATH", str(files["syspath.json"]))
    cfg = {"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium",
           "tts_garble_asr_python": str(py), "tts_garble_asr_timeout_s": 30}
    return dict(files, py=str(py), cfg=cfg)


def test_pc_python_really_cannot_import_localplaytts(pc):
    """Sanity: the stand-in behaves like C:\\pys\\Python310 (no localplaytts there)."""
    import subprocess

    r = subprocess.run([pc["py"], "-c", "import localplaytts"], capture_output=True, text=True)
    assert r.returncode != 0 and "No module named 'localplaytts'" in r.stderr


def test_regression_real_worker_transcribes_despite_import_queue(pc):
    """THE regression test (fails on f246f85: worker folder held queue.py → ASR silently None)."""
    assert garble.asr_status(pc["cfg"])["mode"] == "external"
    pc["heard.txt"].write_text("Сколько?", encoding="utf-8")
    res = garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])
    assert res is not None, "ASR tier silently failed — heuristics only"
    assert res[0] is None and res[1] > 0.9
    pc["heard.txt"].write_text("МОНОТО СОНОНОНО", encoding="utf-8")
    res = garble.asr_problem("С начала минут двадцать.", _tone(), SR, pc["cfg"])
    assert res is not None and res[0] and "распознано" in res[0]


def test_worker_folder_not_on_sys_path_and_nothing_shadows_stdlib(pc):
    pc["heard.txt"].write_text("Сколько?", encoding="utf-8")
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"]) is not None
    seen = [os.path.normcase(os.path.abspath(p or ".")) for p in json.loads(pc["syspath.json"].read_text())]
    here = os.path.normcase(str(garble.WORKER_SCRIPT.parent))
    assert here not in seen
    std = set(sys.stdlib_module_names)
    for name in os.listdir(garble.WORKER_SCRIPT.parent):
        if name.endswith(".py") and name != "__init__.py":
            assert name[:-3] not in std, name
    assert not (garble.WORKER_SCRIPT.parent.parent / "tts" / "queue.py").exists()


def test_status_probe_is_a_real_transcription(pc):
    """Import works but transcription fails → mode=error (was «external / OK»)."""
    pc["mode.txt"].write_text("fail", encoding="utf-8")
    st = garble.asr_status(pc["cfg"])
    assert st["mode"] == "error" and not st["verified"]
    assert "No module named 'localplaytts'" in st["warning"] and "эвристики" in st["warning"]
    # cached: no new worker start within the TTL
    starts = pc["asr.log"].read_text(encoding="utf-8")
    assert garble.asr_status(pc["cfg"])["mode"] == "error"
    assert pc["asr.log"].read_text(encoding="utf-8") == starts


def test_probe_ok_is_cached_and_warms_the_worker(pc):
    st = garble.asr_status(pc["cfg"])
    assert st["mode"] == "external" and st["verified"] is True
    assert garble.asr_status(pc["cfg"])["verified"] is True
    pc["heard.txt"].write_text("Сколько?", encoding="utf-8")
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None
    # one worker, one model load for the probe and the line
    assert pc["asr.log"].read_text(encoding="utf-8").splitlines() == ["load medium cpu"]


def test_probe_times_out(pc, tmp_path):
    hang = tmp_path / "hang-python"
    hang.write_text("#!/bin/sh\nexec sleep 30\n", encoding="utf-8")
    hang.chmod(0o755)
    cfg = dict(pc["cfg"], tts_garble_asr_python=str(hang), tts_garble_asr_timeout_s=5)
    t0 = time.monotonic()
    st = garble.asr_status(cfg)
    assert time.monotonic() - t0 < 15
    assert st["mode"] == "unavailable" and "не ответил" in st["warning"]


def test_worker_stderr_goes_to_api_log(pc, caplog):
    caplog.set_level(logging.WARNING, logger="localplaytts.garble_asr")
    pc["mode.txt"].write_text("fail", encoding="utf-8")
    res, err = garble.asr_check("Сколько?", _tone(), SR, pc["cfg"])
    assert res is None and "No module named 'localplaytts'" in err
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "FAKE-FW-STDERR: faster_whisper imported" in text
    assert "Traceback" in text and "ModuleNotFoundError" in text


def test_asr_error_sets_status_error_and_is_not_silent(pc):
    pc["mode.txt"].write_text("fail", encoding="utf-8")
    problem, err = garble.garble_check("Сколько?", _tone(), SR, pc["cfg"])
    assert problem is None  # heuristics still judge the clean tone …
    assert err and "No module named 'localplaytts'" in err  # … but the failure is reported
    st = garble.asr_status(pc["cfg"])
    assert st["mode"] == "error" and "No module named 'localplaytts'" in st["error"]
    # cool-down: the next line does not respawn the worker twice more
    loads = pc["asr.log"].read_text(encoding="utf-8").count("load")
    assert garble.garble_check("Сколько?", _tone(), SR, pc["cfg"])[1]
    assert pc["asr.log"].read_text(encoding="utf-8").count("load") == loads
    # once ASR works again (after the cool-down) the error clears
    pc["mode.txt"].write_text("ok", encoding="utf-8")
    pc["heard.txt"].write_text("Сколько?", encoding="utf-8")
    garble._LAST_ERROR[pc["py"]]["at"] -= garble.ERROR_COOLDOWN_S + 1
    assert garble.garble_check("Сколько?", _tone(), SR, pc["cfg"]) == (None, None)
    garble._PROBE_CACHE.clear()
    assert garble.asr_status(pc["cfg"])["mode"] == "external"


def _wait(pred, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.2)
    return pred()


def _journal(c):
    """The queue journal (Журнал очереди in the UI)."""
    return c.get("/api/v1/queue/state").json()["logs"]


def _app(data_dir, cfg):
    return create_app(data_dir=data_dir, tts_backend=MockTTS(),
                      settings_override=dict(cfg, tts_backend="mock", tts_validate_enabled=True,
                                             tts_retry_attempts=0))


def test_queue_journal_warn_and_status_error_on_asr_failure(pc, data_dir):
    pc["mode.txt"].write_text("fail", encoding="utf-8")
    with TestClient(_app(data_dir, pc["cfg"])) as c:
        pid = c.post("/api/v1/projects", json={"name": "ASR"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid, data={"text": "Кира: Сколько сейчас времени?\n", "fmt": "txt"})
        line = c.get("/api/v1/projects/%s/lines" % pid).json()[0]
        assert c.post("/api/v1/projects/%s/generate" % pid,
                      json={"scope": "line", "target_ids": [line["id"]]}).status_code == 200
        assert _wait(lambda: c.get("/api/v1/projects/%s/lines" % pid).json()[0]["status"] in ("ready", "error"))
        logs = _journal(c)
        warns = [x["message"] for x in logs if x.get("level") == "WARN"]
        assert any("Детектор каши: ASR не сработал" in m and "No module named 'localplaytts'" in m
                   and "только эвристиками" in m for m in warns), warns
        st = c.get("/api/v1/system/status").json()["garble_asr"]
        assert st["mode"] == "error" and "No module named 'localplaytts'" in st["warning"]


def test_status_endpoint_does_not_block_and_startup_probe_journals(pc, data_dir):
    pc["mode.txt"].write_text("fail", encoding="utf-8")
    with TestClient(_app(data_dir, pc["cfg"])) as c:
        first = c.get("/api/v1/system/status").json()["garble_asr"]
        assert first["mode"] in ("checking", "error")
        st = _wait(lambda: (lambda s: s if s["mode"] == "error" else None)(
            c.get("/api/v1/system/status").json()["garble_asr"]))
        assert st and "пробное распознавание" in st["warning"]
        assert _wait(lambda: any(x.get("level") == "WARN" and "пробное распознавание" in x["message"]
                                 for x in _journal(c)))


def test_status_endpoint_external_after_probe(pc, data_dir):
    with TestClient(_app(data_dir, pc["cfg"])) as c:
        st = _wait(lambda: (lambda s: s if s["mode"] == "external" else None)(
            c.get("/api/v1/system/status").json()["garble_asr"]))
        assert st and st["verified"] is True and st["warning"] is None
        assert _wait(lambda: any("прошёл пробное распознавание" in x["message"]
                                 for x in _journal(c)))
