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
    assert noisy and "кашу" in noisy and st["periodic_ratio"] < 0.2
    warble, st2 = heuristic_problem(_speechlike(jumpy=True), SR)
    assert warble and "скачет" in warble, st2


def test_validator_uses_detector_only_when_enabled():
    text = "Он был у пруда"  # 5 syllables, 1.6 s fits the length window
    assert validate_utterance(text, _noise(), SR).ok
    v = validate_utterance(text, _noise(), SR, settings=ON)
    assert not v.ok and "кашу" in v.reason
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
    calls["heard"] = "С обеда. МОНОТО СОНОНОНО"
    p = garble_problem("С обеда минут двадцать.", _speechlike(), SR, cfg)
    assert p and "распознано" in p
    assert calls["init"] == ("medium", "cpu", True)  # never downloads
    calls["heard"] = "С обеда минут двадцать."
    assert garble_problem("С обе́да мину́т два́дцать. <break:300ms>", _speechlike(), SR, cfg) is None


def test_asr_missing_falls_back_to_heuristics(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    cfg = dict(ON, tts_garble_asr_model="medium")
    assert "кашу" in (garble_problem("Он был у пруда", _noise(), SR, cfg) or "")


def test_similarity_handles_digits_and_short_lines():
    from localplaytts.tts.garble import similarity

    assert similarity("Без десяти пять.", "без 10-ти пять.") >= 0.9
    assert similarity("С обеда минут двадцать.", "С обеда минут 20.") >= 0.6
    assert similarity("Эта.", "Это…") >= 0.6
    assert similarity("С обеда минут двадцать.", "Собеда. МОНОТО СОНОНОНО") < 0.45
