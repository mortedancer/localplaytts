"""pc-run-fixes-6 #3: the ASR worker stops a clip at its own (soft) deadline between segments and
answers «timeout» itself — the worker stays alive with the model loaded (a restart cost ~21 s on
the PC, pc_run_2711c §12.7.3). A segment that never ends is still killed by the parent's hard
timeout (test_pc5_garble_clip_timeout.py::test_slow_whisper_is_not_recognised_bad_and_worker_recycled)."""
from __future__ import annotations

import time

from localplaytts.tts import garble
from localplaytts.tts.validate import validate_utterance

from tests.test_pc5_garble_clip_timeout import FAKE_FW, SR, _clean, _loads, _tone, pc  # noqa: F401

_SLOW = '        if _read("FAKE_ASR_MODE") == "slow":'
assert _SLOW in FAKE_FW
LAZY = FAKE_FW.replace(_SLOW, (
    '        if _read("FAKE_ASR_MODE") == "lazy":\n'
    '            def gen():\n'
    '                for i in range(50):  # whisper looping: a new segment every 0.4 s\n'
    '                    time.sleep(0.4)\n'
    '                    yield types.SimpleNamespace(text="бла")\n'
    '            return gen(), None\n' + _SLOW))


def test_hard_timeout_is_above_the_soft_one():
    assert garble.hard_timeout(30) == 45 and garble.hard_timeout(1.0) == 3.0


def test_lazy_looping_whisper_stopped_softly_worker_kept(pc, tmp_path):
    (tmp_path / "fakepkgs" / "faster_whisper.py").write_text(LAZY, encoding="utf-8")
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None   # warm
    worker = garble._EXTERNAL[pc["py"]]
    pc["mode"].write_text("lazy", encoding="utf-8")
    t0 = time.monotonic()
    problem, sim = garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])
    took = time.monotonic() - t0
    assert problem.startswith("not recognized") and sim == 0.0
    assert took < 3, took                                   # soft deadline ≈1.1 s, not 20 s
    assert worker.proc.poll() is None                       # NOT killed …
    assert garble._EXTERNAL.get(pc["py"]) is worker         # … and reused
    assert garble.last_error(pc["py"]) is None
    pc["mode"].write_text("ok", encoding="utf-8")
    assert garble.asr_problem("Сколько?", _tone(), SR, pc["cfg"])[0] is None
    assert len(_loads(pc)) == 1                             # the model was loaded once


def test_validator_marks_softly_stopped_take_bad(pc, tmp_path):
    (tmp_path / "fakepkgs" / "faster_whisper.py").write_text(LAZY, encoding="utf-8")
    pc["mode"].write_text("lazy", encoding="utf-8")
    v = validate_utterance("Сколько?", _tone(), SR, dict(pc["cfg"], tts_min_ms_per_syllable=1))
    assert not v.ok and any(p.startswith("not recognized") for p in v.problems), v.problems
