"""pc-run-fixes-7 D9: one-word lines («Кир.», «Да.», «М.») that come back empty or cut are caught
and re-tried on another seed; optionally (tts_short_line_context) they are said together with the
neighbouring phrase and cut out by ASR word times or by the pause (energy). Mock backends only."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import List

from fastapi.testclient import TestClient

from localplaytts.api.app import create_app
from localplaytts.audio.wavutil import generate_mock_tone, write_pcm16_mono, duration_ms
from localplaytts.tts import short_lines
from localplaytts.tts.base import TTSResult
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.validate import validate_utterance

SR = 24000


def tone(sec: float, seed: int = 1) -> List[int]:
    return generate_mock_tone("x", seed, SR, sec)


def silence(sec: float) -> List[int]:
    return [0] * int(SR * sec)


def test_short_problem_flags_empty_and_cut_but_not_a_normal_word():
    assert short_lines.is_short("Кир.") and short_lines.is_short("[устало] Да, да.") and not short_lines.is_short("Ну и что дальше")
    assert short_lines.short_problem("Да.", tone(0.35), SR) is None
    empty = silence(0.25) + tone(0.06) + silence(0.2)
    assert "пустая" in short_lines.short_problem("Да.", empty, SR)
    cut = tone(0.4)[: int(SR * 0.15)]                     # «Ки…»: stops at full loudness, too short
    whole = tone(0.4)[: int(SR * 0.35)]                   # a whole word that just ends without a tail
    assert short_lines.short_problem("Кир.", whole, SR) is None
    assert "обрезана" in short_lines.short_problem("Кир.", cut, SR)
    assert short_lines.short_problem("Ну и что же ты мне скажешь", cut, SR) is None   # long lines: not this check
    v = validate_utterance("Да.", silence(0.12) + tone(0.4)[: int(SR * 0.15)], SR)
    assert not v.ok and "обрезана" in v.reason
    assert short_lines.short_problem("Да.", cut, SR, {"tts_short_line_check": False}) is None


def test_cut_last_words_by_asr_times_or_by_the_pause():
    carrier = tone(1.2, 3) + silence(0.25) + tone(0.35, 4) + silence(0.1)
    by_energy, how = short_lines.cut_last_words(carrier, SR, 1)
    assert how == "energy" and abs(len(by_energy) / SR - (0.35 + 0.1 + 0.04)) < 0.03
    by_asr, how = short_lines.cut_last_words(carrier, SR, 1, [("Ты", 0.0, 0.5), ("спишь", 0.5, 1.2), ("Да", 1.45, 1.8)])
    assert how == "asr" and abs(len(by_asr) / SR - (len(carrier) / SR - 1.41)) < 0.01
    none, why = short_lines.cut_last_words(tone(1.0), SR, 1)
    assert none is None and "пауза" in why
    assert short_lines.with_context("Ты опять не спишь", "[устало] Да.") == "[устало] Ты опять не спишь. Да."


class ShortFlaky(MockTTS):
    """«Кир.»: empty on the first seed, fine on the retry. Long texts: carrier + pause + word."""

    def __init__(self, mode: str = "flaky"):
        super().__init__()
        self.mode = mode
        self.seen: List[tuple] = []

    def generate(self, request, dest: Path) -> TTSResult:
        self.seen.append((request.text, request.seed))
        words = short_lines.words(request.text)
        if len(words) <= 2:
            bad = self.mode == "always" or len([s for s in self.seen if len(short_lines.words(s[0])) <= 2]) == 1
            samples = (silence(0.3) + tone(0.05) + silence(0.2)) if bad else (tone(0.4) + silence(0.1))
        else:
            samples = tone(1.0, 5) + silence(0.3) + tone(0.4, 6) + silence(0.1)
        write_pcm16_mono(dest, samples, SR)
        return TTSResult(path=Path(dest), duration_ms=duration_ms(dest), sample_rate=SR, backend="mock", cache_hit=False, meta={})


def _run(data_dir, backend, settings):
    c = TestClient(create_app(data_dir=data_dir, tts_backend=backend, settings_override=dict({"tts_backend": "mock"}, **settings)))
    c.__enter__()
    pid = c.post("/api/v1/projects", json={"name": "Короткие"}).json()["id"]
    c.post("/api/v1/projects/%s/import" % pid, data={"text": "Сцена 1\nФЁДОР: Ты опять не спишь до утра?\nКИРА: Кир.\n", "fmt": "txt"})
    line = next(ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json() if ln["original_text"].startswith("Кир"))
    c.post("/api/v1/projects/%s/generate" % pid, json={"scope": "line", "target_ids": [line["id"]]})
    end = time.monotonic() + 30
    while time.monotonic() < end:
        jobs = c.get("/api/v1/projects/%s/jobs" % pid).json()
        if jobs and all(j["status"] in ("done", "error", "cancelled", "partial") for j in jobs):
            break
        time.sleep(0.05)
    out = next(ln for ln in c.get("/api/v1/projects/%s/lines" % pid).json() if ln["id"] == line["id"])
    c.__exit__(None, None, None)
    return out


def test_empty_short_line_is_retried_on_another_seed(data_dir):
    be = ShortFlaky("flaky")
    ln = _run(data_dir, be, {})
    assert ln["status"] == "ready"
    short = [s for s in be.seen if len(short_lines.words(s[0])) <= 2]
    assert len(short) == 2 and short[0][1] != short[1][1]
    assert "short_fix" not in ln["params"]


def test_context_trick_behind_the_setting(data_dir):
    be = ShortFlaky("always")
    off = _run(data_dir / "off", be, {})
    assert off["status"] == "error"                         # without the setting: брак after retries
    be2 = ShortFlaky("always")
    on = _run(data_dir / "on", be2, {"tts_short_line_context": True})
    assert on["status"] == "ready", on["params"].get("tts_error")
    assert on["params"]["short_fix"]["method"] == "context" and on["params"]["short_fix"]["cut"] == "energy"
    carrier = [t for t, _ in be2.seen if len(short_lines.words(t)) > 2]
    assert carrier and carrier[0].startswith("Ты опять не спишь до утра?") and carrier[0].endswith("Кир.")
    assert 0.4 <= on["params"]["duration_sec"] <= 0.6        # only the short word was kept


def test_context_cut_uses_asr_word_times_when_available(data_dir, monkeypatch):
    calls = []

    def fake_times(samples, rate, settings):
        calls.append(len(samples))
        return [("Ты", 0.0, 0.3), ("опять", 0.3, 0.6), ("не", 0.6, 0.7), ("спишь", 0.7, 0.85), ("до", 0.85, 0.9), ("утра", 0.9, 1.0), ("Кир", 1.3, 1.7)]

    monkeypatch.setattr(short_lines, "asr_word_times", fake_times)
    on = _run(data_dir, ShortFlaky("always"), {"tts_short_line_context": True})
    assert calls and on["status"] == "ready" and on["params"]["short_fix"]["cut"] == "asr"
