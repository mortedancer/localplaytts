"""pc-run-fixes-7 (maintainer): import an SFX cue sheet («SFX-разметка») onto the timeline.

A cue sheet (see tests/fixtures/sfx/do_utra_sfx_cues_scene1.json) lists ambience beds and point
cues, each anchored to a play line (``scene_start`` / ``after_line`` / ``before_line`` /
``during_line``) plus an offset in seconds.  Import creates «Атмосфера» / «SFX» tracks with one
clip per cue.  The anchor (resolved to our ``line_id``) lives in ``track_clips.meta`` so the clip
follows its line whenever line clips are re-packed or moved (:func:`reanchor`) and through the
export tempo warp (render.apply_tempo).  Cues without a file are labelled empty placeholder
blocks that can get a file later; beds loop and duck under the listed lines; licence /
attribution are kept on the clip and listed by :func:`credits`.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TRACK_BED = "atmosphere"
TRACK_SPOT = "sfx"
MAX_EXTRACT_S = 900.0
_TAG = re.compile(r"\[[^\]]*\]|<[^>]+>")


def norm(text: Optional[str]) -> str:
    s = unicodedata.normalize("NFD", _TAG.sub(" ", text or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")  # stress marks, й→и is fine both sides
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[^\w\s]", " ", s)
    return " ".join(s.split())


# ----------------------------------------------------------------- anchors

def _char_names(store: Any, project_id: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ch in store.list_characters(project_id):
        out[ch["id"]] = norm(ch.get("name"))
    return out


def find_line(anchor: Dict[str, Any], lines: List[Dict[str, Any]], names: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """Our line for a cue-sheet anchor: exact quote/text first, then substring; speaker must
    match when given; ties go to the line whose order is closest to the sheet's line_index."""
    quote = norm(anchor.get("quote") or anchor.get("line_text"))
    full = norm(anchor.get("line_text"))
    if not quote:
        return None
    spk = norm(anchor.get("speaker"))
    idx = anchor.get("line_index")

    def ok_speaker(line: Dict[str, Any]) -> bool:
        if not spk:
            return True
        return names.get(line.get("character_id") or "", "") == spk

    pool = [l for l in lines if ok_speaker(l)]
    for test in (
        lambda t: bool(full) and t == full,
        lambda t: t == quote,
        lambda t: quote in t,
        lambda t: bool(full) and full in t,
    ):
        hits = [l for l in pool if test(norm(l.get("original_text")))]
        if hits:
            if idx is None:
                return hits[0]
            return min(hits, key=lambda l: abs(int(l.get("order") or 0) - int(idx)))
    return None


def _edge_for(anchor_type: str) -> str:
    return {"after_line": "end", "before_line": "start", "during_line": "start"}.get(anchor_type, "scene")


def _anchor_meta(anchor: Dict[str, Any], offset: float, line: Optional[Dict[str, Any]], scene_id: str) -> Dict[str, Any]:
    t = anchor.get("type") or "scene_start"
    return {
        "type": t,
        "edge": _edge_for(t),
        "line_id": line["id"] if line else None,
        "scene_id": scene_id,
        "line_index": anchor.get("line_index"),
        "character": anchor.get("speaker"),
        "text": anchor.get("quote") or anchor.get("line_text"),
        "offset_s": float(offset or 0.0),
        "unresolved": bool(t != "scene_start" and line is None),
    }


def line_spans(store: Any, project_id: str) -> Dict[str, Tuple[float, float]]:
    out: Dict[str, Tuple[float, float]] = {}
    for c in store.list_clips(project_id):
        lid = c.get("line_id")
        if lid:
            s = float(c.get("start_time") or 0)
            out[lid] = (s, s + float(c.get("duration") or 0))
    return out


def scene_start(store: Any, project_id: str, scene_id: Optional[str], spans: Dict[str, Tuple[float, float]]) -> float:
    if not scene_id:
        return 0.0
    starts = [spans[l["id"]][0] for l in store.list_lines(project_id, scene_id=scene_id) if l["id"] in spans]
    return min(starts) if starts else 0.0


