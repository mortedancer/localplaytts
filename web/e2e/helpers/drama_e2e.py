"""Python helpers for web/e2e/scenario.spec.ts (read-only on the e2e data dir).

  tts-plans <data_dir> <project_id>            -> JSON lines with the stored TTS plan text
  wav <file> [clip_start clip_dur]             -> duration, rms of the first 300 ms vs the middle of a clip
  compare <data_dir> <project_id> <env.json>   -> RMS of the browser capture vs the Python/ffmpeg render

Run with PYTHONPATH=<repo>/src and the project venv. No network, no writes to the data dir.
"""
from __future__ import annotations

import json
import math
import sys
import wave
from pathlib import Path


def _rms(xs):
    if not xs:
        return 0.0
    return math.sqrt(sum(x * x for x in xs) / len(xs))


def _db(v):
    return 20 * math.log10(v) if v > 0 else -999.0


def _store(data_dir):
    from localplaytts.paths import DataLayout
    from localplaytts.storage.repo import AppStore
    return AppStore(DataLayout(Path(data_dir)))


def tts_plans(data_dir, pid):
    store = _store(data_dir)
    chars = {c["id"]: c["name"] for c in store.list_characters(pid)}
    out = []
    for ln in store.iter_lines_in_play_order(pid):
        plan = ln.get("tts_plan")
        if isinstance(plan, str):
            try:
                plan = json.loads(plan)
            except ValueError:
                plan = None
        plan = plan or {}
        texts = [plan.get("text") or ""] + [u.get("text") or "" for u in plan.get("utterances") or []]
        out.append({
            "id": ln["id"],
            "line_type": ln.get("line_type"),
            "status": ln.get("status"),
            "character": chars.get(ln.get("character_id")),
            "original_text": ln.get("original_text"),
            "marked_text": ln.get("marked_text"),
            "audio_path": ln.get("audio_path"),
            "tts_text": " ".join(t for t in texts if t).strip(),
        })
    print(json.dumps({"lines": out, "characters": sorted(chars.values())}, ensure_ascii=False))


def _read_stereo(path):
    from localplaytts.audio.wavutil import read_pcm16_stereo
    return read_pcm16_stereo(path)


def wav_info(path, clip_start=None, clip_dur=None):
    left, right, rate = _read_stereo(path)
    mono = [(a + b) / 2 for a, b in zip(left, right)]
    res = {"duration": len(mono) / float(rate), "rate": rate, "rms_db": _db(_rms(mono))}
    if clip_start is not None:
        s = int(float(clip_start) * rate)
        d = int(float(clip_dur) * rate)
        head = mono[s:s + int(0.3 * rate)]
        mid_c = s + d // 2
        mid = mono[mid_c - int(0.15 * rate):mid_c + int(0.15 * rate)]
        res.update({"head_rms_db": _db(_rms(head)), "mid_rms_db": _db(_rms(mid))})
    print(json.dumps(res))


def _blocks(xs, rate, block_s):
    n = max(1, int(rate * block_s))
    return [sum(v * v for v in xs[i:i + n]) / max(1, len(xs[i:i + n])) for i in range(0, len(xs) - n + 1, n)]


def compare(data_dir, pid, env_json):
    """Browser capture (10 ms mean-square blocks of L/R from the page tap) vs build_stereo_mix.

    The capture is aligned by the best envelope correlation (lag search ±2 s); RMS is compared
    over the overlapping, non-silent part. The ffmpeg export adds loudnorm, so its level is
    reported separately (export_rms_db) and not used for the ±1 dB check.
    """
    from localplaytts.export.render import build_stereo_mix
    env = json.loads(Path(env_json).read_text())
    block_s = env["block_s"]
    bL, bR = env["msL"], env["msR"]
    store = _store(data_dir)
    left, right, rate = build_stereo_mix(store, pid)
    rL, rR = _blocks(left, rate, block_s), _blocks(right, rate, block_s)
    b = [(x + y) / 2 for x, y in zip(bL, bR)]
    r = [(x + y) / 2 for x, y in zip(rL, rR)]
    best = (None, -1.0)
    max_lag = int(2.0 / block_s)
    sb = [math.sqrt(v) for v in b]
    sr = [math.sqrt(v) for v in r]
    for lag in range(-max_lag, max_lag + 1):
        # browser block i corresponds to raw block i + lag
        num = da = db_ = 0.0
        for i, x in enumerate(sb):
            j = i + lag
            if 0 <= j < len(sr):
                y = sr[j]
                num += x * y
                da += x * x
                db_ += y * y
        if da > 0 and db_ > 0:
            c = num / math.sqrt(da * db_)
            if c > best[1]:
                best = (lag, c)
    lag = best[0] or 0
    pairs = [(b[i], r[i + lag]) for i in range(len(b)) if 0 <= i + lag < len(r)]
    # Skip silent blocks on both sides and the first/last 50 ms around edges of capture.
    pairs = [(x, y) for x, y in pairs if y > 1e-7]
    bm = sum(x for x, _ in pairs) / max(1, len(pairs))
    rm = sum(y for _, y in pairs) / max(1, len(pairs))
    res = {
        "blocks": len(pairs),
        "lag_s": lag * block_s,
        "corr": best[1],
        "browser_rms_db": 10 * math.log10(bm) if bm > 0 else -999.0,
        "render_rms_db": 10 * math.log10(rm) if rm > 0 else -999.0,
    }
    res["delta_db"] = res["browser_rms_db"] - res["render_rms_db"]
    exp = env.get("export_path")
    if exp and Path(exp).is_file():
        eL, eR, erate = _read_stereo(exp)
        res["export_rms_db"] = _db(_rms([(x + y) / 2 for x, y in zip(eL, eR)]))
        res["render_full_rms_db"] = _db(_rms([(x + y) / 2 for x, y in zip(left, right)]))
    print(json.dumps(res))


if __name__ == "__main__":
    cmd, *args = sys.argv[1:]
    if cmd == "tts-plans":
        tts_plans(*args)
    elif cmd == "wav":
        wav_info(*args)
    elif cmd == "compare":
        compare(*args)
    else:
        raise SystemExit("unknown command " + cmd)
