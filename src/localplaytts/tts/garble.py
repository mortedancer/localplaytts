"""Optional detector of garbled speech at normal length and volume (pc-run-fixes-2 #8).

The base validator (tts/validate.py) catches silence, clipping-short and overlong takes,
but the maintainer's PC run also had “garble”: right duration, right loudness, no words.  This module
is OFF by default (setting ``tts_garble_check_enabled``) and works in two tiers:

1. ASR (only if ``tts_garble_asr_model`` names a faster-whisper model — a folder or a
   name like "medium" already in the local HF cache — and the package imports; always
   ``local_files_only=True``, never downloads): the transcript must resemble the
   expected text (character similarity ≥ ``tts_garble_asr_min_similarity``).
   Measured on the maintainer's PC takes: Qwen “garble” is usually VOICED babble (“MONOTO SONONONO”),
   which only ASR catches.
2. Spectral/pitch heuristics, pure Python (fallback): on 40 ms frames resampled to 4 kHz, real
   speech has many periodic (voiced) frames whose pitch moves smoothly.  Noise-like mush
   has few periodic frames; «warbling» mush has a pitch that jumps frame to frame.
"""
from __future__ import annotations

import array
import collections
import difflib
import json
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Sequence, Tuple

DEFAULTS: Dict[str, Any] = {
    "tts_garble_check_enabled": False,
    "tts_garble_min_periodic_ratio": 0.2,
    "tts_garble_max_pitch_jump_ratio": 0.35,
    "tts_garble_asr_model": "",
    "tts_garble_asr_device": "cpu",
    "tts_garble_asr_min_similarity": 0.45,
    # pc-run-fixes-3 #3: external python with faster_whisper (the app venv may have none),
    # e.g. C:\\pys\\Python310\\python.exe; run as a subprocess worker, nothing is installed.
    "tts_garble_asr_python": "",
    # pc-run-fixes-4: max seconds for one worker answer (start, model load + transcription).
    "tts_garble_asr_timeout_s": 300,
    # pc-run-fixes-5 #1: per-clip transcription timeout = max(this, 3 × clip + 10 s); on expiry
    # the take counts as “not recognized” (bad) and the worker is killed and restarted.
    "tts_garble_asr_clip_timeout_s": 30,
    # decode limits against whisper looping on gibberish (127–220 s per 8–11 s clip on the PC)
    "tts_garble_asr_no_speech_threshold": 0.6,
    "tts_garble_asr_max_tokens_per_s": 12,
    # pc-run-fixes-5 #2: stricter similarity for lines of 3+ words (live ≥0.636, shuffled ≤0.47)
    "tts_garble_asr_min_similarity_long": 0.55,
}

_TAG_RE = re.compile(r"\[[^\]]*\]|<[^>]*>")
_TARGET_SR = 4000
_FRAME_MS = 40
_HOP_MS = 20
_MIN_LAG = 10   # 400 Hz at 4 kHz
_MAX_LAG = 66   # ~60 Hz
_PERIODIC_R = 0.5
_JUMP = math.log(1.3)


def _setting(settings: Optional[Dict[str, Any]], key: str) -> Any:
    if settings and settings.get(key) is not None:
        return settings[key]
    return DEFAULTS[key]


def _downsample(samples: Sequence[float], sample_rate: int, int16: bool) -> List[float]:
    scale = 32768.0 if int16 else 1.0
    factor = max(1, int(round(sample_rate / _TARGET_SR)))
    out = []
    n = len(samples) - len(samples) % factor
    for i in range(0, n, factor):
        acc = 0.0
        for j in range(i, i + factor):
            acc += samples[j]
        out.append(acc / factor / scale)
    return out


