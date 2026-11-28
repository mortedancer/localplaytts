"""pc-run-fixes-2 #8: optional garbled-speech detector (OFF by default)."""
from __future__ import annotations

import array
import json
import math
import random
import sys
import types
import wave
from pathlib import Path

import pytest

from localplaytts.config import Settings
from localplaytts.tts import garble
from localplaytts.tts.garble import garble_problem, heuristic_problem
from localplaytts.tts.validate import validate_utterance

SR = 24000


def _speechlike(seconds=1.6, jumpy=False, seed=1):
    """Harmonic voice with a smooth (or, if jumpy, jumping every 40 ms) pitch and syllable envelope."""
    rnd = random.Random(seed)
    out = []
    phase = 0.0
    f0 = 140.0
    for i in range(int(seconds * SR)):
        t = i / SR
        if jumpy:
            if i % int(0.04 * SR) == 0:
                f0 = [100.0, 170.0, 125.0, 210.0, 145.0][(i // int(0.04 * SR)) % 5]
        else:
            f0 = 140.0 + 30.0 * math.sin(2 * math.pi * 1.5 * t)
        phase += 2 * math.pi * f0 / SR
        env = 0.35 + 0.65 * abs(math.sin(math.pi * 4 * t))
        v = sum(math.sin(k * phase) / k for k in (1, 2, 3, 4))
        out.append(int(9000 * env * v / 2.1))
    return array.array("h", out)


def _noise(seconds=1.6, seed=2):
    rnd = random.Random(seed)
    return array.array("h", [int(rnd.gauss(0, 3500)) for _ in range(int(seconds * SR))])


ON = {"tts_garble_check_enabled": True}


def test_off_by_default():
    assert Settings.__init__  # config carries the keys
    assert garble.DEFAULTS["tts_garble_check_enabled"] is False
    assert garble_problem("Сколько времени?", _noise(), SR) is None


def test_heuristics_pass_speech_and_flag_noise_and_warble():
    assert heuristic_problem(_speechlike(), SR)[0] is None
    noisy, st = heuristic_problem(_noise(), SR)
    assert noisy and "garble" in noisy and st["periodic_ratio"] < 0.2
    warble, st2 = heuristic_problem(_speechlike(jumpy=True), SR)
    assert warble and "jumps" in warble, st2


def test_validator_uses_detector_only_when_enabled():
    text = "Ты в час ночи"  # 5 syllables, 1.6 s fits the length window
    assert validate_utterance(text, _noise(), SR).ok
    v = validate_utterance(text, _noise(), SR, settings=ON)
    assert not v.ok and "garble" in v.reason
    assert validate_utterance(text, _speechlike(), SR, settings=ON).ok


def test_asr_tier_with_local_model(monkeypatch):
    calls = {}

    class FakeModel:
        def __init__(self, name, device, compute_type, local_files_only):
            calls["init"] = (name, device, local_files_only)

        def transcribe(self, audio, language, beam_size):
            seg = types.SimpleNamespace(text=calls.get("heard", ""))
            return [seg], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    garble._ASR_CACHE.clear()
    cfg = dict(ON, tts_garble_asr_model="medium")
    calls["heard"] = "Сначала. МОНОТО СОНОНОНО"
    p = garble_problem("С начала минут двадцать.", _speechlike(), SR, cfg)
    assert p and "recognized" in p
    assert calls["init"] == ("medium", "cpu", True)  # never downloads
    calls["heard"] = "Сначала минут двадцать."
    assert garble_problem("С нача́ла мину́т два́дцать. <break:300ms>", _speechlike(), SR, cfg) is None


def test_asr_missing_falls_back_to_heuristics(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    cfg = dict(ON, tts_garble_asr_model="medium")
    assert "garble" in (garble_problem("Ты в час ночи", _noise(), SR, cfg) or "")


AB = Path("/workspace/drama/pc_run_2711b/ab_clone2")


@pytest.mark.skipif(not (AB / "takes_asr.csv").is_file(), reason="PC A/B takes are only on the box")
def test_no_false_positives_on_real_pc_takes():
    import csv

    flagged = []
    for r in csv.DictReader(open(AB / "takes_asr.csv", encoding="utf-8-sig")):
        if r["intelligible"] != "True":
            continue
        fn = AB / "wav" / ("%s_l%02d_s%s_r%s.wav" % (r["combo"], int(r["line"]), r["seed"], r["repeat"]))
        with wave.open(str(fn)) as w:
            data = array.array("h", w.readframes(w.getnframes()))[:: w.getnchannels()]
            sr = w.getframerate()
        problem, _ = heuristic_problem(data, sr)
        if problem:
            flagged.append((fn.name, problem))
    assert flagged == []


LINES_MEDIUM = Path("/workspace/drama/pc_run_2711b/asr_lines_medium.json")
LINES_SMALL = Path("/workspace/drama/pc_run_2711b/asr_lines_2711b.json")


@pytest.mark.skipif(not (LINES_MEDIUM.is_file() and (AB / "takes_asr.csv").is_file()), reason="PC ASR logs only on the box")
def test_asr_similarity_rule_on_real_pc_transcripts():
    """pc-run-fixes-3 #3 recalibration. The live-run takes are intelligible by faster-whisper
    medium on the PC (67/71 by maintainer, the rest are digits/«эта»): the rule must flag none of
    them and none of the intelligible A/B takes. The old «36 garbled» set came from the
    unreliable small model (asr_lines_2711b.json) — its empty/English transcripts are still
    flagged, which is what the rule should do with such a transcript."""
    import csv

    from localplaytts.tts.garble import similarity

    limit = garble.DEFAULTS["tts_garble_asr_min_similarity"]
    ab = list(csv.DictReader(open(AB / "takes_asr.csv", encoding="utf-8-sig")))
    assert [r for r in ab if r["intelligible"] == "True" and similarity(r["plain"], r["asr"]) < limit] == []
    medium = json.loads(LINES_MEDIUM.read_text(encoding="utf-8"))
    assert len(medium) == 71
    assert [(r["ref"], r["asr"]) for r in medium if similarity(r["ref"], r["asr"]) < limit] == []
    if LINES_SMALL.is_file():
        small = json.loads(LINES_SMALL.read_text(encoding="utf-8"))
        junk = [r for r in small if not r["asr"].strip(" .,") or r["asr"].isascii()]
        assert junk and all(similarity(r["ref"], r["asr"]) < limit for r in junk)


def test_similarity_handles_digits_and_short_lines():
    from localplaytts.tts.garble import similarity

    assert similarity("Без десяти час.", "без 10-ти час.") >= 0.9
    assert similarity("С начала минут двадцать.", "Сначала минут 20.") >= 0.6
    assert similarity("Эта.", "Это…") >= 0.6
    assert similarity("С начала минут двадцать.", "Сначала. МОНОТО СОНОНОНО") < 0.45
