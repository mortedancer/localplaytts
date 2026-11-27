"""Voice-reference sanity check and normalization (pc-run-fixes-5 #4).

pc_run_2711c §11.4: СОНЯ's reference was replaced by a 13.3 s clip at RMS −36.5 dBFS (peak
−20 dBFS); the Base clone then returned 0.16 s of silence (−93 dBFS) for EVERY line, three
attempts each.  Nothing warned at upload.  Now the upload (and the character page) reports
duration / RMS / peak / voiced share with readable warnings, and offers normalization.
Pure stdlib, 16-bit PCM WAV (the upload is converted to mono 24 kHz s16 by ffmpeg).
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono

MIN_RMS_DBFS = -30.0        # quieter than this → warning + «Нормализовать»
TARGET_RMS_DBFS = -20.0     # normalization target …
MAX_PEAK_DBFS = -1.0        # … without pushing peaks above this
MIN_SEC, MAX_SEC = 3.0, 15.0
MIN_VOICED = 0.3
_FRAME_MS = 20
_VOICED_DBFS = -40.0


def _dbfs(x: float) -> float:
    return 20.0 * math.log10(x) if x > 0 else -120.0


def analyze(samples: Sequence[int], sample_rate: int) -> Dict[str, Any]:
    n = len(samples)
    sr = max(1, int(sample_rate))
    if not n:
        return {"duration_sec": 0.0, "rms_dbfs": -120.0, "peak_dbfs": -120.0, "voiced_ratio": 0.0}
    acc = 0.0
    peak = 0
    for v in samples:
        acc += float(v) * v
        a = -v if v < 0 else v
        if a > peak:
            peak = a
    rms = math.sqrt(acc / n) / 32768.0
    frame = max(1, int(sr * _FRAME_MS / 1000))
    thr = 10 ** (_VOICED_DBFS / 20.0) * 32768.0
    frames = voiced = 0
    for i in range(0, n - frame + 1, frame):
        seg = samples[i:i + frame]
        frames += 1
        if math.sqrt(sum(float(v) * v for v in seg) / frame) >= thr:
            voiced += 1
    return {
        "duration_sec": round(n / sr, 2),
        "rms_dbfs": round(_dbfs(rms), 1),
        "peak_dbfs": round(_dbfs(peak / 32768.0), 1),
        "voiced_ratio": round(voiced / frames, 3) if frames else 0.0,
    }


def warnings_for(stats: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    if stats["rms_dbfs"] < MIN_RMS_DBFS:
        out.append("референс тихий: RMS %.1f dBFS (нужно не тише %.0f dBFS) — клон на тихом референсе часто "
                   "выдаёт тишину вместо реплик; нормализуйте громкость или перезапишите"
                   % (stats["rms_dbfs"], MIN_RMS_DBFS))
    if stats["duration_sec"] < MIN_SEC or stats["duration_sec"] > MAX_SEC:
        out.append("длина референса %.1f с (нужно %d–%d с)" % (stats["duration_sec"], MIN_SEC, MAX_SEC))
    if stats["voiced_ratio"] < MIN_VOICED:
        out.append("в референсе почти нет речи: звук только в %d%% длительности"
                   % round(stats["voiced_ratio"] * 100))
    if stats["peak_dbfs"] >= -0.1:
        out.append("в референсе есть клиппинг (пик %.1f dBFS)" % stats["peak_dbfs"])
    return out


def check(samples: Sequence[int], sample_rate: int) -> Dict[str, Any]:
    stats = analyze(samples, sample_rate)
    warns = warnings_for(stats)
    return dict(stats, ok=not warns, quiet=stats["rms_dbfs"] < MIN_RMS_DBFS, warnings=warns,
                min_rms_dbfs=MIN_RMS_DBFS)


def check_file(path: Path) -> Dict[str, Any]:
    samples, rate = read_pcm16_mono(path)
    return check(samples, rate)


def normalize(samples: Sequence[int], target_rms_dbfs: float = TARGET_RMS_DBFS,
              max_peak_dbfs: float = MAX_PEAK_DBFS) -> Tuple[List[int], float]:
    """Gain towards the target RMS, limited so the peak stays ≤ max_peak_dbfs. (samples, gain dB)."""
    st = analyze(samples, 24000)
    if st["rms_dbfs"] <= -119 or st["peak_dbfs"] <= -119:
        return list(samples), 0.0
    gain_db = min(target_rms_dbfs - st["rms_dbfs"], max_peak_dbfs - st["peak_dbfs"])
    gain_db = max(0.0, gain_db)  # never make it quieter
    g = 10 ** (gain_db / 20.0)
    return [max(-32768, min(32767, int(round(v * g)))) for v in samples], round(gain_db, 1)


def normalize_file(path: Path, backup: Path) -> Dict[str, Any]:
    """Normalize in place; the first original is kept as ``backup`` (never overwritten)."""
    samples, rate = read_pcm16_mono(path)
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    out, gain = normalize(samples)
    write_pcm16_mono(path, out, rate)
    res = check(out, rate)
    res["gain_db"] = gain
    res["normalized"] = True
    return res


def file_digest(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()[:12]


def is_silent_attempt(attempt: Dict[str, Any]) -> bool:
    """A validator attempt that is (near) silence: KИРА's 0.16 s at −93 dBFS."""
    dur = attempt.get("duration_ms") or 0
    rms = attempt.get("rms_dbfs")
    voiced = attempt.get("voiced_ratio")
    return dur < 500 or (rms is not None and rms < -60) or (voiced is not None and voiced < 0.05)