def pitch_track(samples: Sequence[float], sample_rate: int, int16: bool = True,
                threshold_dbfs: float = -40.0) -> Tuple[int, List[Optional[float]]]:
    """(number of loud frames, per loud frame: pitch in Hz if periodic else None)."""
    x = _downsample(samples, sample_rate, int16)
    sr = _TARGET_SR if sample_rate >= _TARGET_SR else sample_rate
    frame = int(sr * _FRAME_MS / 1000)
    hop = int(sr * _HOP_MS / 1000)
    thr = 10 ** (threshold_dbfs / 20.0)
    loud = 0
    track: List[Optional[float]] = []
    for start in range(0, max(0, len(x) - frame), hop):
        seg = x[start:start + frame]
        mean = sum(seg) / frame
        seg = [v - mean for v in seg]
        energy = sum(v * v for v in seg)
        if math.sqrt(energy / frame) < thr:
            continue
        loud += 1
        best_r, best_lag = 0.0, 0
        for lag in range(_MIN_LAG, min(_MAX_LAG, frame - 1) + 1):
            a = seg[:-lag]
            b = seg[lag:]
            num = 0.0
            ea = 0.0
            eb = 0.0
            for u, v in zip(a, b):
                num += u * v
                ea += u * u
                eb += v * v
            if ea <= 0 or eb <= 0:
                continue
            r = num / math.sqrt(ea * eb)
            if r > best_r:
                best_r, best_lag = r, lag
        track.append(sr / best_lag if best_r >= _PERIODIC_R and best_lag else None)
    return loud, track


def heuristic_problem(samples: Sequence[float], sample_rate: int, settings: Optional[Dict[str, Any]] = None,
                      int16: bool = True) -> Tuple[Optional[str], Dict[str, float]]:
    loud, track = pitch_track(samples, sample_rate, int16)
    if loud < 5:
        return None, {"loud_frames": loud}  # too little sound to judge (validator handles silence)
    pitches = [p for p in track if p]
    periodic = len(pitches) / loud
    jumps = 0
    pairs = 0
    # Neighbouring periodic frames (at most one non-periodic frame between them).
    voiced_idx = [i for i, p in enumerate(track) if p]
    for i, j in zip(voiced_idx, voiced_idx[1:]):
        if j - i <= 2:
            a, b = track[i], track[j]
            pairs += 1
            ratio = abs(math.log(b / a))
            # An octave error (×2 / ×0.5) is a tracker artefact, not a jump.
            if ratio > _JUMP and abs(ratio - math.log(2)) > 0.12:
                jumps += 1
    jump_ratio = jumps / pairs if pairs else 0.0
    stats = {"loud_frames": loud, "periodic_ratio": round(periodic, 3), "pitch_jump_ratio": round(jump_ratio, 3)}
    min_periodic = float(_setting(settings, "tts_garble_min_periodic_ratio"))
    max_jump = float(_setting(settings, "tts_garble_max_pitch_jump_ratio"))
    if periodic < min_periodic:
        return ("looks like garble: voiced (periodic) segments %d%% with a threshold of %d%%"
                % (round(periodic * 100), round(min_periodic * 100))), stats
    if pairs >= 4 and jump_ratio > max_jump:
        return ("looks like garble: pitch jumps in %d%% of neighbouring frames (threshold %d%%)"
                % (round(jump_ratio * 100), round(max_jump * 100))), stats
    return None, stats


def _words(text: str) -> List[str]:
    t = _TAG_RE.sub(" ", (text or "").replace("\u0301", "")).lower().replace("\u0451", "\u0435")
    return re.findall(r"[a-z\u0430-\u044F]+", t)