def anchor_time(a: Dict[str, Any], spans: Dict[str, Tuple[float, float]], scene_t0: float) -> Optional[float]:
    """Absolute time of an anchor (without its offset), or None if the line has no clip yet."""
    if (a.get("edge") or "scene") == "scene":
        return scene_t0
    sp = spans.get(a.get("line_id") or "")
    if sp is None:
        return None
    return sp[1] if a.get("edge") == "end" else sp[0]


def placement(meta: Dict[str, Any], spans: Dict[str, Tuple[float, float]], scene_t0: float,
              duration: Optional[float]) -> Optional[Tuple[float, float]]:
    """(start, duration) of a cue clip from its anchors; None if the anchor line has no clip."""
    a = meta.get("anchor") or {}
    t = anchor_time(a, spans, scene_t0)
    if t is None:
        return None
    start = max(0.0, t + float(a.get("offset_s") or 0))
    until = meta.get("until")
    if until:
        te = anchor_time(until, spans, scene_t0)
        if te is not None:
            end = te + float(until.get("offset_s") or 0)
            return start, max(0.1, end - start)
    return start, float(duration or 0.1)


def reanchor(store: Any, project_id: str) -> int:
    """Move every anchored cue clip to its line again (after re-pack, a moved line, re-import)."""
    clips = [c for c in store.list_clips(project_id) if (c.get("meta") or {}).get("anchor")]
    if not clips:
        return 0
    spans = line_spans(store, project_id)
    t0_cache: Dict[str, float] = {}
    moved = 0
    for c in clips:
        meta = c["meta"]
        sid = (meta.get("anchor") or {}).get("scene_id") or ""
        if sid not in t0_cache:
            t0_cache[sid] = scene_start(store, project_id, sid or None, spans)
        p = placement(meta, spans, t0_cache[sid], c.get("duration"))
        if p is None:
            continue
        s, d = p
        if abs(s - float(c.get("start_time") or 0)) > 1e-6 or abs(d - float(c.get("duration") or 0)) > 1e-6:
            store.update_clip(project_id, c["id"], {"start_time": s, "duration": d})
            moved += 1
    return moved


def offset_after_move(store: Any, project_id: str, clip: Dict[str, Any], new_start: float) -> Optional[Dict[str, Any]]:
    """A cue clip dragged by hand keeps its anchor with a new offset; returns the new meta."""
    meta = dict(clip.get("meta") or {})
    a = dict(meta.get("anchor") or {})
    if not a:
        return None
    spans = line_spans(store, project_id)
    t = anchor_time(a, spans, scene_start(store, project_id, a.get("scene_id"), spans))
    if t is None:
        return None
    a["offset_s"] = round(float(new_start) - t, 4)
    meta["anchor"] = a
    return meta


# ----------------------------------------------------------------- audio

def _ffmpeg() -> Optional[str]:
    return shutil.which("ffmpeg")


