"""pc-run-fixes-5 #1/#2: per-clip ASR timeout, anti-looping decode options, stricter
similarity for lines of 3+ words.

pc_run_2711c §10/§11.5: on gibberish whisper looped — 127–220 s for an 8–11 s clip, while a
normal line takes ~12 s.  Now each clip gets max(30 s, 3 × clip + 10 s); when that expires
the take is «не recognized» (bad), the worker is killed and the next clip gets a fresh one.
Shuffled takes scored 0.447–0.47 (threshold was 0.45); live lines of 3+ words ≥0.636.
The external python is this interpreter with -S and a FAKE faster_whisper (slow on demand).
"""
from __future__ import annotations

import array
import json
import math
import stat
import sys
import textwrap
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.tts import garble
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.validate import validate_utterance

SR = 24000

FAKE_FW = textwrap.dedent('''
    import json, os, time, types
    def _read(name, default=""):
        try:
            return open(os.environ[name], encoding="utf-8").read().strip()
        except OSError:
            return default
    class WhisperModel:
        def __init__(self, name, device="cpu", compute_type="int8", local_files_only=False):
            time.sleep(float(_read("FAKE_LOAD_SLEEP_FILE", "0") or 0))
            with open(os.environ["FAKE_ASR_LOG"], "a", encoding="utf-8") as f:
                f.write("load %d\\n" % os.getpid())
        def transcribe(self, path, language="ru", beam_size=1, condition_on_previous_text=True,
                       no_speech_threshold=0.6, max_new_tokens=None, temperature=None,
                       without_timestamps=False):
            with open(os.environ["FAKE_ASR_KW"], "w", encoding="utf-8") as f:
                json.dump({"condition_on_previous_text": condition_on_previous_text,
                           "no_speech_threshold": no_speech_threshold, "max_new_tokens": max_new_tokens,
                           "temperature": temperature, "without_timestamps": without_timestamps}, f)
            if _read("FAKE_ASR_MODE") == "slow":
                time.sleep(120)  # whisper looping on «тарабарщина»
            return [types.SimpleNamespace(text=_read("FAKE_ASR_TEXT"))], None
''')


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
def pc(tmp_path, monkeypatch):
    pkgs = tmp_path / "fakepkgs"
    pkgs.mkdir()
    (pkgs / "faster_whisper.py").write_text(FAKE_FW, encoding="utf-8")
    py = tmp_path / "pc-python"
    py.write_text("#!/bin/sh\nexec %s -S \"$@\"\n" % sys.executable, encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    f = {n: tmp_path / n for n in ("log", "text", "mode", "kw", "load")}
    f["log"].write_text("", encoding="utf-8")
    f["text"].write_text("Сколько?", encoding="utf-8")
    f["mode"].write_text("ok", encoding="utf-8")
    f["load"].write_text("0", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(pkgs))
    monkeypatch.setenv("FAKE_ASR_LOG", str(f["log"]))
    monkeypatch.setenv("FAKE_ASR_TEXT", str(f["text"]))
    monkeypatch.setenv("FAKE_ASR_MODE", str(f["mode"]))
    monkeypatch.setenv("FAKE_ASR_KW", str(f["kw"]))
    monkeypatch.setenv("FAKE_LOAD_SLEEP_FILE", str(f["load"]))
    # Shrink the per-clip formula so the test runs in seconds: max(1, 0.5 × clip + 0.5).
    monkeypatch.setattr(garble, "CLIP_TIMEOUT_FACTOR", 0.5)
    monkeypatch.setattr(garble, "CLIP_TIMEOUT_EXTRA_S", 0.5)
    cfg = {"tts_garble_check_enabled": True, "tts_garble_asr_model": "medium",
           "tts_garble_asr_python": str(py), "tts_garble_asr_timeout_s": 30,
           "tts_garble_asr_clip_timeout_s": 1}
    return dict(f, py=str(py), cfg=cfg)


def _loads(pc):
    return [l for l in pc["log"].read_text(encoding="utf-8").splitlines() if l.startswith("load")]


# --- #1 per-clip timeout ---------------------------------------------------------------------

def test_clip_timeout_formula_defaults():
    assert garble.clip_timeout(2.9) == 30          # typical line: the 30 s floor
    assert garble.clip_timeout(8.0) == 34          # 3 × 8 + 10
    assert garble.clip_timeout(11.0) == 43         # the 11 s clip that took 219 s on the PC
    assert garble.clip_timeout(1.0, {"tts_garble_asr_clip_timeout_s": 60}) == 60


def test_slow_whisper_is_not_recognised_bad_and_worker_recycled(pc):
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None   # warm, fine
    first = _loads(pc)
    assert len(first) == 1
    worker = garble._EXTERNAL[pc["py"]]
    pc["mode"].write_text("slow", encoding="utf-8")
    t0 = time.monotonic()
    problem, sim = garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])
    took = time.monotonic() - t0
    assert took < 5, took                          # not 120 s
    assert problem.startswith("not recognized") and sim == 0.0
    assert worker.proc.poll() is not None          # the looping worker was killed …
    assert pc["py"] not in garble._EXTERNAL
    assert garble.last_error(pc["py"]) is None     # … and it is a verdict, not an ASR error
    pc["mode"].write_text("ok", encoding="utf-8")
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None   # fresh worker
    assert len(_loads(pc)) == 2


