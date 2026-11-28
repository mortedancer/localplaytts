"""Voice-reference sanity check and normalization (pc-run-fixes-5 #4).

pc_run_2711c §11.4: КИРА's reference was replaced by a 13.3 s clip at RMS −36.5 dBFS (peak
−20 dBFS); the Base clone then returned 0.16 s of silence (−93 dBFS) for EVERY line, three
attempts each.  Nothing warned at upload.  Now the upload (and the character page) reports
duration / RMS / peak / voiced share with readable warnings, and offers normalization.
Pure stdlib, 16-bit PCM WAV (the upload is converted to mono 24 kHz s16 by ffmpeg).
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono

MIN_RMS_DBFS = -30.0        # quieter than this → warning + «Нормализовать»
TARGET_RMS_DBFS = -20.0     # normalization target …
MAX_PEAK_DBFS = -1.0        # … without pushing peaks above this
MIN_SEC, MAX_SEC = 3.0, 15.0
MIN_VOICED = 0.3
# pc-run-fixes-6 (do_utra #2): КИРА's reference (speech ≈ −30, pauses ≈ −50 dBFS → ≈20 dB) made
# the clone return 0.16 s of silence on short lines even after normalization (it lifts the
# noise too). afftdn (≈30 dB) fixed 10 of 12. Below MIN_SNR_DB → warning + «Очистить от шума».
MIN_SNR_DB = 25.0
MAX_NOISE_DBFS = -45.0
AUTO_TRIM_SEC = 12.0
MAX_UPLOAD_SEC = 600.0
_FRAME_MS = 20
_VOICED_DBFS = -40.0
# Yuzi #8: the speech share must not depend on the gain — «Нормализовать громкость» lifted a
# quiet take above the fixed −40 dBFS line and “almost no speech” vanished although nothing
# changed in the recording. A frame is speech when it is within _VOICED_REL_DB of the take's own
# speech level (90th percentile), and above an absolute floor of digital near-silence.
_VOICED_REL_DB = 15.0
_VOICED_FLOOR_DBFS = -60.0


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
    noise_db, speech_db = noise_and_speech(samples, sr)
    levels = frame_dbfs(samples, sr)
    thr_db = max(_VOICED_FLOOR_DBFS, speech_db - _VOICED_REL_DB)
    frames = len(levels)
    voiced = sum(1 for v in levels if v >= thr_db)
    zcr = _quiet_zcr(samples, sr)
    return {
        "duration_sec": round(n / sr, 2),
        "rms_dbfs": round(_dbfs(rms), 1),
        "peak_dbfs": round(_dbfs(peak / 32768.0), 1),
        "voiced_ratio": round(voiced / frames, 3) if frames else 0.0,
        "noise_dbfs": round(noise_db, 1),
        "speech_dbfs": round(speech_db, 1),
        "snr_db": round(speech_db - noise_db, 1),
        # the quietest frames are noise (hiss: many zero crossings) or just quiet voicing (a
        # take without pauses) — only the former is a noise measurement
        "noise_measured": bool(zcr >= NOISE_ZCR_MIN),
    }


NOISE_ZCR_MIN = 0.05


def _quiet_zcr(samples: Sequence[int], sample_rate: int) -> float:
    """Mean zero-crossing rate of the quietest 10 % of 20 ms frames (above digital silence)."""
    frame = max(2, int(max(1, int(sample_rate)) * _FRAME_MS / 1000))
    rows = []
    for i in range(0, len(samples) - frame + 1, frame):
        seg = samples[i:i + frame]
        e = sum(float(v) * v for v in seg) / frame
        if e <= (10 ** (-90 / 20.0) * 32768) ** 2:
            continue
        z = sum(1 for k in range(1, frame) if (seg[k - 1] < 0) != (seg[k] < 0)) / frame
        rows.append((e, z))
    if not rows:
        return 0.0
    rows.sort()
    q = rows[:max(1, len(rows) // 10)]
    return sum(z for _, z in q) / len(q)


def frame_dbfs(samples: Sequence[int], sample_rate: int, frame_ms: int = _FRAME_MS) -> List[float]:
    """RMS level (dBFS) of consecutive frames."""
    frame = max(1, int(max(1, int(sample_rate)) * frame_ms / 1000))
    out: List[float] = []
    for i in range(0, len(samples) - frame + 1, frame):
        seg = samples[i:i + frame]
        out.append(_dbfs(math.sqrt(sum(float(v) * v for v in seg) / frame) / 32768.0))
    return out


def _pct(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return -120.0
    k = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[k]


def noise_and_speech(samples: Sequence[int], sample_rate: int) -> Tuple[float, float]:
    """(noise floor, speech level) in dBFS: the 10th / 90th percentile of 20 ms frame levels.
    Pauses between phrases give the floor; digital silence (< −90 dBFS) is not noise."""
    levels = sorted(v for v in frame_dbfs(samples, sample_rate) if v > -90.0)
    if not levels:
        return -120.0, -120.0
    return _pct(levels, 0.10), _pct(levels, 0.90)


def warnings_for(stats: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    if stats["rms_dbfs"] < MIN_RMS_DBFS:
        out.append("reference is quiet: RMS %.1f dBFS (must not be quieter than %.0f dBFS) — cloning from a quiet reference often "
                   "yields silence instead of lines; normalize the loudness or re-record"
                   % (stats["rms_dbfs"], MIN_RMS_DBFS))
    if stats["duration_sec"] < MIN_SEC or stats["duration_sec"] > MAX_SEC:
        out.append("reference length %.1f s (need %d–%d s)" % (stats["duration_sec"], MIN_SEC, MAX_SEC))
    if stats["voiced_ratio"] < MIN_VOICED:
        out.append("the reference has almost no speech: sound in only %d%% of the duration"
                   % round(stats["voiced_ratio"] * 100))
    snr = stats.get("snr_db")
    if snr is not None and stats.get("noise_measured") and stats.get("speech_dbfs", -120) > -90 and (
            snr < MIN_SNR_DB or stats.get("noise_dbfs", -120) > MAX_NOISE_DBFS):
        out.append("the reference is noisy: pause noise %.0f dBFS, speech is only %.0f dB above the noise (need ≥ %.0f) — "
                   "cloning from a noisy recording often cuts short lines to silence; click “Denoise” "
                   "or re-record in a quiet room" % (stats["noise_dbfs"], snr, MIN_SNR_DB))
    if stats["peak_dbfs"] >= -0.1:
        out.append("the reference has clipping (peak %.1f dBFS)" % stats["peak_dbfs"])
    return out


def check(samples: Sequence[int], sample_rate: int) -> Dict[str, Any]:
    stats = analyze(samples, sample_rate)
    warns = warnings_for(stats)
    noisy = bool(stats.get("noise_measured")) and stats["speech_dbfs"] > -90 and (
        stats["snr_db"] < MIN_SNR_DB or stats["noise_dbfs"] > MAX_NOISE_DBFS)
    return dict(stats, ok=not warns, quiet=stats["rms_dbfs"] < MIN_RMS_DBFS, noisy=noisy,
                warnings=warns, min_rms_dbfs=MIN_RMS_DBFS, min_snr_db=MIN_SNR_DB)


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


def original_backup_path(path: Path, digest: str) -> Path:
    """Where the pre-normalization original of ``path`` is kept: ``<stem>.orig.<sha12>.wav``.

    pc-run-fixes-6 #1: the name is tied to that exact content (the upload), so after
    upload A → normalize → upload B → normalize the backup of B is B, never the old A."""
    return path.with_name("%s.orig.%s.wav" % (path.stem, digest))


def normalize_file(path: Path, backup: Optional[Path] = None) -> Dict[str, Any]:
    """Normalize in place. The file as it was (the upload) is kept as ``backup`` — by default
    ``original_backup_path(path, sha12 of the current content)``; an existing backup is never
    overwritten (same name = same content)."""
    raw = path.read_bytes()
    digest = bytes_digest(raw)
    backup = backup or original_backup_path(path, digest)
    samples, rate = read_pcm16_mono(path)
    if not backup.exists():
        backup.write_bytes(raw)
    out, gain = normalize(samples)
    write_pcm16_mono(path, out, rate)
    res = check(out, rate)
    res["gain_db"] = gain
    res["normalized"] = True
    res["original_file"] = backup.name
    return res


def bytes_digest(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()[:12]


def file_digest(path: Path) -> str:
    return bytes_digest(path.read_bytes())


def is_silent_attempt(attempt: Dict[str, Any]) -> bool:
    """A validator attempt that is (near) silence: KИРА's 0.16 s at −93 dBFS."""
    dur = attempt.get("duration_ms") or 0
    rms = attempt.get("rms_dbfs")
    voiced = attempt.get("voiced_ratio")
    return dur < 500 or (rms is not None and rms < -60) or (voiced is not None and voiced < 0.05)


