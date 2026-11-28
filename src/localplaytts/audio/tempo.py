"""D3 (pc-run-fixes-7): export tempo without a pitch change.

Three levels, the most specific wins: line (``lines.tempo``) → scene (``scenes.tempo``) →
project (``projects.settings.export_tempo``) → 1.0. ``None`` means "inherit".

Stretching is done by ffmpeg: a chain of ``atempo`` filters (default; each factor within
0.5–2.0, so ×3 = atempo=2,atempo=1.5) or ``rubberband`` (opt-in setting ``tempo_engine``, used
only when ffmpeg has it). Both keep the pitch.

The mix is rendered with a time warp: timeline time t maps to W(t) = ∫ dτ / tempo(τ). Inside a
voice clip that belongs to a line, the tempo is that line's effective tempo; between clips it is
the scene/project tempo of the preceding line (pauses shrink with the scene). Clips are placed
at W(start) and their audio is stretched by their own tempo, so start times, durations and the
total length all follow the tempo (all ×1.5 → length / 1.5).
"""

from __future__ import annotations

import functools
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from localplaytts.i18n import t as i18n_t

TEMPO_MIN = 0.5
TEMPO_MAX = 3.0
PRESETS = (1.0, 1.25, 1.5, 2.0)
ENGINES = ("auto", "atempo", "rubberband")


class TempoError(RuntimeError):
    pass


def clean_tempo(value: Any) -> Optional[float]:
    """None/''/0 → None (inherit); otherwise a float in [TEMPO_MIN, TEMPO_MAX] or ValueError."""
    if value is None or value == "":
        return None
    t = float(value)
    if t == 0:
        return None
    if not (TEMPO_MIN - 1e-9 <= t <= TEMPO_MAX + 1e-9):
        raise ValueError(i18n_t("error.tempo_range", min=TEMPO_MIN, max=TEMPO_MAX))
    return round(t, 4)


def is_identity(t: Optional[float]) -> bool:
    return t is None or abs(float(t) - 1.0) < 1e-6


def project_tempo(project: Dict[str, Any]) -> float:
    settings = project.get("settings") or {}
    try:
        t = clean_tempo(settings.get("export_tempo")) if isinstance(settings, dict) else None
    except (TypeError, ValueError):
        t = None
    return t or 1.0


def effective_tempo(project_t: Optional[float], scene_t: Optional[float], line_t: Optional[float]) -> float:
    for t in (line_t, scene_t, project_t):
        if t is not None and float(t) > 0:
            return float(t)
    return 1.0


class TempoMap:
    """Effective tempo per line / scene for one project (read once per render)."""

    def __init__(self, store: Any, project_id: str):
        project = store.get_project(project_id)
        self.project = project_tempo(project)
        self.scene: Dict[str, Optional[float]] = {}
        for s in store.list_scenes(project_id):
            self.scene[s["id"]] = _num(s.get("tempo"))
        self.line_scene: Dict[str, str] = {}
        self.line_own: Dict[str, Optional[float]] = {}
        for line in store.list_lines(project_id):
            self.line_scene[line["id"]] = line.get("scene_id")
            self.line_own[line["id"]] = _num(line.get("tempo"))

    def scene_tempo(self, scene_id: Optional[str]) -> float:
        return effective_tempo(self.project, self.scene.get(scene_id or ""), None)

    def line_tempo(self, line_id: Optional[str]) -> float:
        if not line_id or line_id not in self.line_scene:
            return self.project
        return effective_tempo(self.project, self.scene.get(self.line_scene[line_id] or ""), self.line_own.get(line_id))

    def gap_tempo(self, line_id: Optional[str]) -> float:
        """Pauses follow the scene (not a single line's override)."""
        if not line_id or line_id not in self.line_scene:
            return self.project
        return self.scene_tempo(self.line_scene[line_id])

    @property
    def all_identity(self) -> bool:
        if not is_identity(self.project):
            return False
        if any(not is_identity(t) for t in self.scene.values() if t is not None):
            return False
        return all(is_identity(t) for t in self.line_own.values() if t is not None)

    def summary(self) -> Dict[str, Any]:
        return {
            "project": self.project,
            "scenes": {k: v for k, v in self.scene.items() if v is not None},
            "lines": {k: v for k, v in self.line_own.items() if v is not None},
        }


