"""pc-run-fixes-7 D9: one-word lines («Кир.», «Да.», «М.») that come back empty or cut.

the maintainer's PC run: about 90 such lines were silent or clipped on the reference voice while passing the
general duration/loudness check. Here:

* :func:`short_problem` — an extra check for short lines: too little voiced sound, or the audio
  stops while the voice is still loud (cut end). Used by ``validate_utterance`` so the usual retry
  with another seed happens.
* :func:`with_context` / :func:`cut_last_words` — the optional trick (setting
  ``tts_short_line_context``, off by default): synthesize the neighbouring phrase together with
  the short one, then keep only the tail — cut by ASR word timestamps when available, otherwise
  by an energy (VAD-like) search for the last pause.

Pure Python (no numpy), samples are int16 values.
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_TAG_RE = re.compile(r"\[[^\]]*\]|<[^>]*>")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+")
_LEAD_TAG = re.compile(r"^\s*(\[[^\]]*\])\s*")

DEFAULTS: Dict[str, Any] = {
    "tts_short_line_check": True,
    "tts_short_line_max_words": 2,
    "tts_short_min_voiced_ms": 150,
    "tts_short_voiced_ms_per_syllable": 100.0,
    "tts_short_line_context": False,
    "tts_short_cut_min_ms": 250,
    "tts_short_cut_ms_per_syllable": 150.0,
}
FRAME_MS = 10
TAIL_MS = 5
CUT_DB = 6.0          # last 5 ms within 6 dB of the loudest 10 ms frame → cut
MIN_GAP_MS = 120      # a pause between the carrier phrase and the short line
PAD_MS = 40


def setting(settings: Optional[Dict[str, Any]], key: str) -> Any:
    if settings and settings.get(key) is not None:
        return settings[key]
    return DEFAULTS[key]


def words(text: str) -> List[str]:
    return _WORD_RE.findall(_TAG_RE.sub(" ", text or ""))


def is_short(text: str, settings: Optional[Dict[str, Any]] = None) -> bool:
    w = words(text)
    return 0 < len(w) <= int(setting(settings, "tts_short_line_max_words"))


def _rms(chunk: Sequence[float]) -> float:
    if not chunk:
        return 0.0
    return math.sqrt(sum(float(x) * float(x) for x in chunk) / len(chunk))


def _db(v: float, full: float = 32768.0) -> float:
    return -120.0 if v <= 0 else 20.0 * math.log10(v / full)


def frames(samples: Sequence[float], rate: int, ms: int = FRAME_MS) -> List[float]:
    n = max(1, int(rate * ms / 1000))
    return [_rms(samples[i:i + n]) for i in range(0, len(samples), n)]


def short_problem(text: str, samples: Sequence[float], rate: int, settings: Optional[Dict[str, Any]] = None,
                  syllables: int = 1, voiced_dbfs: float = -40.0) -> Optional[str]:
    """None when fine; otherwise a Russian reason (empty / cut end)."""
    if not bool(setting(settings, "tts_short_line_check")) or not is_short(text, settings):
        return None
    fr = frames(samples, rate)
    voiced_ms = sum(FRAME_MS for f in fr if _db(f) >= voiced_dbfs)
    need = max(int(setting(settings, "tts_short_min_voiced_ms")),
               int(max(1, syllables) * float(setting(settings, "tts_short_voiced_ms_per_syllable"))))
    if voiced_ms < need:
        return "короткая реплика почти пустая: голос %.2f с, нужно ≥%.2f с" % (voiced_ms / 1000, need / 1000)
    # cut: the audio stops while the voice is loud AND what was said is shorter than the word needs
    # (a whole word that merely ends without a tail is not flagged)
    peak = max(fr) if fr else 0.0
    tail_n = max(1, int(rate * TAIL_MS / 1000))
    tail = _rms(samples[-tail_n:])
    cut_need = max(int(setting(settings, "tts_short_cut_min_ms")),
                   int(max(1, syllables) * float(setting(settings, "tts_short_cut_ms_per_syllable"))))
    if peak > 0 and _db(tail) >= _db(peak) - CUT_DB and voiced_ms < cut_need:
        return "короткая реплика обрезана: звук обрывается на полуслове (%.2f с)" % (voiced_ms / 1000)
    return None


def with_context(context: str, text: str) -> str:
    """«<neighbour phrase> <short line>», keeping a leading Fish voice tag first."""
    m = _LEAD_TAG.match(text or "")
    tag, body = (m.group(1) + " ", text[m.end():]) if m else ("", text or "")
    ctx = _TAG_RE.sub(" ", context or "").strip()
    ctx = re.sub(r"\s+", " ", ctx)
    if ctx and ctx[-1] not in ".!?…":
        ctx += "."
    return "%s%s %s" % (tag, ctx, body.strip())


WordTimes = List[Tuple[str, float, float]]


def cut_last_words(samples: Sequence[float], rate: int, n_words: int,
                   word_times: Optional[WordTimes] = None,
                   voiced_dbfs: float = -40.0) -> Tuple[Optional[List[float]], str]:
    """The tail with the last ``n_words`` words: (samples, "asr" | "energy") or (None, reason)."""
    pad = int(rate * PAD_MS / 1000)
    if word_times and len(word_times) >= n_words:
        start = max(0, int(word_times[-n_words][1] * rate) - pad)
        return list(samples[start:]), "asr"
    fr = frames(samples, rate)
    voiced = [_db(f) >= voiced_dbfs for f in fr]
    if not any(voiced):
        return None, "в синтезе нет голоса"
    last = max(i for i, v in enumerate(voiced) if v)
    i = last
    while i >= 0 and voiced[i]:          # back over the final voiced region
        i -= 1
    region_start = i + 1
    gap = 0
    while i >= 0 and not voiced[i]:      # the pause before it
        gap += 1
        i -= 1
    if i < 0 or gap * FRAME_MS < MIN_GAP_MS:
        return None, "не найдена пауза перед короткой репликой"
    start = max(0, region_start * int(rate * FRAME_MS / 1000) - pad)
    return list(samples[start:]), "energy"


def asr_word_times(samples: Sequence[float], rate: int, settings: Optional[Dict[str, Any]] = None) -> Optional[WordTimes]:
    """Word timestamps from the in-process ASR when it is configured; None otherwise (energy cut)."""
    model = str((settings or {}).get("tts_garble_asr_model") or "").strip()
    if not model:
        return None
    try:
        from localplaytts.tts import garble
        fn: Optional[Callable[..., Any]] = getattr(garble, "word_timestamps", None)
        if fn is None:
            return None
        return fn(samples, rate, settings)
    except Exception:  # noqa: BLE001 — the energy cut is the fallback
        return None