def test_model_load_gets_the_long_timeout_not_the_clip_one(pc):
    pc["load"].write_text("2.5", encoding="utf-8")  # load 2.5 s > clip timeout 1.1 s
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None


def test_validator_marks_the_take_bad(pc):
    pc["mode"].write_text("slow", encoding="utf-8")
    v = validate_utterance("Сколько?", _tone(), SR, dict(pc["cfg"], tts_min_ms_per_syllable=1))
    assert not v.ok and any(p.startswith("not recognized") for p in v.problems), v.problems
    assert v.notes == []


def test_decode_options_reach_whisper(pc):
    garble.asr_problem("Сколько?", _tone(2.0), SR, pc["cfg"])
    kw = json.loads(pc["kw"].read_text(encoding="utf-8"))
    assert kw["condition_on_previous_text"] is False
    assert kw["no_speech_threshold"] == 0.6
    assert kw["temperature"] == 0.0 and kw["without_timestamps"] is True
    assert kw["max_new_tokens"] == 40                 # 12 tokens/s × 2 s + 16


def test_decode_options_bounds():
    assert garble.decode_options(0.3)["max_new_tokens"] == 32
    assert garble.decode_options(60)["max_new_tokens"] == 224


def _journal(c):
    return c.get("/api/v1/queue/state").json()["logs"]


def _wait(pred, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.2)
    return pred()


def test_queue_does_not_hang_on_a_looping_clip(pc, data_dir):
    cfg = dict(pc["cfg"], tts_backend="mock", tts_validate_enabled=True, tts_retry_attempts=0)
    with TestClient(create_app(data_dir=data_dir, tts_backend=MockTTS(), settings_override=cfg)) as c:
        _wait(lambda: c.get("/api/v1/system/status").json()["garble_asr"]["mode"] == "external")
        pid = c.post("/api/v1/projects", json={"name": "Loop"}).json()["id"]
        c.post("/api/v1/projects/%s/import" % pid,
               data={"text": "Кира: Сколько сейчас времени?\nФёдор: Без десяти час.\n", "fmt": "txt"})
        a, b = c.get("/api/v1/projects/%s/lines" % pid).json()
        pc["mode"].write_text("slow", encoding="utf-8")
        t0 = time.monotonic()
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [a["id"]]})
        st = lambda lid: [l for l in c.get("/api/v1/projects/%s/lines" % pid).json() if l["id"] == lid][0]["status"]
        assert _wait(lambda: st(a["id"]) == "error")
        assert time.monotonic() - t0 < 15
        assert any("not recognized" in x["message"] for x in _journal(c))
        pc["mode"].write_text("ok", encoding="utf-8")
        pc["text"].write_text("Без десяти час.", encoding="utf-8")
        c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [b["id"]]})
        assert _wait(lambda: st(b["id"]) == "ready")
        assert c.get("/api/v1/system/status").json()["garble_asr"]["mode"] == "external"


# --- #2 similarity threshold -----------------------------------------------------------------

LONG = "С начала минут двадцать прошло."      # 5 words
SHORT = "Эта?"


def test_similarity_limit_by_length():
    assert garble.similarity_limit(LONG) == 0.55
    assert garble.similarity_limit("Без десяти час") == 0.55          # exactly 3 words
    assert garble.similarity_limit("[тихо] Без <break:300ms> десяти") == 0.45  # tags don't count
    assert garble.similarity_limit(SHORT) == 0.45
    assert garble.similarity_limit(LONG, {"tts_garble_asr_min_similarity": 0.6}) == 0.6


@pytest.mark.parametrize("sim", [0.447, 0.467, 0.47, 0.5, 0.549])
def test_borderline_shuffled_takes_are_now_caught(sim):
    """The 3 shuffled takes from the PC run (0.447/0.467/0.47) — 2 of them slipped at 0.45."""
    assert garble.judge_similarity(LONG, "тарабарщина", sim) is not None


@pytest.mark.parametrize("sim", [0.55, 0.636, 0.667, 0.70, 0.93])
def test_live_line_scores_still_pass(sim):
    assert garble.judge_similarity(LONG, "…", sim) is None


def test_short_lines_keep_045():
    assert garble.judge_similarity(SHORT, "Это…", 0.47) is None
    assert garble.judge_similarity(SHORT, "Ммм", 0.44) is not None


