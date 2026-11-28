"""Render a project mix: stereo, fades, pan (clip×track), EQ, crossfade, ducking, LUFS."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from localplaytts.audio.wavutil import (
    duration_ms,
    read_pcm16_mono,
    samples_to_float,
    write_pcm16_stereo,
)
from localplaytts.paths import safe_relpath
from localplaytts.audio import tempo as tempo_mod
from localplaytts.sfx import cues as sfx_cues

FORMATS = ("wav", "flac", "mp3")

# EQ: lowshelf 200 Hz / peaking 1 kHz / highshelf 5 kHz, Q = 1/sqrt(2)
EQ_LOW_HZ = 200.0
EQ_MID_HZ = 1000.0
EQ_HIGH_HZ = 5000.0
EQ_Q = 1.0 / math.sqrt(2.0)
DUCK_ATTACK_S = 0.020
DUCK_RELEASE_S = 0.250


class RenderError(RuntimeError):
    pass


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RenderError("ffmpeg is not installed")
    return exe


def _mix_row(store: Any, project_id: str) -> Dict[str, Any]:
    mixes = store.list_mixes(project_id)
    if mixes:
        return mixes[0]
    return store.upsert_mix(project_id, {})


def _mixer_settings(mix: Dict[str, Any]) -> Dict[str, Any]:
    settings = mix.get("settings") or {}
    if isinstance(settings, str):
        try:
            settings = json.loads(settings) if settings else {}
        except json.JSONDecodeError:
            settings = {}
    mixer = settings.get("mixer") if isinstance(settings, dict) else None
    return mixer if isinstance(mixer, dict) else {}


def project_audio_file(store: Any, project_id: str, rel: Optional[str]) -> Optional[Path]:
    """Resolve an audio path that must stay inside the project folder. Outside / missing → None."""
    if not rel:
        return None
    root = store.layout.project_dir(project_id)
    raw = Path(str(rel))
    candidate = raw if raw.is_absolute() else (root / raw)
    try:
        if safe_relpath(root, candidate) is None:
            return None
        resolved = candidate.resolve()
    except (OSError, ValueError):
        return None
    if not resolved.is_file():
        return None
    return resolved


def resolve_clip_audio_path(store: Any, project_id: str, clip: Dict[str, Any], track: Optional[Dict[str, Any]] = None) -> Optional[Path]:
    """Source order: clip.audio_path, then line.audio_path, then track.audio_path."""
    path = project_audio_file(store, project_id, clip.get("audio_path"))
    if path is not None:
        return path
    line_id = clip.get("line_id")
    if line_id:
        try:
            line = store.get_line(project_id, line_id)
        except KeyError:
            line = None
        if line:
            path = project_audio_file(store, project_id, line.get("audio_path"))
            if path is not None:
                return path
    if track is None:
        track_id = clip.get("track_id")
        if track_id:
            for tr in store.list_tracks(project_id):
                if tr["id"] == track_id:
                    track = tr
                    break
    if track:
        return project_audio_file(store, project_id, track.get("audio_path"))
    return None


def pan_gains(pan: float) -> Tuple[float, float]:
    """Equal-power pan: -1 = left, +1 = right."""
    pan = max(-1.0, min(1.0, float(pan)))
    angle = (pan + 1.0) * (math.pi / 4.0)
    return math.cos(angle), math.sin(angle)


def combined_pan_gains(clip_pan: float, track_pan: float) -> Tuple[float, float]:
    """Mirror the Web Audio chain exactly (ui-integration, measured ±1 dB in e2e).

    Clip: StereoPannerNode on a *mono* source = equal-power law (−3 dB per side at centre).
    Track: StereoPannerNode on the now *stereo* signal = the Web Audio stereo law, which is unity
    at centre and moves energy between channels (it is not a second equal-power attenuation;
    multiplying two equal-power laws made the export ~3 dB quieter than playback).
    """
    cl, cr = pan_gains(clip_pan)
    p = max(-1.0, min(1.0, float(track_pan)))
    if p <= 0:
        x = (p + 1.0) * (math.pi / 2.0)
        return cl + cr * math.cos(x), cr * math.sin(x)
    x = p * (math.pi / 2.0)
    return cl * math.cos(x), cr + cl * math.sin(x)


def fade_gain(t: float, duration: float, fade_in: float, fade_out: float, curve: str = "linear") -> float:
    """Gain at clip-local time t (seconds). curve is 'linear' or 'equal-power'."""
    if duration <= 0:
        return 0.0
    g = 1.0
    if fade_in > 0 and t < fade_in:
        x = max(0.0, min(1.0, t / fade_in))
        g *= math.sin(x * math.pi / 2.0) if curve == "equal-power" else x
    if fade_out > 0 and t > duration - fade_out:
        x = max(0.0, min(1.0, (duration - t) / fade_out))
        g *= math.sin(x * math.pi / 2.0) if curve == "equal-power" else x
    return g


def _rbj_biquad(kind: str, freq: float, gain_db: float, q: float, sr: float) -> Tuple[float, float, float, float, float]:
    """RBJ cookbook coefficients, a0-normalized as (b0, b1, b2, a1, a2)."""
    if abs(gain_db) < 1e-9 or freq <= 0 or sr <= 0:
        return (1.0, 0.0, 0.0, 0.0, 0.0)
    a = 10 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * (freq / sr)
    cosw = math.cos(w0)
    sinw = math.sin(w0)
    alpha = sinw / (2.0 * max(1e-6, q))
    if kind == "lowshelf":
        two_sqrt_a_alpha = 2.0 * math.sqrt(a) * alpha
        b0 = a * ((a + 1) - (a - 1) * cosw + two_sqrt_a_alpha)
        b1 = 2.0 * a * ((a - 1) - (a + 1) * cosw)
        b2 = a * ((a + 1) - (a - 1) * cosw - two_sqrt_a_alpha)
        a0 = (a + 1) + (a - 1) * cosw + two_sqrt_a_alpha
        a1 = -2.0 * ((a - 1) + (a + 1) * cosw)
        a2 = (a + 1) + (a - 1) * cosw - two_sqrt_a_alpha
    elif kind == "highshelf":
        two_sqrt_a_alpha = 2.0 * math.sqrt(a) * alpha
        b0 = a * ((a + 1) + (a - 1) * cosw + two_sqrt_a_alpha)
        b1 = -2.0 * a * ((a - 1) + (a + 1) * cosw)
        b2 = a * ((a + 1) + (a - 1) * cosw - two_sqrt_a_alpha)
        a0 = (a + 1) - (a - 1) * cosw + two_sqrt_a_alpha
        a1 = 2.0 * ((a - 1) - (a + 1) * cosw)
        a2 = (a + 1) - (a - 1) * cosw - two_sqrt_a_alpha
    else:  # peaking
        b0 = 1.0 + alpha * a
        b1 = -2.0 * cosw
        b2 = 1.0 - alpha * a
        a0 = 1.0 + alpha / a
        a1 = -2.0 * cosw
        a2 = 1.0 - alpha / a
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def apply_biquad(samples: Sequence[float], coeffs: Tuple[float, float, float, float, float]) -> List[float]:
    b0, b1, b2, a1, a2 = coeffs
    if b0 == 1.0 and b1 == 0.0 and b2 == 0.0 and a1 == 0.0 and a2 == 0.0:
        return list(samples)
    x1 = x2 = y1 = y2 = 0.0
    out: List[float] = []
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        out.append(y)
        x2, x1 = x1, x
        y2, y1 = y1, y
    return out


def apply_clip_eq(samples: Sequence[float], sr: int, eq_low: float, eq_mid: float, eq_high: float) -> List[float]:
    """Three-band EQ matching the Web Audio chain: lowshelf 200 / peaking 1k / highshelf 5k."""
    y = list(samples)
    y = apply_biquad(y, _rbj_biquad("lowshelf", EQ_LOW_HZ, eq_low, EQ_Q, sr))
    y = apply_biquad(y, _rbj_biquad("peaking", EQ_MID_HZ, eq_mid, EQ_Q, sr))
    y = apply_biquad(y, _rbj_biquad("highshelf", EQ_HIGH_HZ, eq_high, EQ_Q, sr))
    return y


def band_energy(samples: Sequence[float], sr: int, f_lo: float, f_hi: float) -> float:
    """Goertzel-ish average power in [f_lo, f_hi] via a simple DFT over log-spaced bins."""
    n = len(samples)
    if n == 0:
        return 0.0
    # Use a modest set of frequency bins; enough for tests, no numpy.
    freqs = []
    f = max(1.0, f_lo)
    while f <= f_hi and f < sr / 2:
        freqs.append(f)
        f *= 1.15
    if not freqs:
        freqs = [max(1.0, (f_lo + f_hi) / 2.0)]
    total = 0.0
    for freq in freqs:
        w = 2.0 * math.pi * freq / sr
        cosw = math.cos(w)
        coeff = 2.0 * cosw
        s0 = s1 = s2 = 0.0
        for x in samples:
            s0 = x + coeff * s1 - s2
            s2 = s1
            s1 = s0
        power = s1 * s1 + s2 * s2 - coeff * s1 * s2
        total += power / n
    return total / len(freqs)


def rms(samples: Sequence[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def duck_envelope(
    n: int,
    sr: int,
    voice_spans: Sequence[Tuple[float, float]],
    duck_lin: float,
    attack: float = DUCK_ATTACK_S,
    release: float = DUCK_RELEASE_S,
) -> List[float]:
    """Gain 1 outside voice, duck_lin during voice; 20 ms attack, 250 ms release."""
    if n <= 0:
        return []
    target = [1.0] * n
    for start, end in voice_spans:
        i0 = max(0, int(round(start * sr)))
        i1 = min(n, int(round(end * sr)))
        for i in range(i0, i1):
            target[i] = min(target[i], duck_lin)
    att_n = max(1, int(round(attack * sr)))
    rel_n = max(1, int(round(release * sr)))
    step_down = (1.0 - duck_lin) / att_n
    step_up = (1.0 - duck_lin) / rel_n
    out = [1.0] * n
    g = 1.0
    for i in range(n):
        tgt = target[i]
        if tgt < g - 1e-12:
            g = max(tgt, g - step_down)
        elif tgt > g + 1e-12:
            g = min(tgt, g + step_up)
        else:
            g = tgt
        out[i] = g
    return out


def effective_fades(
    clips: List[Dict[str, Any]],
    crossfade_ms: float,
) -> Dict[str, Dict[str, Any]]:
    """Per-clip fade in/out in seconds and curve, including equal-power crossfades."""
    out: Dict[str, Dict[str, Any]] = {}
    for c in clips:
        out[c["id"]] = {
            "fade_in": max(0.0, float(c.get("fade_in_ms") or 0) / 1000.0),
            "fade_out": max(0.0, float(c.get("fade_out_ms") or 0) / 1000.0),
            "fade_in_curve": "linear",
            "fade_out_curve": "linear",
        }
    by_track: Dict[str, List[Dict[str, Any]]] = {}
    for c in clips:
        by_track.setdefault(c.get("track_id") or "", []).append(c)
    xf_s = max(0.0, float(crossfade_ms or 0) / 1000.0)
    for group in by_track.values():
        group.sort(key=lambda c: (float(c.get("start_time") or 0), c["id"]))
        for a, b in zip(group, group[1:]):
            a_start = float(a.get("start_time") or 0)
            b_start = float(b.get("start_time") or 0)
            a_dur = float(a.get("duration") or 0)
            b_dur = float(b.get("duration") or 0)
            a_end = a_start + a_dur
            gap = b_start - a_end
            if xf_s <= 0 or gap >= xf_s:
                continue
            xf = xf_s
            if gap < 0:
                xf = min(xf, -gap)
            xf = min(xf, a_dur, b_dur)
            if xf <= 0:
                continue
            fa, fb = out[a["id"]], out[b["id"]]
            fa["fade_out"] = max(fa["fade_out"], xf)
            fa["fade_out_curve"] = "equal-power"
            fb["fade_in"] = max(fb["fade_in"], xf)
            fb["fade_in_curve"] = "equal-power"
    return out


def apply_tempo(playable: List[Dict[str, Any]], tempos: "tempo_mod.TempoMap",
                stretch: "tempo_mod.StretchCache") -> None:
    """D3: move every clip through the time warp and stretch its audio (pitch kept).

    Line clips are stretched by the line's effective tempo; other clips (music / fx / extra
    voice) follow the warp over their span, so they stay under the same lines.
    """
    warp = tempo_mod.build_warp(playable, tempos)
    for c in playable:
        cue = sfx_cues.tempo_place(c, warp)
        if cue is not None:  # pc7: SFX cue keeps its real-time offset from the (warped) anchor line
            c["start_time"], c["duration"] = cue
            continue
        s = float(c["start_time"])
        d = float(c["duration"])
        ns, ne = warp(s), warp(s + d)
        if c.get("line_id"):
            t = tempos.line_tempo(c["line_id"])
        else:
            t = d / (ne - ns) if ne > ns else 1.0
        c["start_time"] = ns
        if tempo_mod.is_identity(t) or not c.get("path"):
            continue
        out = stretch.get(Path(c["path"]), t, sample_rate=c["rate"])
        mono, rate = _read_mono_float(out)
        c["samples"] = mono
        c["rate"] = rate
        c["duration"] = min(d / t, len(mono) / float(rate))
        c["fade_in_ms"] = int(round(c["fade_in_ms"] / t))
        c["fade_out_ms"] = int(round(c["fade_out_ms"] / t))
        c["tempo"] = t


def tempo_timing(store: Any, project_id: str) -> Dict[str, Any]:
    """Length of the mix at ×1 and with the export tempo (no audio processing; for the UI)."""
    tempos = tempo_mod.TempoMap(store, project_id)
    items: List[Dict[str, Any]] = []
    for tr in store.list_tracks(project_id):
        if tr.get("muted"):
            continue
        for clip in tr.get("clips") or store.list_clips(project_id, track_id=tr["id"]):
            dur = clip.get("duration")
            if dur is None:
                path = resolve_clip_audio_path(store, project_id, clip, tr)
                dur = duration_ms(path) / 1000.0 if path else 0.0
            items.append({"start_time": float(clip.get("start_time") or 0), "duration": float(dur or 0),
                          "line_id": clip.get("line_id"), "kind": tr.get("type") or "voice"})
    if not items:
        cursor = 0.0
        for line in store.list_lines(project_id):
            path = project_audio_file(store, project_id, line.get("audio_path"))
            if path is None:
                continue
            d = duration_ms(path) / 1000.0
            items.append({"start_time": cursor, "duration": d, "line_id": line["id"], "kind": "voice"})
            cursor += d
    end1 = max((i["start_time"] + i["duration"] for i in items), default=0.0)
    warp = tempo_mod.build_warp(items, tempos)
    endt = 0.0
    for i in items:
        s = warp(i["start_time"])
        if i.get("line_id"):
            e = s + i["duration"] / tempos.line_tempo(i["line_id"])
        else:
            e = warp(i["start_time"] + i["duration"])
        endt = max(endt, e)
    return {"duration_1x": round(end1, 3), "duration_tempo": round(endt, 3), "identity": tempos.all_identity}


def _read_mono_float(path: Path) -> Tuple[List[float], int]:
    samples, rate = read_pcm16_mono(path)
    return samples_to_float(samples), rate


def build_stereo_mix(store: Any, project_id: str, engine: Optional[str] = "auto") -> Tuple[List[float], List[float], int]:
    """Render the mix in Python (fades, pan product, EQ, crossfade, mute/solo, ducking, master).

    LUFS / format / resample are applied later by ffmpeg in render_mix.
    EQ uses a three-band RBJ biquad (lowshelf 200 Hz, peaking 1 kHz, highshelf 5 kHz)
    so it matches the Web Audio BiquadFilter chain without depending on numpy.
    """
    store.get_project(project_id)
    mix = _mix_row(store, project_id)
    mixer = _mixer_settings(mix)
    clip_fx = mixer.get("clip_fx") if isinstance(mixer.get("clip_fx"), dict) else {}
    crossfade_ms = float(mixer.get("crossfade_ms") if mixer.get("crossfade_ms") is not None else 40)
    master = float(mix.get("master_volume") if mix.get("master_volume") is not None else 1.0)
    ducking = bool(mix.get("ducking"))
    ducking_db = float(mix.get("ducking_db") if mix.get("ducking_db") is not None else -9)
    duck_lin = 10 ** (ducking_db / 20.0) if ducking else 1.0

    tracks = store.list_tracks(project_id)
    any_solo = any(tr.get("solo") for tr in tracks)
    playable: List[Dict[str, Any]] = []
    sample_rate = int(mix.get("sample_rate") or 24000)

    for tr in tracks:
        if tr.get("muted"):
            continue
        if any_solo and not tr.get("solo"):
            continue
        kind = tr.get("type") or "voice"
        clips = tr.get("clips") or store.list_clips(project_id, track_id=tr["id"])
        items = clips or ([{
            "id": tr["id"],
            "track_id": tr["id"],
            "start_time": tr.get("start_time") or 0,
            "audio_path": tr.get("audio_path"),
            "volume": 1.0,
            "pan": 0.0,
            "fade_in_ms": 0,
            "fade_out_ms": 0,
            "duration": None,
            "line_id": None,
        }] if tr.get("audio_path") else [])
        for clip in items:
            if clip.get("muted"):
                continue  # pc-run-fixes-7: muted clip (timeline bulk action)
            path = resolve_clip_audio_path(store, project_id, clip, tr)
            if path is None:
                continue
            mono, rate = _read_mono_float(path)
            sample_rate = rate
            dur = float(clip.get("duration") if clip.get("duration") is not None else (len(mono) / float(rate)))
            playable.append({
                "id": clip.get("id") or tr["id"],
                "track_id": tr["id"],
                "kind": kind,
                "start_time": float(clip.get("start_time") if clip.get("start_time") is not None else tr.get("start_time") or 0),
                "duration": dur,
                "samples": mono,
                "rate": rate,
                "volume": float(tr.get("volume") if tr.get("volume") is not None else 1.0)
                         * float(clip.get("volume") if clip.get("volume") is not None else 1.0),
                "clip_pan": float(clip.get("pan") or 0),
                "track_pan": float(tr.get("pan") or 0),
                "fade_in_ms": int(clip.get("fade_in_ms") or 0),
                "fade_out_ms": int(clip.get("fade_out_ms") or 0),
                "eq": clip_fx.get(clip.get("id") or "", {}) or {},
                "path": path,
                "line_id": clip.get("line_id"),
                "meta": clip.get("meta") or {},
            })

    if not playable:
        # Sequential fallback from line WAVs (same as before).
        cursor = 0.0
        root = store.layout.project_dir(project_id)
        for line in store.list_lines(project_id):
            path = project_audio_file(store, project_id, line.get("audio_path"))
            if path is None:
                continue
            mono, rate = _read_mono_float(path)
            sample_rate = rate
            dur = len(mono) / float(rate)
            playable.append({
                "id": line["id"],
                "track_id": "lines",
                "kind": "voice",
                "start_time": cursor,
                "duration": dur,
                "samples": mono,
                "rate": rate,
                "volume": 1.0,
                "clip_pan": 0.0,
                "track_pan": 0.0,
                "fade_in_ms": 0,
                "fade_out_ms": 0,
                "eq": {},
                "path": path,
                "line_id": line["id"],
            })
            cursor += duration_ms(path) / 1000.0

    if not playable:
        n = max(1, int(round(sample_rate * 0.2)))
        return [0.0] * n, [0.0] * n, sample_rate

    tempos = tempo_mod.TempoMap(store, project_id)
    stretch = None
    if not tempos.all_identity:
        stretch = tempo_mod.StretchCache(engine)
        try:
            apply_tempo(playable, tempos, stretch)
        finally:
            stretch.close()

    fades = effective_fades(playable, crossfade_ms)
    total = 0
    for c in playable:
        total = max(total, int(math.ceil((c["start_time"] + c["duration"]) * c["rate"])))
        sample_rate = c["rate"]
    left = [0.0] * total
    right = [0.0] * total

    voice_spans = [
        (c["start_time"], c["start_time"] + c["duration"])
        for c in playable if (c.get("kind") or "voice") == "voice"
    ]
    duck = duck_envelope(total, sample_rate, voice_spans, duck_lin) if ducking and duck_lin < 0.999 else None
    # pc7: SFX cues — line spans after tempo, for per-cue ducking / gain automation
    scene_lines: Dict[str, List[str]] = {}
    if any((c.get("meta") or {}).get("automation") for c in playable):
        for sc in store.list_scenes(project_id):
            scene_lines[sc["id"]] = [l["id"] for l in store.list_lines(project_id, scene_id=sc["id"])]
    line_at = {c["line_id"]: (c["start_time"], c["start_time"] + c["duration"]) for c in playable if c.get("line_id")}

    for c in playable:
        fx = fades[c["id"]]
        eq = c.get("eq") or {}
        eq_low = float(eq.get("eq_low") or 0)
        eq_mid = float(eq.get("eq_mid") or 0)
        eq_high = float(eq.get("eq_high") or 0)
        processed = apply_clip_eq(c["samples"], c["rate"], eq_low, eq_mid, eq_high) if (eq_low or eq_mid or eq_high) else list(c["samples"])
        gL, gR = combined_pan_gains(c["clip_pan"], c["track_pan"])
        rate = c["rate"]
        start = c["start_time"]
        dur = c["duration"]
        vol = c["volume"]
        is_voice = (c.get("kind") or "voice") == "voice"
        want = int(math.ceil(dur * rate))
        meta = c.get("meta") or {}
        if meta.get("loop") and processed and len(processed) < want:  # bed: loop the file
            reps = want // len(processed) + 1
            processed = (processed * reps)[:want]
        nsrc = min(len(processed), want)
        i0 = int(round(start * rate))
        cue_env = None
        if meta.get("duck_under") or meta.get("automation"):
            sid = (meta.get("anchor") or {}).get("scene_id")
            t0 = min((line_at[l][0] for l in scene_lines.get(sid, ()) if l in line_at), default=0.0) if sid else 0.0
            cue_env = sfx_cues.cue_envelope(meta, start, nsrc, rate, line_at, t0)
        for i in range(nsrc):
            dst = i0 + i
            if dst < 0 or dst >= total:
                continue
            t = i / float(rate)
            env = fade_gain(t, dur, fx["fade_in"], fx["fade_out"], fx["fade_in_curve"] if t < fx["fade_in"] else fx["fade_out_curve"])
            # When both in and out overlap (very short clip) fade_gain already multiplies both;
            # pick the correct curve by evaluating with both curves if they differ.
            if fx["fade_in_curve"] != fx["fade_out_curve"]:
                env = fade_gain(t, dur, fx["fade_in"], 0, fx["fade_in_curve"]) * fade_gain(t, dur, 0, fx["fade_out"], fx["fade_out_curve"])
            s = processed[i] * vol * env
            if cue_env is not None:
                s *= cue_env[i]
            duck_g = 1.0 if (is_voice or duck is None) else duck[dst]
            left[dst] += s * gL * duck_g
            right[dst] += s * gR * duck_g

    if master != 1.0:
        left = [s * master for s in left]
        right = [s * master for s in right]
    return left, right, sample_rate


def render_mix(store: Any, project_id: str, dest: Optional[Path] = None, engine: Optional[str] = "auto") -> Path:
    """Render the current mix to a stereo file (LUFS, format, sample rate via ffmpeg)."""
    mix = _mix_row(store, project_id)
    fmt = (mix.get("format") or "wav").lower()
    if fmt not in FORMATS:
        fmt = "wav"
    target_rate = int(mix.get("sample_rate") or 24000)
    lufs = float(mix.get("normalize_lufs") if mix.get("normalize_lufs") is not None else -16)

    dest = dest or (store.layout.project_mixes(project_id) / ("mix.%s" % fmt))
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    left, right, native_rate = build_stereo_mix(store, project_id, engine)

    tmp = Path(tempfile.mkdtemp(prefix="localplaytts-mix-"))
    try:
        raw = tmp / "mix-raw.wav"
        write_pcm16_stereo(raw, left, right, native_rate)
        try:
            _transcode_stereo(raw, dest, fmt, target_rate, lufs)
        except RenderError:
            # Keep the raw stereo WAV if ffmpeg / loudnorm fails.
            if fmt == "wav":
                if dest.exists():
                    dest.unlink()
                shutil.copyfile(raw, dest)
            else:
                raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    try:
        rel = str(dest.resolve().relative_to(store.layout.project_dir(project_id).resolve())).replace("\\", "/")
    except ValueError:
        return dest  # rendered outside the project (e.g. into a ZIP export): not the project's mix
    store.upsert_mix(project_id, {"output_path": rel})
    return dest


def _transcode_stereo(src: Path, dest: Path, fmt: str, sample_rate: int, lufs: float) -> None:
    exe = _ffmpeg()
    codec = {"wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac"], "mp3": ["-c:a", "libmp3lame", "-q:a", "2"]}[fmt]
    filt = "loudnorm=I=%.2f:TP=-1.5:LRA=11,aresample=%d" % (lufs, sample_rate)
    try:
        _run([exe, "-y", "-i", str(src), "-af", filt, *codec, str(dest)])
    except RenderError:
        filt = "aresample=%d" % sample_rate
        _run([exe, "-y", "-i", str(src), "-af", filt, *codec, str(dest)])


def _run(cmd: List[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise RenderError("ffmpeg failed: %s" % tail)
