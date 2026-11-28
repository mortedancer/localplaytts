"""Sanity check of a synthesized utterance (pc-run-fixes #3b).

The PC run showed short lines ("Слушаю.", "Надоел.", "А!") coming back as 0.16–1.4 s of
near-silence and still being marked ``ready``.  This module measures the audio against
the text it is supposed to contain and returns a readable Russian reason when it is
too short, too long, too quiet or mostly silent.  Pure Python (no numpy) so it runs in
tests and on the box.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯaeiouyAEIOUY")
_TAG_RE = re.compile(r"\[[^\]]*\]|<[^>]*>")

DEFAULTS: Dict[str, Any] = {
    "tts_validate_enabled": True,
    # Extra attempts after the first one (each with a different derived seed).
    "tts_retry_attempts": 2,
    "tts_min_ms_per_syllable": 90.0,
    "tts_min_duration_ms": 250,
    "tts_max_ms_per_syllable": 700.0,
    "tts_max_extra_ms": 3000,
    "tts_min_rms_dbfs": -45.0,
    "tts_voiced_threshold_dbfs": -40.0,
    "tts_min_voiced_ratio": 0.3,
}


def setting(settings: Optional[Dict[str, Any]], key: str) -> Any:
    if settings and settings.get(key) is not None:
        return settings[key]
    return DEFAULTS[key]


def count_syllables(text: str) -> int:
    """Vowel count of the spoken text (markup tags and stress marks ignored)."""
    plain = _TAG_RE.sub(" ", text or "")
    return sum(1 for ch in plain if ch in VOWELS)


def count_letters(text: str) -> int:
    plain = _TAG_RE.sub(" ", text or "")
    return sum(1 for ch in plain if ch.isalpha())


def _dbfs(rms: float) -> float:
    if rms <= 0:
        return -120.0
    return 20.0 * math.log10(rms)


@dataclass
class AudioStats:
    duration_ms: int
    rms_dbfs: float
    voiced_ratio: float
    peak: float


@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    problems: List[str] = field(default_factory=list)
    stats: Optional[AudioStats] = None
    expected_min_ms: int = 0
    expected_max_ms: int = 0
    syllables: int = 0
    # pc-run-fixes-4: non-blocking warnings about the CHECK itself (e.g. the garble ASR
    # failed and only the heuristics judged this take). The queue writes them as WARN.
    notes: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        st = self.stats
        return {
            "ok": self.ok,
            "reason": self.reason,
            "problems": list(self.problems),
            "duration_ms": st.duration_ms if st else 0,
            "rms_dbfs": round(st.rms_dbfs, 1) if st else None,
            "voiced_ratio": round(st.voiced_ratio, 3) if st else None,
            "expected_min_ms": self.expected_min_ms,
            "expected_max_ms": self.expected_max_ms,
            "syllables": self.syllables,
            "notes": list(self.notes),
        }


def audio_stats(samples: Sequence[float], sample_rate: int, threshold_dbfs: float = -40.0,
                frame_ms: int = 20, int16: bool = True) -> AudioStats:
    """RMS (dBFS), share of 20 ms frames above ``threshold_dbfs``, duration."""
    n = len(samples)
    sr = max(1, int(sample_rate))
    scale = 32768.0 if int16 else 1.0
    if n == 0:
        return AudioStats(0, -120.0, 0.0, 0.0)
    frame = max(1, int(sr * frame_ms / 1000))
    thr = 10 ** (threshold_dbfs / 20.0)
    total_sq = 0.0
    peak = 0.0
    frames = 0
    voiced = 0
    for start in range(0, n, frame):
        chunk = samples[start:start + frame]
        sq = 0.0
        for s in chunk:
            v = s / scale
            sq += v * v
            a = abs(v)
            if a > peak:
                peak = a
        total_sq += sq
        frames += 1
        if math.sqrt(sq / len(chunk)) >= thr:
            voiced += 1
    rms = math.sqrt(total_sq / n)
    return AudioStats(int(round(n / sr * 1000)), _dbfs(rms), voiced / frames, peak)


def validate_utterance(text: str, samples: Sequence[float], sample_rate: int,
                       settings: Optional[Dict[str, Any]] = None, rate: Optional[float] = None,
                       int16: bool = True) -> Verdict:
    syl = count_syllables(text)
    if syl == 0:
        # No vowels (e.g. «Хм», «Пст»): judge by letters, roughly one syllable per 2 letters.
        syl = max(1, (count_letters(text) + 1) // 2)
    speed = float(rate) if rate and rate > 0 else 1.0
    min_ms = max(int(setting(settings, "tts_min_duration_ms")),
                 int(syl * float(setting(settings, "tts_min_ms_per_syllable")) / speed))
    max_ms = int(syl * float(setting(settings, "tts_max_ms_per_syllable")) / speed) + int(
        setting(settings, "tts_max_extra_ms"))
    st = audio_stats(samples, sample_rate, float(setting(settings, "tts_voiced_threshold_dbfs")), int16=int16)
    problems: List[str] = []
    notes: List[str] = []
    voiced_ms = int(st.duration_ms * st.voiced_ratio)
    if st.duration_ms < min_ms:
        problems.append("too short: %.2f s, expected at least %.2f s for %d syllable(s)"
                        % (st.duration_ms / 1000, min_ms / 1000, syl))
    elif st.duration_ms > max_ms:
        problems.append("too long: %.2f s, expected at most %.2f s for %d syllable(s)"
                        % (st.duration_ms / 1000, max_ms / 1000, syl))
    if st.rms_dbfs < float(setting(settings, "tts_min_rms_dbfs")):
        problems.append("too quiet: %.0f dBFS (threshold %.0f)"
                        % (st.rms_dbfs, float(setting(settings, "tts_min_rms_dbfs"))))
    if st.voiced_ratio < float(setting(settings, "tts_min_voiced_ratio")) or (
        st.duration_ms >= min_ms and voiced_ms < min_ms * 0.5
    ):
        problems.append("almost silence: sound in %d%% of the duration (%.2f s), need at least %d%%"
                        % (round(st.voiced_ratio * 100), voiced_ms / 1000,
                           round(float(setting(settings, "tts_min_voiced_ratio")) * 100)))
    if not problems and int16:
        # pc7 D9: one-word lines that are empty or cut ("Кир.", "Да.", "М.")
        from localplaytts.tts.short_lines import short_problem

        sp = short_problem(text, samples, sample_rate, settings, syllables=syl,
                           voiced_dbfs=float(setting(settings, "tts_voiced_threshold_dbfs")))
        if sp:
            problems.append(sp)
    if not problems:
        # pc-run-fixes-2 #8: optional «каша» detector (OFF by default).
        from localplaytts.tts.garble import garble_check

        garbled, asr_error = garble_check(text, samples, sample_rate, settings, int16=int16)
        if garbled:
            problems.append(garbled)
        if asr_error:
            notes.append("Garble detector: ASR failed (%s) — line «%s» was checked with heuristics only."
                         % (asr_error, _short(text)))
    reason = ""
    if problems:
        reason = "The synthesis does not match line «%s»: %s." % (_short(text), "; ".join(problems))
    return Verdict(not problems, reason, problems, st, min_ms, max_ms, syl, notes)


def _short(text: str, limit: int = 40) -> str:
    plain = re.sub(r"\s+", " ", _TAG_RE.sub(" ", text or "")).strip()
    return plain if len(plain) <= limit else plain[: limit - 1] + "…"


def revoice_seed(base: int, run: int) -> int:
    """pc-run-fixes-6: base seed of the ``run``-th synthesis of a line (run 0 = the line's own
    deterministic seed). Far from the retry offsets (attempt * 7919), so a re-voice never
    replays an earlier attempt."""
    run = int(run or 0)
    if run <= 0:
        return int(base) & 0x7FFFFFFF
    return (int(base) + run * 1000003 + ((run * 0x9E3779B1) & 0x7FFFFF)) & 0x7FFFFFFF


def retry_seed(base: int, attempt: int) -> int:
    """Attempt 0 keeps the line's seed; retries use fixed offsets (still reproducible)."""
    return (int(base) + attempt * 7919) & 0x7FFFFFFF