def _num(v: Any) -> Optional[float]:
    try:
        return clean_tempo(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- time warp

class TimeWarp:
    """Piecewise-constant tempo over timeline time; W(t) = ∫ 1/tempo."""

    def __init__(self, segments: Sequence[Tuple[float, float]], default: float = 1.0):
        # segments: (start_time, tempo) breakpoints, tempo holds until the next breakpoint
        pts = sorted((max(0.0, float(s)), float(t)) for s, t in segments)
        if not pts or pts[0][0] > 0:
            pts.insert(0, (0.0, float(default)))
        merged: List[Tuple[float, float]] = []
        for s, t in pts:
            if merged and abs(merged[-1][0] - s) < 1e-9:
                merged[-1] = (s, t)
            else:
                merged.append((s, t))
        self.pts = merged
        acc = [0.0]
        for i in range(1, len(merged)):
            acc.append(acc[-1] + (merged[i][0] - merged[i - 1][0]) / merged[i - 1][1])
        self.acc = acc

    def __call__(self, t: float) -> float:
        t = max(0.0, float(t))
        lo, hi = 0, len(self.pts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.pts[mid][0] <= t:
                lo = mid
            else:
                hi = mid - 1
        s, tempo = self.pts[lo]
        return self.acc[lo] + (t - s) / tempo


def build_warp(clips: Iterable[Dict[str, Any]], tempos: TempoMap) -> TimeWarp:
    """clips: dicts with start_time, duration, line_id (voice clips of lines drive the warp)."""
    voice = sorted(
        (c for c in clips if c.get("line_id") and (c.get("kind") or "voice") == "voice"),
        key=lambda c: (float(c["start_time"]), float(c["duration"])),
    )
    first_gap = tempos.gap_tempo(voice[0].get("line_id")) if voice else tempos.project
    segs: List[Tuple[float, float]] = [(0.0, first_gap)]
    covered_until = 0.0
    for c in voice:
        s = float(c["start_time"])
        e = s + float(c["duration"])
        if e <= covered_until:
            continue
        s = max(s, covered_until)
        segs.append((s, tempos.line_tempo(c.get("line_id"))))
        segs.append((e, tempos.gap_tempo(c.get("line_id"))))
        covered_until = e
    return TimeWarp(segs, default=first_gap)


# ---------------------------------------------------------------- stretching

def atempo_chain(tempo: float) -> List[float]:
    """Factors within [0.5, 2.0] whose product is ``tempo`` (atempo's own range)."""
    t = float(tempo)
    if t <= 0:
        raise ValueError("tempo must be > 0")
    out: List[float] = []
    while t > 2.0 + 1e-9:
        out.append(2.0)
        t /= 2.0
    while t < 0.5 - 1e-9:
        out.append(0.5)
        t /= 0.5
    out.append(round(t, 6))
    return out


@functools.lru_cache(maxsize=1)
def has_rubberband() -> bool:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    try:
        proc = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return any(line.split()[1:2] == ["rubberband"] for line in proc.stdout.splitlines() if line.strip())


def pick_engine(engine: Optional[str]) -> str:
    """``auto`` → atempo. Measured on a 440 Hz sine at 24 kHz (test_pc7_tempo): atempo keeps the
    pitch exactly at every tempo; rubberband's default window drifts by up to 1.4 % (434 Hz at
    ×1.5), its short window by ≤0.4 %. So rubberband is opt-in (``tempo_engine=rubberband``)
    and only when ffmpeg has it."""
    e = (engine or "auto").lower()
    if e == "rubberband" and has_rubberband():
        return "rubberband"
    return "atempo"


def tempo_filter(tempo: float, engine: Optional[str] = "auto") -> str:
    eng = pick_engine(engine)
    if eng == "rubberband":
        # pitch=1 keeps the pitch; the short window is the accurate one for speech / tones
        return "rubberband=tempo=%.6f:pitch=1:window=short:formant=preserved" % float(tempo)
    return ",".join("atempo=%.6f" % f for f in atempo_chain(tempo))


def stretch_file(src: Path, dest: Path, tempo: float, engine: Optional[str] = "auto",
                 sample_rate: Optional[int] = None, channels: Optional[int] = 1) -> Path:
    """Time-stretch ``src`` into a PCM16 WAV ``dest`` (pitch kept)."""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise TempoError(i18n_t("error.tempo_needs_ffmpeg"))
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
           "-af", tempo_filter(tempo, engine)] + (["-ac", str(int(channels))] if channels else []) + ["-c:a", "pcm_s16le"]
    if sample_rate:
        cmd += ["-ar", str(int(sample_rate))]
    cmd.append(str(dest))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 and pick_engine(engine) == "rubberband":
        # rubberband failed (old build / odd input): fall back to atempo
        return stretch_file(src, dest, tempo, "atempo", sample_rate, channels)
    if proc.returncode != 0:
        raise TempoError(i18n_t("error.tempo_ffmpeg_failed", exc=(proc.stderr or "")[-500:]))
    return dest


PLAYBACK_MIN = 0.25
PLAYBACK_MAX = 4.0


def playback_copy(src: Path, tempo: float, cache_dir: Path, engine: Optional[str] = "auto") -> Path:
    """Pitch-preserved copy of ``src`` at ``tempo`` for in-app playback (timeline ×1.25/×1.5/×2,
    export-tempo view). Cached on disk by source path + size + mtime + tempo; channels kept."""
    import hashlib

    t = float(tempo)
    if not (PLAYBACK_MIN <= t <= PLAYBACK_MAX):
        raise TempoError(i18n_t("error.playback_speed_range", min=PLAYBACK_MIN, max=PLAYBACK_MAX))
    st = Path(src).stat()
    key = hashlib.sha1(("%s|%d|%d" % (Path(src).resolve(), st.st_size, int(st.st_mtime_ns))).encode("utf-8")).hexdigest()[:16]
    dest = Path(cache_dir) / ("%s_x%s.wav" % (key, ("%.4f" % t).rstrip("0").rstrip(".").replace(".", "_")))
    if dest.is_file() and dest.stat().st_size > 44:
        return dest
    tmp = dest.with_name(dest.stem + ".part.wav")
    stretch_file(src, tmp, t, engine, channels=None)
    tmp.replace(dest)
    return dest


class StretchCache:
    """Per-render temporary folder of stretched clip files (keyed by source + tempo)."""

    def __init__(self, engine: Optional[str] = "auto"):
        self.engine = engine
        self.dir = Path(tempfile.mkdtemp(prefix="localplaytts-tempo-"))
        self._done: Dict[Tuple[str, float], Path] = {}

    def get(self, src: Path, tempo: float, sample_rate: Optional[int] = None) -> Path:
        key = (str(src), round(float(tempo), 6))
        if key not in self._done:
            dest = self.dir / ("%d.wav" % len(self._done))
            self._done[key] = stretch_file(src, dest, tempo, self.engine, sample_rate=sample_rate)
        return self._done[key]

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def __enter__(self) -> "StretchCache":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