def extract_audio(src: Path, dest: Path, start_s: float, length_s: Optional[float],
                  lowpass_hz: Optional[float] = None) -> float:
    """Cut [start, start+length] of ``src`` to 24 kHz mono s16 WAV (lowpass baked in); seconds."""
    exe = _ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg не установлен")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-y", "-v", "error"]
    if start_s and start_s > 0:
        cmd += ["-ss", "%.3f" % start_s]
    cmd += ["-i", str(src)]
    if length_s:
        cmd += ["-t", "%.3f" % min(MAX_EXTRACT_S, max(0.05, length_s))]
    if lowpass_hz:
        cmd += ["-af", "lowpass=f=%d" % int(lowpass_hz)]
    cmd += ["-ac", "1", "-ar", "24000", "-sample_fmt", "s16", str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.exists():
        raise RuntimeError("ffmpeg: %s" % (proc.stderr or "")[-300:])
    from localplaytts.audio.wavutil import duration_ms
    return duration_ms(dest) / 1000.0


def locate_file(path: Optional[str], files_dir: Optional[Path]) -> Optional[Path]:
    if not path:
        return None
    p = Path(path)
    if files_dir is not None:  # the chosen folder wins over the path written in the sheet
        q = files_dir / p.name
        if q.is_file():
            return q
    return p if p.is_file() else None


# ----------------------------------------------------------------- import

def _cue_meta(cue: Dict[str, Any], sheet: Dict[str, Any], anchor: Dict[str, Any],
              until: Optional[Dict[str, Any]], duck: List[Dict[str, Any]],
              automation: List[Dict[str, Any]], placeholder: bool, missing_file: bool) -> Dict[str, Any]:
    kind = "bed" if cue.get("kind") == "bed" else "sfx"
    return {
        "kind": kind,
        "cue_id": cue.get("id"),
        "sheet": sheet.get("scene") or "",
        "label": cue.get("sound") or cue.get("id"),
        "placeholder": placeholder,
        "missing_file": missing_file,
        "anchor": anchor,
        "until": until,
        "loop": bool(cue.get("loop")),
        "duck_db": float(cue.get("duck_db") or 0.0),
        "duck_under": duck,
        "automation": automation,
        "gain_db": float(cue.get("gain_db") or 0.0),
        "target_rms_dbfs": cue.get("target_rms_dbfs"),
        "credits": cue.get("attribution"),
        "attribution_required": bool(cue.get("attribution_required")),
        "author": cue.get("author"),
        "license": cue.get("license"),
        "source_url": cue.get("source_url"),
        "file": cue.get("file"),
        "source_in_s": cue.get("source_in_s"),
        "source_out_s": cue.get("source_out_s"),
        "processing": cue.get("processing") or {},
        "stage_direction": (cue.get("stage_direction") or {}).get("text"),
        "record_note": cue.get("record_note"),
        "notes": cue.get("notes"),
        "min_gap_before_next_line_s": cue.get("min_gap_before_next_line_s"),
        "alternative": cue.get("alternative"),
    }


def _pick_scene(store: Any, project_id: str, cues: List[Dict[str, Any]], names: Dict[str, str]) -> Optional[str]:
    best, best_n = None, -1
    for sc in store.list_scenes(project_id):
        lines = store.list_lines(project_id, scene_id=sc["id"])
        n = sum(1 for c in cues if c.get("anchor", {}).get("type") != "scene_start" and find_line(c["anchor"], lines, names))
        if n > best_n:
            best, best_n = sc["id"], n
    return best


def _lane(lanes: List[List[Tuple[float, float]]], s: float, e: float) -> int:
    for i, spans in enumerate(lanes):
        if all(e <= a + 1e-6 or s >= b - 1e-6 for a, b in spans):
            spans.append((s, e))
            return i
    lanes.append([(s, e)])
    return len(lanes) - 1


def import_sheet(store: Any, project_id: str, sheet: Dict[str, Any], *, scene_id: Optional[str] = None,
                 files_dir: Optional[Path] = None) -> Dict[str, Any]:
    cues = [c for c in (sheet.get("cues") or []) if isinstance(c, dict) and c.get("id")]
    if not cues:
        raise ValueError("В разметке нет меток (cues)")
    names = _char_names(store, project_id)
    if not scene_id:
        scene_id = _pick_scene(store, project_id, cues, names)
    if not scene_id:
        raise ValueError("В проекте нет сцен")
    scene = store.get_scene(project_id, scene_id) if hasattr(store, "get_scene") else {"id": scene_id, "title": ""}
    lines = store.list_lines(project_id, scene_id=scene_id)
    spans = line_spans(store, project_id)
    t0 = scene_start(store, project_id, scene_id, spans)
    pdir = store.layout.project_dir(project_id)

    sheet_ducks = {}
    for d in sheet.get("ducking") or []:
        u = d.get("under") or {}
        sheet_ducks[(u.get("line_index"), norm(u.get("quote")))] = d

    # existing cue clips of this sheet → replaced (a file put on a placeholder is kept)
    existing: Dict[str, Dict[str, Any]] = {}
    sheet_key = sheet.get("scene") or ""
    for c in store.list_clips(project_id):
        m = c.get("meta") or {}
        if m.get("cue_id") and m.get("sheet") == sheet_key and (m.get("anchor") or {}).get("scene_id") == scene_id:
            existing[m["cue_id"]] = c

    report: Dict[str, Any] = {"scene_id": scene_id, "scene_title": scene.get("title"), "cues": len(cues),
                              "files": 0, "placeholders": 0, "missing_files": [], "unresolved": [],
                              "replaced": 0, "tracks": [], "clips": []}
    planned: List[Dict[str, Any]] = []
    for cue in cues:
        a_raw = cue.get("anchor") or {"type": "scene_start"}
        line = find_line(a_raw, lines, names) if a_raw.get("type") != "scene_start" else None
        anchor = _anchor_meta(a_raw, cue.get("offset_s") or 0.0, line, scene_id)
        until = None
        if cue.get("end_anchor"):
            e_raw = cue["end_anchor"]
            eline = find_line(e_raw, lines, names) if e_raw.get("type") != "scene_start" else None
            until = _anchor_meta(e_raw, cue.get("end_offset_s") or 0.0, eline, scene_id)
            if until["unresolved"]:
                report["unresolved"].append({"cue_id": cue["id"], "which": "end_anchor", "text": until["text"]})
        if anchor["unresolved"]:
            report["unresolved"].append({"cue_id": cue["id"], "which": "anchor", "text": anchor["text"]})
        duck: List[Dict[str, Any]] = []
        for u in cue.get("duck_under") or []:
            ul = find_line({"type": "after_line", **u}, lines, names)
            cfg = sheet_ducks.get((u.get("line_index"), norm(u.get("quote")))) or {}
            duck.append({"line_id": ul["id"] if ul else None, "text": u.get("quote"), "character": u.get("speaker"),
                         "db": float(cfg.get("duck_db") or cue.get("duck_db") or -9.0),
                         "pre_s": float(cfg.get("pre_s") or 0.3), "post_s": float(cfg.get("post_s") or 0.3),
                         "smooth_s": float(cfg.get("smooth_s") or 0.25)})
        automation: List[Dict[str, Any]] = []
        for au in cue.get("automation") or []:
            al = find_line(au.get("anchor") or {}, lines, names)
            automation.append({"anchor": _anchor_meta(au.get("anchor") or {}, au.get("offset_s") or 0.0, al, scene_id),
                               "gain_change_db": float(au.get("gain_change_db") or 0.0),
                               "ramp_s": float(au.get("ramp_s") or 0.0), "why": au.get("why")})
        src = locate_file(cue.get("file"), files_dir)
        placeholder = bool(cue.get("placeholder")) or src is None
        missing = bool(cue.get("file")) and src is None
        if missing:
            report["missing_files"].append({"cue_id": cue["id"], "file": cue.get("file")})
        meta = _cue_meta(cue, sheet, anchor, until, duck, automation, placeholder, missing)
        dur = cue.get("duration_s")
        if dur is None and cue.get("source_out_s") is not None and cue.get("source_in_s") is not None:
            dur = float(cue["source_out_s"]) - float(cue["source_in_s"])
        p = placement(meta, spans, t0, float(dur or 1.0)) or (t0 + float(anchor["offset_s"]), float(dur or 1.0))
        planned.append({"cue": cue, "meta": meta, "src": src, "start": p[0], "dur": p[1]})

    # tracks: one per bed, spot cues packed into non-overlapping «SFX n» lanes
    title = scene.get("title") or ""
    tracks = store.list_tracks(project_id)
    by_name = {(t.get("type"), t.get("name")): t for t in tracks}

    def track(kind: str, name: str) -> Dict[str, Any]:
        t = by_name.get((kind, name))
        if t is None:
            t = store.add_track(project_id, type=kind, name=name, color="#4aa3a2" if kind == TRACK_BED else "#d08a3c")
            by_name[(kind, name)] = t
            report["tracks"].append(t["id"])
        return t

    bed_n = 0
    lanes: List[List[Tuple[float, float]]] = []
    for item in planned:
        cue, meta = item["cue"], item["meta"]
        if meta["kind"] == "bed":
            bed_n += 1
            tr = track(TRACK_BED, "Атмосфера %d · %s" % (bed_n, title) if title else "Атмосфера %d" % bed_n)
        else:
            lane = _lane(lanes, item["start"], item["start"] + item["dur"])
            tr = track(TRACK_SPOT, "SFX %d · %s" % (lane + 1, title) if title else "SFX %d" % (lane + 1))
        old = existing.pop(cue["id"], None)
        audio_rel: Optional[str] = None
        if old and old.get("audio_path") and (old.get("meta") or {}).get("replaced_file"):
            audio_rel = old["audio_path"]
            meta.update({k: old["meta"][k] for k in ("placeholder", "replaced_file", "file") if k in old["meta"]})
        elif item["src"] is not None and not meta["placeholder"]:
            cid_file = "%s_%s" % (re.sub(r"\W+", "_", str(cue["id"])), hashlib.md5(("%s|%s" % (sheet_key, scene_id)).encode()).hexdigest()[:8])
            rel = "audio/sfx/%s.wav" % cid_file
            src_in = float(cue.get("source_in_s") or 0.0)
            length = item["dur"] + 2.0 if meta["kind"] == "bed" else item["dur"]
            if cue.get("source_out_s") is not None:
                length = min(length, float(cue["source_out_s"]) - src_in) if meta["kind"] != "bed" else length
            got = extract_audio(item["src"], pdir / rel, src_in, length, (meta["processing"] or {}).get("lowpass_hz"))
            meta["processing"] = {**(meta["processing"] or {}), "baked": ["lowpass"] if (meta["processing"] or {}).get("lowpass_hz") else []}
            meta["audio_s"] = round(got, 3)
            audio_rel = rel
            if meta["kind"] != "bed":
                item["dur"] = min(item["dur"], got) if got > 0 else item["dur"]
        if audio_rel:
            report["files"] += 1
        else:
            report["placeholders"] += 1
        fields = dict(
            name="%s · %s" % (cue["id"], meta["label"]),
            start_time=item["start"], duration=item["dur"],
            volume=10 ** (meta["gain_db"] / 20.0),
            fade_in_ms=int(round(float(cue.get("fade_in_s") or 0) * 1000)),
            fade_out_ms=int(round(float(cue.get("fade_out_s") or 0) * 1000)),
            audio_path=audio_rel, color=tr.get("color"), meta=meta,
        )
        if old:
            store.update_clip(project_id, old["id"], {**fields, "track_id": tr["id"]})
            report["replaced"] += 1
            report["clips"].append(old["id"])
        else:
            report["clips"].append(store.add_clip(project_id, tr["id"], **fields)["id"])
    for stale in existing.values():  # cues dropped from the sheet
        store.delete_clip(project_id, stale["id"])
    reanchor(store, project_id)
    return report


def replace_cue_file(store: Any, project_id: str, clip_id: str, source: Path, original_name: str) -> Dict[str, Any]:
    """Put a real file on a placeholder (or swap a cue's file); the anchor/meta stay."""
    clip = store.get_clip(project_id, clip_id)
    meta = dict(clip.get("meta") or {})
    rel = "audio/sfx/%s_%s.wav" % (clip_id, re.sub(r"\W+", "_", Path(original_name).stem)[:40])
    lp = (meta.get("processing") or {}).get("lowpass_hz")
    got = extract_audio(source, store.layout.project_dir(project_id) / rel, 0.0, None, lp)
    meta.update({"placeholder": False, "missing_file": False, "replaced_file": original_name, "audio_s": round(got, 3)})
    patch: Dict[str, Any] = {"audio_path": rel, "meta": meta}
    if meta.get("kind") != "bed" and not meta.get("loop"):
        patch["duration"] = got
    return store.update_clip(project_id, clip_id, patch)


def credits(store: Any, project_id: str) -> List[Dict[str, Any]]:
    """Licence / attribution of every cue clip that has a real file (CC BY needs the credit line)."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for c in store.list_clips(project_id):
        m = c.get("meta") or {}
        if not m.get("cue_id") or not c.get("audio_path") or m.get("placeholder"):
            continue
        key = m.get("source_url") or m.get("credits") or m.get("file") or c["id"]
        if key in seen:
            continue
        seen.add(key)
        out.append({"cue_id": m.get("cue_id"), "label": m.get("label"), "license": m.get("license"),
                    "author": m.get("author"), "source_url": m.get("source_url"), "credits": m.get("credits"),
                    "attribution_required": bool(m.get("attribution_required"))})
    return out


# ----------------------------------------------------------------- render helpers

def _piecewise(points: List[Tuple[float, float]], n: int, rate: int, t0: float) -> List[float]:
    """Sample a piecewise-linear gain (absolute time, gain) for n samples starting at t0."""
    pts = sorted(points)
    out = [pts[0][1]] * n if pts else [1.0] * n
    if not pts:
        return out
    for (ta, ga), (tb, gb) in zip(pts, pts[1:]):
        i0 = max(0, int(round((ta - t0) * rate)))
        i1 = min(n, int(round((tb - t0) * rate)))
        if i1 <= i0:
            continue
        span = max(1e-9, tb - ta)
        for i in range(i0, i1):
            out[i] = ga + (gb - ga) * (((t0 + i / rate) - ta) / span)
    last_i = max(0, int(round((pts[-1][0] - t0) * rate)))
    for i in range(min(n, last_i), n):
        out[i] = pts[-1][1]
    return out


def duck_points(duck: List[Dict[str, Any]], spans: Dict[str, Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Gain breakpoints for «duck under these lines»: ramp down pre_s before the line, back post_s after."""
    pts: List[Tuple[float, float]] = []
    for d in duck or []:
        sp = spans.get(d.get("line_id") or "")
        if not sp:
            continue
        g = 10 ** (float(d.get("db") or -9.0) / 20.0)
        pre, post = float(d.get("pre_s") or 0.3), float(d.get("post_s") or 0.3)
        pts += [(sp[0] - pre, 1.0), (sp[0], g), (sp[1], g), (sp[1] + post, 1.0)]
    if pts:
        pts = [(-1e9, 1.0)] + pts + [(1e9, 1.0)]
    return pts


def automation_points(auto: List[Dict[str, Any]], spans: Dict[str, Tuple[float, float]], scene_t0: float) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    level = 1.0
    for au in sorted(auto or [], key=lambda a: float((a.get("anchor") or {}).get("offset_s") or 0)):
        t = anchor_time(au.get("anchor") or {}, spans, scene_t0)
        if t is None:
            continue
        t += float((au.get("anchor") or {}).get("offset_s") or 0)
        nxt = level * 10 ** (float(au.get("gain_change_db") or 0) / 20.0)
        pts += [(t, level), (t + max(0.0, float(au.get("ramp_s") or 0)), nxt)]
        level = nxt
    if pts:
        pts = [(-1e9, 1.0)] + pts + [(1e9, level)]
    return pts


def cue_envelope(meta: Dict[str, Any], clip_start: float, n: int, rate: int,
                 spans: Dict[str, Tuple[float, float]], scene_t0: float) -> Optional[List[float]]:
    """Per-sample gain of a cue clip (ducking under lines × gain automation) or None."""
    if not meta:
        return None
    env: Optional[List[float]] = None
    for pts in (duck_points(meta.get("duck_under") or [], spans),
                automation_points(meta.get("automation") or [], spans, scene_t0)):
        if not pts:
            continue
        g = _piecewise(pts, n, rate, clip_start)
        env = g if env is None else [a * b for a, b in zip(env, g)]
    return env


def tempo_place(c: Dict[str, Any], warp: Any) -> Optional[Tuple[float, float]]:
    """Export tempo: keep a cue's offset in real seconds from its (warped) anchor; beds stretch
    to their warped end anchor.  Returns (start, duration) or None for a non-cue clip."""
    meta = c.get("meta") or {}
    a = meta.get("anchor")
    if not a:
        return None
    s, d = float(c["start_time"]), float(c["duration"])
    off = float(a.get("offset_s") or 0)
    ns = max(0.0, warp(s - off) + off)
    until = meta.get("until")
    if until:
        uoff = float(until.get("offset_s") or 0)
        ne = warp(s + d - uoff) + uoff
        return ns, max(0.1, ne - ns)
    return ns, d