_NUMERAL_RE = re.compile(
    r"^(\u043D\u043E\u043B\u044C|\u043D\u043E\u043B|\u043E\u0434\u0438\u043D|\u043E\u0434\u043D|\u0434\u0432\u0430|\u0434\u0432\u0435|\u0434\u0432\u0443\u0445|\u0434\u0432\u0443\u043C|\u0442\u0440[\u0435\u0451]\u0445|\u0442\u0440\u0438|\u0447\u0435\u0442\u044B\u0440|\u043F\u044F\u0442|\u0448\u0435\u0441\u0442|\u0441\u0435\u043C|\u0432\u043E\u0441\u0435\u043C|\u0434\u0435\u0432\u044F\u0442|\u0434\u0435\u0441\u044F\u0442|"
    r"\u043E\u0434\u0438\u043D\u043D\u0430\u0434\u0446\u0430\u0442|\u0434\u0432\u0435\u043D\u0430\u0434\u0446\u0430\u0442|\u0442\u0440\u0438\u043D\u0430\u0434\u0446\u0430\u0442|\u0447\u0435\u0442\u044B\u0440\u043D\u0430\u0434\u0446\u0430\u0442|\u043F\u044F\u0442\u043D\u0430\u0434\u0446\u0430\u0442|\u0448\u0435\u0441\u0442\u043D\u0430\u0434\u0446\u0430\u0442|\u0441\u0435\u043C\u043D\u0430\u0434\u0446\u0430\u0442|\u0432\u043E\u0441\u0435\u043C\u043D\u0430\u0434\u0446\u0430\u0442|"
    r"\u0434\u0435\u0432\u044F\u0442\u043D\u0430\u0434\u0446\u0430\u0442|\u0434\u0432\u0430\u0434\u0446\u0430\u0442|\u0442\u0440\u0438\u0434\u0446\u0430\u0442|\u0441\u043E\u0440\u043E\u043A|\u043F\u043E\u043B\u0442\u043E\u0440|\u0441\u0442\u043E|\u0434\u0432\u0435\u0441\u0442\u0438|\u0442\u0440\u0438\u0441\u0442\u0430|\u0442\u044B\u0441\u044F\u0447)")


def similarity(expected: str, heard: str) -> float:
    """Mean of character- and word-level similarity (yo-fold, stress and tags ignored).

    pc-run-fixes-3 #3 (medium transcripts from the PC): ASR writes numbers as digits
    («\u0431\u0435\u0437 10-\u0442\u0438 \u0447\u0430\u0441», «\u043C\u0438\u043D\u0443\u0442 20») — when the transcript has digits, numerals are dropped
    on both sides. One- or two-word lines are compared by characters only («\u044D\u0442\u0430» vs «\u042D\u0442\u043E»).
    """
    a, b = _words(expected), _words(heard)
    if re.search(r"\d", heard or ""):
        a = [w for w in a if not _NUMERAL_RE.match(w)]
        b = [w for w in b if not _NUMERAL_RE.match(w) and w not in {"\u0442\u0438", "\u043C\u0438", "\u0445", "\u0433\u043E", "\u0439"}]
    chars = difflib.SequenceMatcher(None, "".join(a), "".join(b)).ratio()
    if len(a) <= 2:
        return chars
    words = difflib.SequenceMatcher(None, a, b).ratio()
    return (chars + words) / 2


def _inprocess_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:  # noqa: BLE001
        return False


# --- ASR tier status, probe, external worker (pc-run-fixes-3 #3, pc-run-fixes-4) -------------

_log = logging.getLogger("localplaytts.garble_asr")

#: The worker script lives in its OWN package folder (localplaytts/asrworker): run as a script,
#: its folder becomes sys.path[0], so nothing stdlib-named (queue.py!) may sit next to it.
WORKER_SCRIPT = Path(__file__).resolve().parent.parent / "asrworker" / "garble_asr_worker.py"

PROBE_OK_TTL_S = 1800.0     # a passed probe is trusted for 30 min (errors in real use override it)
PROBE_FAIL_TTL_S = 60.0     # a failed probe is retried after a minute
ERROR_COOLDOWN_S = 60.0     # after an ASR failure, don't respawn the worker for every line

_LOCK = threading.RLock()
_START_LOCK = threading.Lock()
_PROBE_CACHE: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
_PROBING: Dict[Tuple[str, str, str], threading.Thread] = {}
_LAST_ERROR: Dict[str, Dict[str, Any]] = {}   # python path ("" = in-process) -> {"error", "at"}
_EXTERNAL: Dict[str, Any] = {}

CLIP_TIMEOUT_FACTOR = 3.0
CLIP_TIMEOUT_EXTRA_S = 10.0
LONG_LINE_WORDS = 3
_WORD_RE = re.compile(r"[^\W\d_]+")


class AsrClipTimeout(RuntimeError):
    """Transcription of ONE clip took longer than its timeout (whisper looping on gibberish)."""

    def __init__(self, seconds: float, killed: bool = True):
        super().__init__("ASR did not finish in %d s" % round(seconds))
        self.seconds = seconds
        # pc-run-fixes-6 #3: False when the worker stopped itself at the soft deadline (alive,
        # model still loaded); True when the parent's hard timeout had to kill it.
        self.killed = killed