# --- pc-run-fixes-6 (do_utra #2): noise reduction ----------------------------------------

def noise_gate(samples: Sequence[int], sample_rate: int, noise_dbfs: float,
               open_db: float = 8.0, reduction_db: float = 24.0) -> List[int]:
    """Pure-Python downward expander: 20 ms frames within ``open_db`` of the noise floor are
    attenuated by ``reduction_db`` (gain smoothed between frames). Fallback when ffmpeg's
    afftdn is not available; it cleans the pauses, not the noise under the speech."""
    frame = max(1, int(sample_rate * _FRAME_MS / 1000))
    levels = frame_dbfs(samples, sample_rate)
    floor_gain = 10 ** (-reduction_db / 20.0)
    thr = noise_dbfs + open_db
    gains = [1.0 if lv >= thr else floor_gain for lv in levels]
    # hold one frame open around speech so word edges are not cut
    held = [max(gains[max(0, i - 1):i + 2]) for i in range(len(gains))]
    out = list(samples)
    prev = held[0] if held else 1.0
    for fi, g in enumerate(held):
        start = fi * frame
        for j in range(frame):
            k = start + j
            if k >= len(out):
                break
            cur = prev + (g - prev) * (j + 1) / frame
            out[k] = int(round(out[k] * cur))
        prev = g
    return out


