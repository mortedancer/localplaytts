from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from localplaytts.audio.wavutil import (
    apply_volume_pan,
    concat,
    duration_ms,
    offset_with_start,
    read_pcm16_mono,
    silence,
    write_pcm16_mono,
)
from localplaytts.storage.repo import AppStore
from localplaytts.audio import tempo as tempo_mod


def _chars(store: AppStore, project: Dict[str, Any]) -> Dict[str, str]:
    return {c["id"]: c["name"] for c in store.list_characters(project["id"])}


def marked_text(store: AppStore, project_id: str) -> str:
    project = store.get_project(project_id)
    names = _chars(store, project)
    scenes = store.list_scenes(project_id)
    parts: List[str] = [project["name"], ""]
    for scene in scenes:
        parts.append(scene["title"])
        for line in store.list_lines(project_id, scene_id=scene["id"]):
            text = line.get("marked_text") or line.get("original_text") or ""
            if line.get("line_type") == "stage_direction":
                parts.append("(%s)" % text)
                continue
            name = names.get(line.get("character_id") or "", "")
            if name:
                parts.append("%s: %s" % (name, text))
            else:
                parts.append(text)
        parts.append("")
    return "\n".join(parts).strip() + "\n"


def _timeline(store: AppStore, project_id: str) -> List[Dict[str, Any]]:
    """Build a sequential timeline from current line audio (or a text-length estimate)."""
    names = {c["id"]: c["name"] for c in store.list_characters(project_id)}
    tempos = tempo_mod.TempoMap(store, project_id)  # D3: timings follow the export tempo
    cursor_ms = 0
    rows: List[Dict[str, Any]] = []
    root = store.layout.project_dir(project_id)
    index = 1
    for scene in store.list_scenes(project_id):
        for line in store.list_lines(project_id, scene_id=scene["id"]):
            dur = 0
            if line.get("audio_path"):
                path = root / line["audio_path"]
                if path.is_file():
                    dur = duration_ms(path)
            if dur <= 0:
                text = line.get("marked_text") or line.get("original_text") or ""
                dur = max(300, int(len(text) / 15.0 * 1000))
            tempo = tempos.line_tempo(line["id"])
            if not tempo_mod.is_identity(tempo):
                dur = int(round(dur / tempo))
            start = cursor_ms
            end = cursor_ms + dur
            rows.append({
                "index": index,
                "line_id": line["id"],
                "scene_id": scene["id"],
                "scene": scene["title"],
                "character": names.get(line.get("character_id") or "", ""),
                "character_id": line.get("character_id"),
                "text": line.get("marked_text") or line.get("original_text") or "",
                "start_ms": start,
                "end_ms": end,
                "duration_ms": dur,
                "audio_path": line.get("audio_path"),
                "status": line.get("status"),
                "tempo": tempo,
            })
            cursor_ms = end
            index += 1
    return rows


def _fmt_ts(ms: int) -> str:
    hours = ms // 3600000
    minutes = (ms % 3600000) // 60000
    seconds = (ms % 60000) // 1000
    millis = ms % 1000
    return "%02d:%02d:%02d,%03d" % (hours, minutes, seconds, millis)


def timecodes_csv(store: AppStore, project_id: str) -> str:
    rows = _timeline(store, project_id)
    buf = io.StringIO()
    fields = [
        "index", "line_id", "scene", "character", "start_ms", "end_ms",
        "duration_ms", "text", "audio_path", "status", "tempo",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k) for k in fields})
    return buf.getvalue()


def timecodes_json(store: AppStore, project_id: str) -> str:
    return json.dumps({"project_id": project_id, "cues": _timeline(store, project_id)}, ensure_ascii=False, indent=2)


def timecodes_srt(store: AppStore, project_id: str) -> str:
    rows = _timeline(store, project_id)
    blocks = []
    for row in rows:
        speaker = row["character"]
        text = row["text"]
        body = ("%s: %s" % (speaker, text)) if speaker else text
        blocks.append(
            "%s\n%s --> %s\n%s\n" % (row["index"], _fmt_ts(row["start_ms"]), _fmt_ts(row["end_ms"]), body)
        )
    return "\n".join(blocks)


