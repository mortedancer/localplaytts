"""Yuzi #8: «почти нет речи» must not disappear just because «Нормализовать громкость» raised the gain."""
import math
import random

from localplaytts.audio.refcheck import check, normalize

SR = 24000


def _take(speech_sec, total_sec, speech_amp, noise_amp, seed=1):
    rnd = random.Random(seed)
    out = []
    for i in range(int(total_sec * SR)):
        t = i / SR
        v = rnd.gauss(0, noise_amp)
        if t < speech_sec:
            # voiced-like: 140 Hz harmonics with a 4 Hz syllable envelope
            env = 0.6 + 0.4 * math.sin(2 * math.pi * 4 * t)
            v += speech_amp * env * (math.sin(2 * math.pi * 140 * t) + 0.5 * math.sin(2 * math.pi * 280 * t))
        out.append(max(-32768, min(32767, int(v))))
    return out


def _speech_warn(st):
    return any("almost no speech" in w for w in st["warnings"])


def test_little_speech_stays_flagged_after_normalization():
    quiet = _take(speech_sec=1.0, total_sec=8.0, speech_amp=500, noise_amp=8)
    before = check(quiet, SR)
    assert before["quiet"] and _speech_warn(before)
    after = check(normalize(quiet)[0], SR)
    assert not after["quiet"]
    assert _speech_warn(after), after["voiced_ratio"]
    assert abs(after["voiced_ratio"] - before["voiced_ratio"]) < 0.05


def test_quiet_but_full_speech_is_not_flagged_before_normalization():
    quiet = _take(speech_sec=8.0, total_sec=8.0, speech_amp=500, noise_amp=8)
    before = check(quiet, SR)
    assert before["quiet"] and not _speech_warn(before)
    after = check(normalize(quiet)[0], SR)
    assert not _speech_warn(after)