def denoise_file(path: Path, backup: Optional[Path] = None) -> Dict[str, Any]:
    """Clean the reference in place: ffmpeg ``highpass=80 + afftdn`` (noise floor from the
    measurement; the chain that took КИРА from ≈20 to ≈30 dB) then the same gain as
    «Нормализовать»; the pure-Python gate if ffmpeg fails. The file as it was is kept as
    ``backup`` (default: ``original_backup_path(path, sha12)``) — never overwritten."""
    import subprocess
    import tempfile

    raw = path.read_bytes()
    backup = backup or original_backup_path(path, bytes_digest(raw))
    if not backup.exists():
        backup.write_bytes(raw)
    samples, rate = read_pcm16_mono(path)
    before = check(samples, rate)
    nf = max(-80.0, min(-20.0, float(before["noise_dbfs"])))
    method = "afftdn"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "dn.wav"
        proc = subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-i", str(path), "-af",
             "highpass=f=80,afftdn=nf=%d:nr=18:tn=1" % int(round(nf)),
             "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le", str(out)],
            capture_output=True, text=True,
        )
        if proc.returncode == 0 and out.is_file():
            cleaned, rate2 = read_pcm16_mono(out)
            rate = rate2
        else:
            method = "gate"
            cleaned = noise_gate(samples, rate, before["noise_dbfs"])
    gated = noise_gate(cleaned, rate, noise_and_speech(cleaned, rate)[0], reduction_db=12.0)
    cleaned, gain = normalize(gated)
    write_pcm16_mono(path, cleaned, rate)
    after = check(cleaned, rate)
    return dict(after, denoised=True, method=method, gain_db=gain,
                snr_db_before=before["snr_db"], noise_dbfs_before=before["noise_dbfs"],
                rms_dbfs_before=before["rms_dbfs"], original_file=backup.name)


# --- pc-run-fixes-6 (do_utra #4): references longer than 15 s ------------------------------

def best_window(samples: Sequence[int], sample_rate: int, length_sec: float = AUTO_TRIM_SEC,
                step_sec: float = 0.25) -> Tuple[float, float]:
    """(start, end) seconds of the ``length_sec`` window with the most speech and least noise:
    score = share of frames ≥ 12 dB over the file's noise floor + 0.01 × mean level of those
    frames; the edges are then moved (±0.5 s) to the quietest frame so no word is cut."""
    sr = max(1, int(sample_rate))
    dur = len(samples) / sr
    if dur <= length_sec:
        return 0.0, round(dur, 2)
    levels = frame_dbfs(samples, sr)
    fps = 1000.0 / _FRAME_MS
    win = int(length_sec * fps)
    step = max(1, int(step_sec * fps))
    noise = _pct(sorted(v for v in levels if v > -90) or [-120.0], 0.10)
    thr = noise + 12.0
    best, best_i = None, 0
    for i in range(0, max(1, len(levels) - win + 1), step):
        seg = levels[i:i + win]
        speech = [v for v in seg if v >= thr]
        score = len(speech) / max(1, len(seg)) + 0.01 * (sum(speech) / len(speech) if speech else -120.0) / 10.0
        if best is None or score > best:
            best, best_i = score, i

    def quiet_near(idx: int) -> int:
        lo, hi = max(0, idx - int(0.5 * fps)), min(len(levels) - 1, idx + int(0.5 * fps))
        return min(range(lo, hi + 1), key=lambda k: levels[k]) if hi >= lo else idx

    a = quiet_near(best_i)
    b = quiet_near(min(len(levels) - 1, best_i + win))
    start, end = a / fps, (b + 1) / fps
    if end - start > MAX_SEC:
        end = start + MAX_SEC
    if end - start < MIN_SEC:
        start, end = best_i / fps, (best_i + win) / fps
    return round(start, 2), round(min(dur, end), 2)


def peaks(samples: Sequence[int], buckets: int = 300) -> List[float]:
    """Coarse waveform (max |sample| per bucket, 0..1) for the trim picker."""
    n = len(samples)
    if not n:
        return []
    size = max(1, n // buckets)
    out = []
    for i in range(0, n, size):
        seg = samples[i:i + size]
        out.append(round(max(abs(int(v)) for v in seg) / 32768.0, 3))
    return out[:buckets + 1]