def export_text_files(store: AppStore, project_id: str) -> Dict[str, Path]:
    out_dir = store.layout.project_exports(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "marked_text": out_dir / "marked_text.txt",
        "timecodes_csv": out_dir / "timecodes.csv",
        "timecodes_json": out_dir / "timecodes.json",
        "timecodes_srt": out_dir / "timecodes.srt",
    }
    paths["marked_text"].write_text(marked_text(store, project_id), encoding="utf-8")
    paths["timecodes_csv"].write_text(timecodes_csv(store, project_id), encoding="utf-8")
    paths["timecodes_json"].write_text(timecodes_json(store, project_id), encoding="utf-8")
    paths["timecodes_srt"].write_text(timecodes_srt(store, project_id), encoding="utf-8")
    # pc-run-fixes-7: SFX licences (CC BY needs the credit line next to the mix)
    from localplaytts.sfx.cues import credits
    rows = credits(store, project_id)
    if rows:
        lines = ["Sounds (SFX / atmospheres)", ""]
        for r in rows:
            text = r.get("credits") or " — ".join(x for x in (r.get("label"), r.get("author"), r.get("source_url"), r.get("license")) if x)
            lines.append("%s: %s" % (r.get("cue_id"), text))
        paths["sfx_credits"] = out_dir / "sfx_credits.txt"
        paths["sfx_credits"].write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths


def concat_mix(store: AppStore, project_id: str, dest: Optional[Path] = None) -> Path:
    """Simple sequential mix of current line WAVs plus any music/sfx tracks by start_time."""
    root = store.layout.project_dir(project_id)
    dest = dest or (store.layout.project_mixes(project_id) / "mix.wav")
    dest.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 24000
    voice_parts: List[int] = []
    cues = _timeline(store, project_id)
    for cue in cues:
        rel = cue.get("audio_path")
        path = (root / rel) if rel else None
        if path and path.is_file():
            samples, rate = read_pcm16_mono(path)
            sample_rate = rate
            voice_parts.extend(samples)
        else:
            voice_parts.extend(silence(sample_rate, int(cue["duration_ms"])))
    # Overlay tracks of type music/sfx (and extra voice tracks) using start_time (seconds).
    from localplaytts.audio.wavutil import mix_and_scale, offset_with_start

    layers = [voice_parts]
    volumes = [1.0]
    pans = [0.0]  # reserved
    for track in store.list_tracks(project_id):
        rel = track.get("audio_path")
        if not rel:
            continue
        path = root / rel
        if not path.is_file():
            continue
        samples, rate = read_pcm16_mono(path)
        sample_rate = rate
        placed = offset_with_start(samples, sample_rate, float(track.get("start_time") or 0))
        placed = apply_volume_pan(placed, volume=float(track.get("volume") or 1.0), pan=float(track.get("pan") or 0))
        layers.append(placed)
        volumes.append(1.0)
    mixed = mix_and_scale(layers, volumes)
    write_pcm16_mono(dest, mixed, sample_rate)
    return dest


def collect_line_wavs(store: AppStore, project_id: str, engine: Optional[str] = "auto") -> List[Path]:
    """Per-line WAVs. D3: a line with an export tempo ≠ 1 gets a stretched copy in
    exports/lines_tempo/ (pitch kept); the original take is never changed."""
    root = store.layout.project_dir(project_id)
    tempos = tempo_mod.TempoMap(store, project_id)
    out_dir = store.layout.project_exports(project_id) / "lines_tempo"
    paths = []
    for index, line in enumerate(store.list_lines(project_id), start=1):
        if not line.get("audio_path"):
            continue
        path = root / line["audio_path"]
        if not path.is_file():
            continue
        t = tempos.line_tempo(line["id"])
        if not tempo_mod.is_identity(t):
            dest = out_dir / ("%03d_%s_x%s.wav" % (index, line["id"][:8], ("%g" % t).replace(".", "_")))
            path = tempo_mod.stretch_file(path, dest, t, engine)
        paths.append(path)
    return paths