def hard_timeout(clip_limit_s: float) -> float:
    """The parent's backstop over the worker's own (soft) per-clip deadline."""
    return clip_limit_s + max(2.0, 0.5 * clip_limit_s)


def clip_timeout(clip_seconds: float, settings: Optional[Dict[str, Any]] = None) -> float:
    """max(floor, 3 × clip + 10 s); floor = tts_garble_asr_clip_timeout_s (30 s)."""
    try:
        floor = float(_setting(settings, "tts_garble_asr_clip_timeout_s"))
    except (TypeError, ValueError):
        floor = float(DEFAULTS["tts_garble_asr_clip_timeout_s"])
    return max(floor, CLIP_TIMEOUT_FACTOR * max(0.0, clip_seconds) + CLIP_TIMEOUT_EXTRA_S)


def decode_options(clip_seconds: float, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """faster-whisper transcribe() options that keep it from looping on babble."""
    per_s = float(_setting(settings, "tts_garble_asr_max_tokens_per_s") or 12)
    return {
        "condition_on_previous_text": False,
        "no_speech_threshold": float(_setting(settings, "tts_garble_asr_no_speech_threshold")),
        "max_new_tokens": int(max(32, min(224, per_s * max(0.0, clip_seconds) + 16))),
        "temperature": 0.0,          # no temperature-fallback re-decoding loops
        "without_timestamps": True,
    }


def similarity_limit(text: str, settings: Optional[Dict[str, Any]] = None) -> float:
    """0.45 for short lines; ≥0.55 for lines of 3+ words (pc-run-fixes-5 #2)."""
    base = float(_setting(settings, "tts_garble_asr_min_similarity"))
    words = len(_WORD_RE.findall(_TAG_RE.sub(" ", text or "")))
    if words >= LONG_LINE_WORDS:
        return max(base, float(_setting(settings, "tts_garble_asr_min_similarity_long")))
    return base


def judge_similarity(text: str, heard: str, sim: float,
                     settings: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Problem text if the transcript is too far from the line, else None."""
    limit = similarity_limit(text, settings)
    if sim < limit:
        return ("recognized “%s” instead of the line (similarity %d%%, threshold %d%%)"
                % ((heard or "").strip()[:60], round(sim * 100), round(limit * 100)))
    return None


_HEUR_ONLY = "heuristics only; they do not catch voiced garble"


def _inprocess_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:  # noqa: BLE001
        return False


def _timeout(settings: Optional[Dict[str, Any]]) -> float:
    try:
        return max(5.0, float(_setting(settings, "tts_garble_asr_timeout_s")))
    except (TypeError, ValueError):
        return float(DEFAULTS["tts_garble_asr_timeout_s"])


def last_error(py: str = "") -> Optional[Dict[str, Any]]:
    with _LOCK:
        err = _LAST_ERROR.get(py)
        return dict(err) if err else None


def _record_error(py: str, message: str) -> None:
    with _LOCK:
        _LAST_ERROR[py] = {"error": message, "at": time.time()}
    _log.warning("Garble detector: ASR failed (%s): %s", py or "inside the API", message)


def _clear_error(py: str) -> None:
    with _LOCK:
        _LAST_ERROR.pop(py, None)


def asr_status(settings: Optional[Dict[str, Any]] = None, probe: bool = True,
               wait: bool = True) -> Dict[str, Any]:
    """Which ASR tier the garble check really uses, with a readable warning if it cannot.

    mode: off (detector disabled) | none (no model set) | inprocess | external (worker
    answered a real mini-transcription) | checking (probe running in background, ``wait=False``)
    | unavailable (python missing / faster_whisper does not import) | error (ASR starts but
    transcription fails — in the probe or on real lines; heuristics only).
    ``probe=False`` skips the worker probe (no subprocess at all).
    """
    enabled = bool(_setting(settings, "tts_garble_check_enabled"))
    model = str(_setting(settings, "tts_garble_asr_model") or "").strip()
    py = str(_setting(settings, "tts_garble_asr_python") or "").strip()
    device = str(_setting(settings, "tts_garble_asr_device") or "cpu")
    out: Dict[str, Any] = {"enabled": enabled, "model": model, "python": py, "mode": "off", "warning": None,
                           "verified": False, "error": None}
    if not enabled:
        return out
    if not model:
        out["mode"] = "none"
        out["warning"] = ("Garble detector: ASR is not configured (tts_garble_asr_model is empty) — only "
                          "heuristics; they do not catch voiced mumbling.")
        return out
    err = last_error(py)
    if py:
        if not os.path.isfile(py):
            out["mode"] = "unavailable"
            out["warning"] = ("Garble detector: the external ASR python is not working (%s): file not found — %s."
                              % (py, _HEUR_ONLY))
            return out
        if err:
            out["mode"] = "error"
            out["error"] = err["error"]
            out["warning"] = ("Garble detector: ASR in the external python (%s) is crashing: %s — %s."
                              % (py, err["error"], _HEUR_ONLY))
            return out
        if not probe:
            out["mode"] = "external"
            return out
        res = probe_external(py, model, device, _timeout(settings), wait=wait)
        if res is None:
            out["mode"] = "checking"
            out["note"] = "Garble detector: probing the ASR worker with a test transcription…"
            return out
        if res["ok"]:
            out["mode"] = "external"
            out["verified"] = True
            return out
        out["error"] = res["why"]
        if res["kind"] == "start":
            out["mode"] = "unavailable"
            out["warning"] = ("Garble detector: the external ASR python is not working (%s): %s — %s."
                              % (py, res["why"], _HEUR_ONLY))
        else:
            out["mode"] = "error"
            out["warning"] = ("Garble detector: the probe transcription in the external python (%s) failed: %s — %s."
                              % (py, res["why"], _HEUR_ONLY))
        return out
    if _inprocess_available():
        if err:
            out["mode"] = "error"
            out["error"] = err["error"]
            out["warning"] = "Garble detector: ASR is crashing: %s — %s." % (err["error"], _HEUR_ONLY)
            return out
        out["mode"] = "inprocess"
        return out
    out["mode"] = "unavailable"
    out["warning"] = ("Garble detector: faster_whisper is not in the app environment, the ASR layer is off — "
                      "heuristics only. Set tts_garble_asr_python (a python that has "
                      "faster_whisper, for example C:\\pys\\Python310\\python.exe).")
    return out


def _probe_samples() -> List[int]:
    """0.8 s of a soft voiced-like tone at 16 kHz: enough to run the whole transcribe path."""
    sr = 16000
    return [int(3000 * math.sin(2 * math.pi * 180 * i / sr) + 1500 * math.sin(2 * math.pi * 360 * i / sr))
            for i in range(int(0.8 * sr))]


def probe_external(py: str, model: str, device: str = "cpu", timeout: float = 300.0,
                   wait: bool = True) -> Optional[Dict[str, Any]]:
    """REAL check of the external worker: start it (same code path as production) and transcribe
    a short clip.  Cached ({"ok", "kind": start|transcribe, "why", "at"}).  With ``wait=False``
    a missing/expired result is computed in a background thread and None is returned."""
    key = (py, model, device)
    with _LOCK:
        cached = _PROBE_CACHE.get(key)
        if cached and time.time() - cached["at"] < (PROBE_OK_TTL_S if cached["ok"] else PROBE_FAIL_TTL_S):
            return dict(cached)
        if not wait:
            th = _PROBING.get(key)
            if th is None or not th.is_alive():
                th = threading.Thread(target=_run_probe, args=(key, timeout), daemon=True,
                                      name="garble-asr-probe")
                _PROBING[key] = th
                th.start()
            return None
    return _run_probe(key, timeout)


def _run_probe(key: Tuple[str, str, str], timeout: float) -> Dict[str, Any]:
    py, model, device = key
    res: Dict[str, Any] = {"ok": True, "kind": "", "why": "", "at": 0.0}
    if not os.path.isfile(py):
        res.update(ok=False, kind="start", why="file not found")
    else:
        try:
            worker = _get_worker(py, timeout)
        except Exception as exc:  # noqa: BLE001
            res.update(ok=False, kind="start", why=str(exc)[:300])
        else:
            path = _write_wav16k(_probe_samples(), 16000, True)
            try:
                worker.transcribe(path, model, device, timeout, opts=decode_options(0.8), load_timeout=timeout)
            except Exception as exc:  # noqa: BLE001
                _drop_worker(py, worker)
                res.update(ok=False, kind="transcribe", why=str(exc)[:300])
            finally:
                _remove(path)
    res["at"] = time.time()
    with _LOCK:
        _PROBE_CACHE[key] = res
    if res["ok"]:
        _clear_error(py)
        _log.info("Garble detector: ASR worker (%s, %s) passed the probe transcription", py, model)
    else:
        _log.warning("Garble detector: the ASR worker probe (%s) failed: %s", py, res["why"])
    return dict(res)


class _ExternalASR:
    """Persistent worker process: `<python> asrworker/garble_asr_worker.py`, JSON lines over
    pipes.  stdout is read by a pump thread (so reads can time out), stderr is copied line by
    line into the API log (logger ``localplaytts.garble_asr``)."""

    def __init__(self, py: str, timeout: float = 60.0):
        import queue as _stdq  # stdlib — garble.py is never run as a script

        self.py = py
        self.lock = threading.Lock()
        self.stderr_tail: Deque[str] = collections.deque(maxlen=40)
        self.loaded: set = set()
        self._lines: "_stdq.Queue[Optional[bytes]]" = _stdq.Queue()
        self._empty = _stdq.Empty
        self.proc = subprocess.Popen([py, str(WORKER_SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd=tempfile.gettempdir(),
                                     env=dict(os.environ, PYTHONIOENCODING="utf-8", HF_HUB_OFFLINE="1"))
        threading.Thread(target=self._pump_stdout, daemon=True, name="garble-asr-stdout").start()
        self._err_thread = threading.Thread(target=self._pump_stderr, daemon=True, name="garble-asr-stderr")
        self._err_thread.start()
        first = self._read(min(timeout, 120.0))
        if not first.get("ok"):
            self.close()
            raise RuntimeError(first.get("error") or "ASR worker failed to start")

    def _pump_stdout(self) -> None:
        try:
            for line in iter(self.proc.stdout.readline, b""):  # type: ignore[union-attr]
                self._lines.put(line)
        except Exception:  # noqa: BLE001
            pass
        self._lines.put(None)

    def _pump_stderr(self) -> None:
        try:
            for raw in iter(self.proc.stderr.readline, b""):  # type: ignore[union-attr]
                text = raw.decode("utf-8", "replace").rstrip()
                if text:
                    self.stderr_tail.append(text)
                    _log.warning("ASR worker [%s] stderr: %s", self.py, text)
        except Exception:  # noqa: BLE001
            pass

    def alive(self) -> bool:
        return self.proc.poll() is None

    def _read(self, timeout: float) -> Dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self.close()  # a hung/looping worker is killed; the next call starts a fresh one
                return {"ok": False, "timeout": True, "error": "ASR worker did not respond in %d s" % round(timeout)}
            try:
                line = self._lines.get(timeout=left)
            except self._empty:
                continue
            if line is None:
                try:
                    rc = self.proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    rc = None
                time.sleep(0.05)  # let the stderr pump catch the last lines
                tail = self.stderr_tail[-1] if self.stderr_tail else ""
                return {"ok": False, "error": "ASR worker exited (code %s)%s" % (rc, (": " + tail) if tail else "")}
            text = line.decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                return json.loads(text)
            except ValueError:
                _log.warning("ASR worker [%s] stdout: %s", self.py, text[:300])

    def _ask(self, req: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("ASR worker is not accepting requests: %s" % exc) from exc
        return self._read(timeout)

    def transcribe(self, wav_path: str, model: str, device: str, timeout: float = 300.0,
                   opts: Optional[Dict[str, Any]] = None, load_timeout: Optional[float] = None) -> str:
        """Model loading (first use) gets ``load_timeout``; the clip itself gets ``timeout`` and
        raises AsrClipTimeout when it runs over: the worker stops itself between segments
        (soft deadline, stays alive) or, if one segment never ends, the parent kills it after
        hard_timeout()."""
        with self.lock:
            key = (model, device)
            if key not in self.loaded:
                res = self._ask({"load": True, "model": model, "device": device},
                                load_timeout if load_timeout is not None else timeout)
                if not res.get("ok"):
                    raise RuntimeError(res.get("error") or "the ASR model failed to load")
                self.loaded.add(key)
            req = {"wav": wav_path, "model": model, "device": device, "deadline_s": timeout}
            if opts:
                req["opts"] = opts
            res = self._ask(req, hard_timeout(timeout))
        if not res.get("ok"):
            if res.get("timeout"):
                raise AsrClipTimeout(timeout, killed=not res.get("soft"))
            raise RuntimeError(res.get("error") or "ASR error")
        return str(res.get("text") or "")

    def close(self) -> None:
        try:
            self.proc.kill()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        th = getattr(self, "_err_thread", None)
        if th is not None and th is not threading.current_thread():
            th.join(timeout=2)  # flush the last stderr lines to the log before returning


def _get_worker(py: str, timeout: float) -> "_ExternalASR":
    with _START_LOCK:
        with _LOCK:
            worker = _EXTERNAL.get(py)
        if worker is not None and worker.alive():
            return worker
        if worker is not None:
            _drop_worker(py, worker)
        worker = _ExternalASR(py, timeout)
        with _LOCK:
            _EXTERNAL[py] = worker
        return worker


def _drop_worker(py: str, worker: Any) -> None:
    worker.close()
    with _LOCK:
        if _EXTERNAL.get(py) is worker:
            _EXTERNAL.pop(py, None)


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _write_wav16k(samples: Sequence[float], sample_rate: int, int16: bool) -> str:
    data = _audio_16k(samples, sample_rate, int16)
    pcm = array.array("h", [max(-32768, min(32767, int(float(v) * 32767))) for v in data])
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="garble_")
    os.close(fd)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())
    return path


def _transcribe_external(py: str, model: str, device: str, samples: Sequence[float], sample_rate: int,
                         int16: bool, timeout: float = 300.0, clip_timeout_s: Optional[float] = None,
                         opts: Optional[Dict[str, Any]] = None) -> str:
    err = last_error(py)
    if err and time.time() - err["at"] < ERROR_COOLDOWN_S:
        raise RuntimeError(err["error"])
    path = _write_wav16k(samples, sample_rate, int16)
    try:
        for attempt in range(2):
            worker = None
            try:
                worker = _get_worker(py, timeout)
                return worker.transcribe(path, model, device,
                                         clip_timeout_s if clip_timeout_s is not None else timeout,
                                         opts=opts, load_timeout=timeout)
            except AsrClipTimeout as exc:
                if worker is not None and exc.killed:
                    _drop_worker(py, worker)  # already killed; never retried — it is a verdict
                raise
            except Exception:
                if worker is not None:
                    _drop_worker(py, worker)
                if attempt:
                    raise
        return ""
    finally:
        _remove(path)


def close_external_workers() -> None:
    with _LOCK:
        workers = list(_EXTERNAL.items())
        _EXTERNAL.clear()
    for _py, worker in workers:
        worker.close()


def reset_state() -> None:
    """Forget probes and errors, stop workers (tests; settings change)."""
    close_external_workers()
    with _LOCK:
        _PROBE_CACHE.clear()
        _LAST_ERROR.clear()


import atexit as _atexit  # noqa: E402

_atexit.register(close_external_workers)


def asr_check(text: str, samples: Sequence[float], sample_rate: int,
              settings: Optional[Dict[str, Any]] = None, int16: bool = True
              ) -> Tuple[Optional[Tuple[Optional[str], float]], Optional[str]]:
    """((problem or None, similarity) or None if ASR is not used/failed, asr error or None).

    pc-run-fixes-4: an ASR failure is no longer silent — it is returned (the queue writes a
    WARN to its journal), logged, and asr_status() reports mode=error until ASR works again.
    """
    path = str(_setting(settings, "tts_garble_asr_model") or "").strip()
    if not path:
        return None, None
    device = str(_setting(settings, "tts_garble_asr_device") or "cpu")
    py = str(_setting(settings, "tts_garble_asr_python") or "").strip()
    clip_s = len(samples) / float(max(1, sample_rate))
    opts = decode_options(clip_s, settings)
    if py:
        limit_s = clip_timeout(clip_s, settings)
        try:
            heard = _transcribe_external(py, path, device, samples, sample_rate, int16, _timeout(settings),
                                         clip_timeout_s=limit_s, opts=opts)
        except AsrClipTimeout as exc:
            # pc-run-fixes-5 #1: whisper loops on gibberish — that IS the verdict, not an ASR error.
            _log.warning("Garble detector: a %.1f s clip was not recognized in %d s — rejected%s",
                         clip_s, round(exc.seconds), ", the worker was restarted" if exc.killed else "")
            return (("not recognized: ASR did not finish in %d s for a %.1f s clip (this happens on garble)"
                     % (round(exc.seconds), clip_s)), 0.0), None
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)[:300] or type(exc).__name__
            if not last_error(py) or last_error(py)["error"] != msg:
                _record_error(py, msg)
            return None, msg
        _clear_error(py)
    else:
        try:
            from faster_whisper import WhisperModel  # type: ignore
        except Exception:
            return None, None  # not installed: asr_status() says so (mode unavailable)
        try:
            model = _ASR_CACHE.get(path)
            if model is None:
                model = WhisperModel(path, device=device, compute_type="float16" if device == "cuda" else "int8",
                                     local_files_only=True)
                _ASR_CACHE[path] = model
            kw = _supported_kwargs(model.transcribe, opts)
            segments, _ = model.transcribe(_audio_16k(samples, sample_rate, int16), language="ru", beam_size=1, **kw)
            heard = " ".join(s.text for s in segments)
        except Exception as exc:  # noqa: BLE001
            msg = ("%s: %s" % (type(exc).__name__, exc))[:300]
            _record_error("", msg)
            return None, msg
        _clear_error("")
    sim = similarity(text, heard)
    return (judge_similarity(text, heard, sim, settings), sim), None


def _supported_kwargs(fn: Any, opts: Dict[str, Any]) -> Dict[str, Any]:
    import inspect

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind == p.VAR_KEYWORD for p in params.values()):
        return dict(opts)
    return {k: v for k, v in opts.items() if k in params}


def asr_problem(text: str, samples: Sequence[float], sample_rate: int,
                settings: Optional[Dict[str, Any]] = None, int16: bool = True) -> Optional[Tuple[Optional[str], float]]:
    """(problem or None, similarity) via a LOCAL faster-whisper model, or None when ASR is not
    used or failed (see asr_check for the error)."""
    return asr_check(text, samples, sample_rate, settings, int16)[0]


_ASR_CACHE: Dict[str, Any] = {}


def _audio_16k(samples: Sequence[float], sample_rate: int, int16: bool) -> Any:
    """Float32 mono at 16 kHz (nearest-sample resampling is enough for a garble check)."""
    scale = 32768.0 if int16 else 1.0
    n_out = int(len(samples) * 16000 / max(1, sample_rate))
    step = len(samples) / n_out if n_out else 1.0
    data = [samples[min(len(samples) - 1, int(i * step))] / scale for i in range(n_out)]
    try:
        import numpy as np  # type: ignore

        return np.asarray(data, dtype="float32")
    except Exception:
        return data


def garble_check(text: str, samples: Sequence[float], sample_rate: int,
                 settings: Optional[Dict[str, Any]] = None, int16: bool = True) -> Tuple[Optional[str], Optional[str]]:
    """(problem or None, ASR error or None). Off unless enabled. On an ASR error the
    heuristics still run, but the error is returned so the caller can WARN about it."""
    if not bool(_setting(settings, "tts_garble_check_enabled")):
        return None, None
    asr, asr_error = asr_check(text, samples, sample_rate, settings, int16)
    if asr is not None:
        return asr[0], None
    problem, _ = heuristic_problem(samples, sample_rate, settings, int16)
    return problem, asr_error


def garble_problem(text: str, samples: Sequence[float], sample_rate: int,
                   settings: Optional[Dict[str, Any]] = None, int16: bool = True) -> Optional[str]:
    """Readable problem text if the take sounds garbled, else None. Off unless enabled."""
    return garble_check(text, samples, sample_rate, settings, int16)[0]
