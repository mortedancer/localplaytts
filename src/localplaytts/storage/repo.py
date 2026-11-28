from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from localplaytts.compat import utcnow_iso
from localplaytts.db import (
    LockedDb,
    init_app_db,
    init_project_db,
    row_to_dict,
    rows_to_dicts,
)
from localplaytts.ids import new_id
from localplaytts.jsonutil import dumps, loads_dict, loads_list
from localplaytts.linestatus import next_status
from localplaytts.paths import DataLayout
from localplaytts.storage.zipio import export_project_zip, import_project_zip

# Official §5 JSON columns that must be objects/arrays in API responses.
_PROJECT_JSON = ("settings",)
_CHARACTER_JSON = ("voice_profile", "aliases")
_LINE_JSON = ("params",)
_MIX_JSON = ("settings",)
_LOG_JSON = ("selection", "result", "usage_json")
_CLIP_JSON = ("meta",)
_JOB_JSON = ("target_ids", "produced_clip_ids", "failed_lines", "line_states", "limit_info")

DEFAULT_LINE_GAP_SEC = 0.3
_PAUSE_TAG_RE = re.compile(
    r"\[\s*пауза\s*:\s*([\d.]+)\s*(s|sec|сек|мс|ms)?\s*\]",
    re.IGNORECASE,
)
_BREAK_TAG_RE = re.compile(
    r"<\s*break\s*:\s*([\d.]+)\s*(ms|мс|s|sec)?\s*>",
    re.IGNORECASE,
)


def _unit_to_seconds(value: float, unit: Optional[str]) -> float:
    u = (unit or "").lower()
    if u in {"ms", "мс"}:
        return float(value) / 1000.0
    return float(value)


def pause_seconds_from_text(text: str) -> Optional[float]:
    if not text:
        return None
    last = None
    for rx in (_PAUSE_TAG_RE, _BREAK_TAG_RE):
        for match in rx.finditer(text):
            last = _unit_to_seconds(float(match.group(1)), match.group(2))
    return last


def is_speech_line(line: Dict[str, Any]) -> bool:
    lt = (line.get("line_type") or "").lower()
    if lt == "speech":
        return True
    if lt in {"pause", "note", "stage"}:
        return False
    return bool(line.get("character_id"))


def is_pause_line(line: Dict[str, Any]) -> bool:
    return (line.get("line_type") or "").lower() == "pause"


def gap_after_speech(
    line: Dict[str, Any],
    following: Sequence[Dict[str, Any]],
    default_gap: float,
) -> float:
    """Gap until the next speech line: pause lines, else [пауза:x] / <break>, else default."""
    interim: List[Dict[str, Any]] = []
    for item in following:
        if is_speech_line(item):
            break
        interim.append(item)
    pause_lines = [item for item in interim if is_pause_line(item)]
    if pause_lines:
        total = 0.0
        for item in pause_lines:
            tagged = pause_seconds_from_text(
                "%s %s" % (item.get("marked_text") or "", item.get("original_text") or "")
            )
            if tagged is not None:
                total += tagged
            else:
                total += float(item.get("duration_sec") or default_gap)
        return max(0.0, total)
    tagged = pause_seconds_from_text(
        "%s %s" % (line.get("marked_text") or "", line.get("original_text") or "")
    )
    if tagged is not None:
        return max(0.0, tagged)
    return max(0.0, float(default_gap))


def transcode_to_wav_24k(src: Path, dest: Path) -> None:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg не установлен")
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [exe, "-y", "-i", str(src), "-ac", "1", "-ar", "24000", "-sample_fmt", "s16", str(dest)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-400:]
        raise RuntimeError("ffmpeg could not convert the file: %s" % tail)


# SQLite has no native bool; expose official/addition flags as JSON booleans.
_BOOL_FIELDS = (
    "confirmed",
    "requires_confirmation",
    "text_leaves_machine",
    "cache_hit",
    "accepted",
    "force",
    "cancel_requested",
    "ducking",
    "muted",
    "solo",
)


def _clip_row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A track clip with ``meta`` parsed and ``muted`` as bool (pc-run-fixes-7)."""
    out = _parse_json_fields(row, _CLIP_JSON)
    if out is None:
        return None
    if not isinstance(out.get("meta"), dict):
        out["meta"] = {}
    out["muted"] = bool(out.get("muted"))
    return out


def _parse_json_fields(row: Optional[Dict[str, Any]], fields: Sequence[str]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    out = dict(row)
    for field in fields:
        if field not in out:
            continue
        if field == "aliases":
            out[field] = loads_list(out[field])
        elif field in ("target_ids", "produced_clip_ids", "failed_lines"):
            out[field] = loads_list(out[field])
        else:
            out[field] = loads_dict(out[field]) if out[field] is not None else {}
    for field in _BOOL_FIELDS:
        if field in out and out[field] is not None:
            out[field] = bool(out[field])
    return out


class AppStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout
        self.layout.ensure_root()
        self.app = LockedDb(init_app_db(self.layout.app_db))
        self._projects: Dict[str, LockedDb] = {}

    def close(self) -> None:
        for db in self._projects.values():
            db.close()
        self._projects.clear()
        self.app.close()

    def project_db(self, project_id: str) -> LockedDb:
        if project_id not in self._projects:
            path = self.layout.project_db(project_id)
            if not path.is_file():
                raise KeyError("project not found: %s" % project_id)
            self._projects[project_id] = LockedDb(init_project_db(path))
        return self._projects[project_id]

    # --- projects (registry + per-project db) ---

    def list_projects(self, include_deleted: bool = False) -> List[Dict[str, Any]]:
        if include_deleted:
            rows = self.app.fetchall("SELECT * FROM projects ORDER BY created_at DESC")
        else:
            rows = self.app.fetchall(
                "SELECT * FROM projects WHERE deleted_at IS NULL ORDER BY created_at DESC"
            )
        result = []
        for row in rows_to_dicts(rows):
            item = _parse_json_fields(row, _PROJECT_JSON)
            try:
                item.update(self._project_counts(item["id"]))
            except Exception:
                item.setdefault("scene_count", 0)
                item.setdefault("character_count", 0)
            result.append(item)
        return result

    def _project_counts(self, project_id: str) -> Dict[str, Any]:
        try:
            pdb = self.project_db(project_id)
        except KeyError:
            return {"scene_count": 0, "character_count": 0, "line_count": 0}
        scenes = pdb.fetchone("SELECT COUNT(*) AS n FROM scenes WHERE project_id=?", (project_id,))
        chars = pdb.fetchone("SELECT COUNT(*) AS n FROM characters WHERE project_id=?", (project_id,))
        lines = pdb.fetchone("SELECT COUNT(*) AS n FROM lines WHERE project_id=?", (project_id,))
        ready = pdb.fetchone(
            "SELECT COUNT(*) AS n FROM lines WHERE project_id=? AND status='ready'",
            (project_id,),
        )
        return {
            "scene_count": int(scenes["n"]) if scenes else 0,
            "character_count": int(chars["n"]) if chars else 0,
            "line_count": int(lines["n"]) if lines else 0,
            "lines_ready": int(ready["n"]) if ready else 0,
        }

    def get_project(self, project_id: str, include_deleted: bool = False) -> Dict[str, Any]:
        row = row_to_dict(self.app.fetchone("SELECT * FROM projects WHERE id=?", (project_id,)))
        if row is None:
            raise KeyError("project not found: %s" % project_id)
        if row.get("deleted_at") and not include_deleted:
            raise KeyError("project not found: %s" % project_id)
        # Merge live totals from the project db when it exists.
        try:
            pdb = self.project_db(project_id)
            live = row_to_dict(pdb.fetchone("SELECT * FROM project WHERE id=?", (project_id,)))
            if live:
                row["settings"] = live.get("settings", row.get("settings"))
                row["name"] = live.get("name", row["name"])
                row["xai_token_usage_total"] = live.get("xai_token_usage_total", 0)
                row["xai_cost_total"] = live.get("xai_cost_total", 0)
                row["created_at"] = live.get("created_at", row["created_at"])
                row["updated_at"] = live.get("updated_at")
                row["session_token_usage"] = live.get("session_token_usage", 0)
                row["session_cost_usd"] = live.get("session_cost_usd", 0)
        except KeyError:
            pass
        item = _parse_json_fields(row, _PROJECT_JSON)
        try:
            item.update(self._project_counts(project_id))
        except Exception:
            pass
        return item

    def create_project(self, name: str, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        project_id = new_id()
        now = utcnow_iso()
        settings = settings or {}
        settings_s = dumps(settings)
        self.layout.ensure_project(project_id)
        pdb = LockedDb(init_project_db(self.layout.project_db(project_id)))
        self._projects[project_id] = pdb
        pdb.execute(
            "INSERT INTO project(id, name, created_at, settings, updated_at) VALUES (?,?,?,?,?)",
            (project_id, name, now, settings_s, now),
        )
        # Default mix row (official Mix entity).
        pdb.execute(
            "INSERT INTO mixes(id, project_id, name, settings, created_at, updated_at, "
            "master_volume, normalize_lufs, sample_rate, format, ducking, ducking_db) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (new_id(), project_id, "default", dumps({}), now, now, 1.0, -16, 24000, "wav", 0, -9),
        )
        self.app.execute(
            "INSERT INTO projects(id, name, created_at, settings, updated_at) VALUES (?,?,?,?,?)",
            (project_id, name, now, settings_s, now),
        )
        return self.get_project(project_id)

    def update_project(self, project_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_project(project_id)
        name = patch.get("name", row["name"])
        settings = patch["settings"] if "settings" in patch else row.get("settings") or {}
        now = utcnow_iso()
        settings_s = dumps(settings)
        self.app.execute(
            "UPDATE projects SET name=?, settings=?, updated_at=? WHERE id=?",
            (name, settings_s, now, project_id),
        )
        self.project_db(project_id).execute(
            "UPDATE project SET name=?, settings=?, updated_at=? WHERE id=?",
            (name, settings_s, now, project_id),
        )
        return self.get_project(project_id)

    def soft_delete_project(self, project_id: str) -> Dict[str, Any]:
        self.get_project(project_id)
        now = utcnow_iso()
        self.app.execute(
            "UPDATE projects SET deleted_at=?, updated_at=? WHERE id=?",
            (now, now, project_id),
        )
        return self.get_project(project_id, include_deleted=True)

    def restore_project(self, project_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.app.fetchone("SELECT * FROM projects WHERE id=?", (project_id,)))
        if row is None:
            raise KeyError("project not found: %s" % project_id)
        now = utcnow_iso()
        self.app.execute(
            "UPDATE projects SET deleted_at=NULL, updated_at=? WHERE id=?",
            (now, project_id),
        )
        return self.get_project(project_id)

    def hard_delete_project(self, project_id: str) -> None:
        row = row_to_dict(self.app.fetchone("SELECT * FROM projects WHERE id=?", (project_id,)))
        if row is None:
            raise KeyError("project not found: %s" % project_id)
        db = self._projects.pop(project_id, None)
        if db is not None:
            db.close()
        folder = self.layout.project_dir(project_id)
        if folder.exists():
            shutil.rmtree(folder)
        self.app.execute("DELETE FROM projects WHERE id=?", (project_id,))

    def bump_xai_usage(self, project_id: str, tokens: int, cost: float, day: str) -> None:
        pdb = self.project_db(project_id)
        pdb.execute(
            "UPDATE project SET xai_token_usage_total = xai_token_usage_total + ?, "
            "xai_cost_total = xai_cost_total + ?, "
            "session_token_usage = session_token_usage + ?, "
            "session_cost_usd = session_cost_usd + ?, updated_at=? WHERE id=?",
            (int(tokens), float(cost), int(tokens), float(cost), utcnow_iso(), project_id),
        )
        live = row_to_dict(pdb.fetchone(
            "SELECT xai_token_usage_total, xai_cost_total FROM project WHERE id=?",
            (project_id,),
        ))
        self.app.execute(
            "UPDATE projects SET xai_token_usage_total=?, xai_cost_total=?, updated_at=? WHERE id=?",
            (live["xai_token_usage_total"], live["xai_cost_total"], utcnow_iso(), project_id),
        )
        existing = row_to_dict(self.app.fetchone("SELECT * FROM xai_daily_usage WHERE day=?", (day,)))
        if existing is None:
            self.app.execute(
                "INSERT INTO xai_daily_usage(day, tokens, cost_usd) VALUES (?,?,?)",
                (day, int(tokens), float(cost)),
            )
        else:
            self.app.execute(
                "UPDATE xai_daily_usage SET tokens = tokens + ?, cost_usd = cost_usd + ? WHERE day=?",
                (int(tokens), float(cost), day),
            )

    def daily_usage(self, day: str) -> Dict[str, Any]:
        row = row_to_dict(self.app.fetchone("SELECT * FROM xai_daily_usage WHERE day=?", (day,)))
        if row is None:
            return {"day": day, "tokens": 0, "cost_usd": 0.0}
        return row

    # --- zip ---

    def export_zip(
        self,
        project_id: str,
        dest: Optional[Path] = None,
        include_audio: bool = True,
        include_xai_log: bool = True,
        xai_csv: Optional[str] = None,
        extra_files: Optional[Dict[str, Path]] = None,
        extra_text: Optional[Dict[str, str]] = None,
        manifest_extra: Optional[Dict[str, Any]] = None,
    ) -> Path:
        project = self.get_project(project_id)
        dest = dest or (self.layout.project_exports(project_id) / ("project-%s.zip" % project_id))
        manifest = {
            "format": "localplaytts-project",
            "format_version": 1,
            "project": project,
        }
        if manifest_extra:
            manifest.update(manifest_extra)
        return export_project_zip(
            self.layout.project_dir(project_id),
            dest,
            manifest,
            include_audio=include_audio,
            include_xai_log=include_xai_log,
            xai_csv=xai_csv,
            extra_files=extra_files,
            extra_text=extra_text,
        )

    def import_zip(self, zip_path: Path) -> Dict[str, Any]:
        new_id_ = new_id()
        now = utcnow_iso()
        dest = self.layout.ensure_project(new_id_)
        manifest = import_project_zip(Path(zip_path), dest)
        db_path = self.layout.project_db(new_id_)
        # The archive may have contained meta.sqlite with the old id — reopen and rewrite ids.
        # If the extracted db exists under dest/meta.sqlite, keep schema and assign a new project id.
        if not db_path.is_file():
            # maybe extracted with a nested folder; still require meta.sqlite at root
            raise ValueError("archive has no meta.sqlite")
        pdb = LockedDb(init_project_db(db_path))
        self._projects[new_id_] = pdb
        old = row_to_dict(pdb.fetchone("SELECT * FROM project LIMIT 1"))
        name = (manifest.get("project") or {}).get("name") if isinstance(manifest, dict) else None
        if old:
            name = name or old.get("name") or "Imported project"
            settings = old.get("settings") or "{}"
            pdb.execute("UPDATE project SET id=?, name=?, updated_at=?", (new_id_, name, now))
        else:
            name = name or "Imported project"
            pdb.execute(
                "INSERT INTO project(id, name, created_at, settings, updated_at) VALUES (?,?,?,?,?)",
                (new_id_, name, now, dumps({}), now),
            )
            settings = dumps({})
        # Rewrite project_id on child tables to the new id (old rows stay otherwise).
        for table in ("acts", "scenes", "characters", "tracks", "mixes", "xai_request_logs",
                      "generation_jobs", "tts_cache"):
            try:
                pdb.execute("UPDATE %s SET project_id=?" % table, (new_id_,))
            except Exception:
                pass
        try:
            pdb.execute("UPDATE lines SET project_id=?", (new_id_,))
        except Exception:
            pass
        self.app.execute(
            "INSERT INTO projects(id, name, created_at, settings, updated_at) VALUES (?,?,?,?,?)",
            (new_id_, name, now, settings if isinstance(settings, str) else dumps(settings), now),
        )
        return self.get_project(new_id_)

    # --- scenes / acts / characters / lines ---

    def list_acts(self, project_id: str) -> List[Dict[str, Any]]:
        return rows_to_dicts(self.project_db(project_id).fetchall(
            'SELECT * FROM acts WHERE project_id=? ORDER BY "order"', (project_id,)
        ))

    def add_act(self, project_id: str, title: str, order: Optional[int] = None, heading_raw: Optional[str] = None) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        if order is None:
            row = pdb.fetchone('SELECT COALESCE(MAX("order"), -1) AS m FROM acts WHERE project_id=?', (project_id,))
            order = int(row["m"]) + 1 if row else 0
        act_id = new_id()
        pdb.execute(
            'INSERT INTO acts(id, project_id, title, "order", heading_raw) VALUES (?,?,?,?,?)',
            (act_id, project_id, title, int(order), heading_raw),
        )
        return row_to_dict(pdb.fetchone("SELECT * FROM acts WHERE id=?", (act_id,)))

    def list_scenes(self, project_id: str) -> List[Dict[str, Any]]:
        return rows_to_dicts(self.project_db(project_id).fetchall(
            'SELECT * FROM scenes WHERE project_id=? ORDER BY "order"', (project_id,)
        ))

    def get_scene(self, project_id: str, scene_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM scenes WHERE id=? AND project_id=?", (scene_id, project_id)
        ))
        if not row:
            raise KeyError("scene not found")
        return row

    def add_scene(
        self,
        project_id: str,
        title: str,
        order: Optional[int] = None,
        act_id: Optional[str] = None,
        heading_raw: Optional[str] = None,
        scene_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        if order is None:
            row = pdb.fetchone('SELECT COALESCE(MAX("order"), -1) AS m FROM scenes WHERE project_id=?', (project_id,))
            order = int(row["m"]) + 1 if row else 0
        scene_id = scene_id or new_id()
        pdb.execute(
            'INSERT INTO scenes(id, project_id, title, "order", act_id, heading_raw) VALUES (?,?,?,?,?,?)',
            (scene_id, project_id, title, int(order), act_id, heading_raw),
        )
        return self.get_scene(project_id, scene_id)

    def update_scene(self, project_id: str, scene_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_scene(project_id, scene_id)
        title = patch.get("title", row["title"])
        order = patch["order"] if "order" in patch else row["order"]
        act_id = patch["act_id"] if "act_id" in patch else row.get("act_id")
        heading_raw = patch["heading_raw"] if "heading_raw" in patch else row.get("heading_raw")
        self.project_db(project_id).execute(
            'UPDATE scenes SET title=?, "order"=?, act_id=?, heading_raw=? WHERE id=?',
            (title, int(order), act_id, heading_raw, scene_id),
        )
        return self.get_scene(project_id, scene_id)

    def set_scene_tempo(self, project_id: str, scene_id: str, tempo: Optional[float]) -> Dict[str, Any]:
        """D3: export tempo of a scene (None = inherit the project tempo)."""
        self.get_scene(project_id, scene_id)
        self.project_db(project_id).execute("UPDATE scenes SET tempo=? WHERE id=?", (tempo, scene_id))
        return self.get_scene(project_id, scene_id)

    def set_line_tempo(self, project_id: str, line_id: str, tempo: Optional[float]) -> Dict[str, Any]:
        """D3: export tempo of a line (None = inherit). Does not touch the status or the audio."""
        self.get_line(project_id, line_id)
        self.project_db(project_id).execute("UPDATE lines SET tempo=? WHERE id=?", (tempo, line_id))
        return self.get_line(project_id, line_id)

    def delete_scene(self, project_id: str, scene_id: str) -> None:
        self.get_scene(project_id, scene_id)
        pdb = self.project_db(project_id)
        pdb.execute("DELETE FROM lines WHERE scene_id=?", (scene_id,))
        pdb.execute("DELETE FROM scenes WHERE id=?", (scene_id,))

    def list_characters(self, project_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            'SELECT * FROM characters WHERE project_id=? ORDER BY "order", name', (project_id,)
        ))
        return [self.decorate_character(_parse_json_fields(r, _CHARACTER_JSON)) for r in rows]

    def get_character(self, project_id: str, character_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM characters WHERE id=? AND project_id=?", (character_id, project_id)
        ))
        if not row:
            raise KeyError("character not found")
        return self.decorate_character(_parse_json_fields(row, _CHARACTER_JSON))

    def add_character(
        self,
        project_id: str,
        name: str,
        voice_profile: Optional[Dict[str, Any]] = None,
        default_instruct: Optional[str] = None,
        aliases: Optional[List[str]] = None,
        color: Optional[str] = None,
        order: Optional[int] = None,
        character_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        if order is None:
            row = pdb.fetchone('SELECT COALESCE(MAX("order"), -1) AS m FROM characters WHERE project_id=?', (project_id,))
            order = int(row["m"]) + 1 if row else 0
        character_id = character_id or new_id()
        pdb.execute(
            'INSERT INTO characters(id, project_id, name, voice_profile, default_instruct, aliases, color, "order") '
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                character_id,
                project_id,
                name,
                dumps(voice_profile or {}),
                default_instruct,
                dumps(aliases or []),
                color,
                int(order),
            ),
        )
        return self.get_character(project_id, character_id)

    def update_character(self, project_id: str, character_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_character(project_id, character_id)
        name = patch.get("name", row["name"])
        vp = patch["voice_profile"] if "voice_profile" in patch else row.get("voice_profile") or {}
        di = patch["default_instruct"] if "default_instruct" in patch else row.get("default_instruct")
        aliases = patch["aliases"] if "aliases" in patch else row.get("aliases") or []
        color = patch["color"] if "color" in patch else row.get("color")
        order = patch["order"] if "order" in patch else row.get("order") or 0
        self.project_db(project_id).execute(
            'UPDATE characters SET name=?, voice_profile=?, default_instruct=?, aliases=?, color=?, "order"=? WHERE id=?',
            (name, dumps(vp), di, dumps(aliases), color, int(order), character_id),
        )
        return self.get_character(project_id, character_id)

    def delete_character(self, project_id: str, character_id: str) -> None:
        """pc-run-fixes-6: remove a character that has no lines (e.g. an extra one added by mistake)
        together with its empty voice tracks. Characters with lines are never removed here."""
        self.get_character(project_id, character_id)
        if any(ln.get("character_id") == character_id for ln in self.list_lines(project_id)):
            raise ValueError("the character still has lines")
        pdb = self.project_db(project_id)
        for tr in self.list_tracks(project_id):
            if tr.get("character_id") == character_id and not tr.get("clips"):
                pdb.execute("DELETE FROM tracks WHERE id=?", (tr["id"],))
        pdb.execute("DELETE FROM characters WHERE id=?", (character_id,))

    def decorate_character(self, ch: Dict[str, Any]) -> Dict[str, Any]:
        """Filled in by the API once the voice editor is available (resolved avatar URL)."""
        return ch

    def set_character_avatar_path(self, project_id: str, character_id: str, rel: Optional[str]) -> Dict[str, Any]:
        self.get_character(project_id, character_id)
        self.project_db(project_id).execute(
            "UPDATE characters SET avatar_path=? WHERE id=?", (rel, character_id),
        )
        return self.get_character(project_id, character_id)

    def find_character_by_name(self, project_id: str, name: str) -> Optional[Dict[str, Any]]:
        want = (name or "").strip().casefold()
        for ch in self.list_characters(project_id):
            if ch["name"].strip().casefold() == want:
                return ch
            for alias in ch.get("aliases") or []:
                if str(alias).strip().casefold() == want:
                    return ch
        return None

    def get_or_create_character(self, project_id: str, name: str) -> Dict[str, Any]:
        existing = self.find_character_by_name(project_id, name)
        if existing:
            return existing
        return self.add_character(project_id, name=name)

    def list_lines(self, project_id: str, scene_id: Optional[str] = None) -> List[Dict[str, Any]]:
        pdb = self.project_db(project_id)
        if scene_id:
            rows = rows_to_dicts(pdb.fetchall(
                'SELECT * FROM lines WHERE project_id=? AND scene_id=? ORDER BY "order"',
                (project_id, scene_id),
            ))
        else:
            rows = rows_to_dicts(pdb.fetchall(
                'SELECT * FROM lines WHERE project_id=? ORDER BY scene_id, "order"',
                (project_id,),
            ))
        return [_parse_json_fields(r, _LINE_JSON) for r in rows]

    def get_line(self, project_id: str, line_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM lines WHERE id=? AND project_id=?", (line_id, project_id)
        ))
        if not row:
            raise KeyError("line not found")
        return _parse_json_fields(row, _LINE_JSON)

    def add_line(
        self,
        project_id: str,
        scene_id: str,
        original_text: str,
        character_id: Optional[str] = None,
        marked_text: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        status: str = "draft",
        seed: Optional[int] = None,
        markup_source: str = "manual",
        line_type: str = "dialogue",
        order: Optional[int] = None,
        line_id: Optional[str] = None,
        audio_path: Optional[str] = None,
        tts_plan: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        if order is None:
            row = pdb.fetchone(
                'SELECT COALESCE(MAX("order"), -1) AS m FROM lines WHERE scene_id=?',
                (scene_id,),
            )
            order = int(row["m"]) + 1 if row else 0
        now = utcnow_iso()
        line_id = line_id or new_id()
        marked = marked_text if marked_text is not None else original_text
        pdb.execute(
            "INSERT INTO lines(id, scene_id, character_id, original_text, marked_text, params, "
            'audio_path, status, seed, markup_source, project_id, line_type, "order", created_at, updated_at, tts_plan) '
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                line_id, scene_id, character_id, original_text, marked, dumps(params or {}),
                audio_path, status, seed, markup_source, project_id, line_type, int(order),
                now, now, dumps(tts_plan) if tts_plan is not None else None,
            ),
        )
        return self.get_line(project_id, line_id)

    def update_line(self, project_id: str, line_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_line(project_id, line_id)
        status = next_status(row.get("status"), patch, audio_path=row.get("audio_path"))
        fields = {
            "scene_id": patch.get("scene_id", row["scene_id"]),
            "character_id": patch["character_id"] if "character_id" in patch else row.get("character_id"),
            "original_text": patch.get("original_text", row["original_text"]),
            "marked_text": patch.get("marked_text", row["marked_text"]),
            "params": dumps(patch["params"]) if "params" in patch else dumps(row.get("params") or {}),
            "audio_path": patch["audio_path"] if "audio_path" in patch else row.get("audio_path"),
            "status": status,
            "seed": patch["seed"] if "seed" in patch else row.get("seed"),
            "markup_source": patch.get("markup_source", row["markup_source"]),
            "line_type": patch.get("line_type", row.get("line_type") or "dialogue"),
            "order": int(patch["order"] if "order" in patch else row["order"]),
            "tts_plan": dumps(patch["tts_plan"]) if "tts_plan" in patch else (
                dumps(row["tts_plan"]) if isinstance(row.get("tts_plan"), dict) else row.get("tts_plan")
            ),
            "updated_at": utcnow_iso(),
        }
        self.project_db(project_id).execute(
            "UPDATE lines SET scene_id=?, character_id=?, original_text=?, marked_text=?, params=?, "
            'audio_path=?, status=?, seed=?, markup_source=?, line_type=?, "order"=?, tts_plan=?, updated_at=? '
            "WHERE id=?",
            (
                fields["scene_id"], fields["character_id"], fields["original_text"], fields["marked_text"],
                fields["params"], fields["audio_path"], fields["status"], fields["seed"],
                fields["markup_source"], fields["line_type"], fields["order"], fields["tts_plan"],
                fields["updated_at"], line_id,
            ),
        )
        return self.get_line(project_id, line_id)

    def delete_line(self, project_id: str, line_id: str) -> None:
        self.get_line(project_id, line_id)
        self.project_db(project_id).execute("DELETE FROM markup_versions WHERE line_id=?", (line_id,))
        self.project_db(project_id).execute("DELETE FROM lines WHERE id=?", (line_id,))

    def replace_script(
        self,
        project_id: str,
        acts: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        characters: List[Dict[str, Any]],
        lines: List[Dict[str, Any]],
    ) -> None:
        """Replace parsed structure (used by import). Does not drop tracks/mixes/logs."""
        pdb = self.project_db(project_id)
        pdb.executescript(
            "DELETE FROM markup_versions; DELETE FROM lines; DELETE FROM scenes; "
            "DELETE FROM characters; DELETE FROM acts;"
        )
        self._insert_structure(project_id, acts, scenes, characters, lines)

    def append_script(
        self,
        project_id: str,
        acts: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        characters: List[Dict[str, Any]],
        lines: List[Dict[str, Any]],
        after_scene_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """pc7 D8: add parsed scenes to the project without touching what is there.

        New scenes go to the end or right after ``after_scene_id`` (the scenes after it move
        down); speakers are matched to existing characters by name or alias (case-insensitive,
        their voices are kept), unknown ones are added. Existing scenes, lines, takes, clips and
        voices are not modified (only the order numbers of the scenes that move)."""
        existing_scenes = self.list_scenes(project_id)
        if after_scene_id is not None and not any(s["id"] == after_scene_id for s in existing_scenes):
            raise KeyError("scene not found")
        # characters: map by name / alias
        by_name: Dict[str, str] = {}
        existing_chars = self.list_characters(project_id)
        for ch in existing_chars:
            by_name.setdefault(str(ch["name"]).strip().casefold(), ch["id"])
            for a in ch.get("aliases") or []:
                by_name.setdefault(str(a).strip().casefold(), ch["id"])
        remap: Dict[str, str] = {}
        new_chars: List[Dict[str, Any]] = []
        mapped: List[str] = []
        next_order = max([int(c.get("order") or 0) for c in existing_chars] or [-1]) + 1
        for ch in characters:
            hit = by_name.get(str(ch["name"]).strip().casefold())
            if hit:
                remap[ch["id"]] = hit
                mapped.append(next(str(x["name"]) for x in existing_chars if x["id"] == hit))
            else:
                new_chars.append(dict(ch, order=next_order))
                next_order += 1
        # acts: same title → existing act; new acts after the existing ones
        existing_acts = self.list_acts(project_id)
        act_by_title = {str(a["title"]).strip().casefold(): a["id"] for a in existing_acts}
        act_remap: Dict[str, str] = {}
        new_acts: List[Dict[str, Any]] = []
        act_order = max([int(a.get("order") or 0) for a in existing_acts] or [-1]) + 1
        for a in acts:
            hit = act_by_title.get(str(a["title"]).strip().casefold())
            if hit:
                act_remap[a["id"]] = hit
            else:
                new_acts.append(dict(a, order=act_order))
                act_order += 1
        # scenes: insert position, renumber
        if after_scene_id is None:
            idx = len(existing_scenes)
        else:
            idx = next(i for i, s in enumerate(existing_scenes) if s["id"] == after_scene_id) + 1
        anchor = existing_scenes[idx - 1] if idx > 0 else (existing_scenes[0] if existing_scenes else None)
        default_act = anchor.get("act_id") if anchor else None
        new_scenes = []
        for sc in sorted(scenes, key=lambda x: int(x["order"])):
            aid = sc.get("act_id")
            aid = act_remap.get(aid, aid) if aid else default_act
            new_scenes.append(dict(sc, act_id=aid))
        ordered = existing_scenes[:idx] + new_scenes + existing_scenes[idx:]
        base = min([int(s["order"]) for s in existing_scenes] or [0])
        pdb = self.project_db(project_id)
        for i, sc in enumerate(ordered):
            sc["order"] = base + i
        for sc in existing_scenes:
            pdb.execute('UPDATE scenes SET "order"=? WHERE id=?', (int(sc["order"]), sc["id"]))
        new_lines = [dict(ln, character_id=remap.get(ln.get("character_id"), ln.get("character_id"))) for ln in lines]
        self._insert_structure(project_id, new_acts, new_scenes, new_chars, new_lines)
        return {
            "mode": "append",
            "after_scene_id": after_scene_id,
            "scenes_added": [s["id"] for s in new_scenes],
            "lines_added": len(new_lines),
            "characters_added": [c["name"] for c in new_chars],
            "characters_matched": sorted(set(mapped)),
        }

    def _insert_structure(
        self,
        project_id: str,
        acts: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        characters: List[Dict[str, Any]],
        lines: List[Dict[str, Any]],
    ) -> None:
        pdb = self.project_db(project_id)
        for act in acts:
            pdb.execute(
                'INSERT INTO acts(id, project_id, title, "order", heading_raw) VALUES (?,?,?,?,?)',
                (act["id"], project_id, act["title"], int(act["order"]), act.get("heading_raw")),
            )
        for sc in scenes:
            pdb.execute(
                'INSERT INTO scenes(id, project_id, title, "order", act_id, heading_raw) VALUES (?,?,?,?,?,?)',
                (sc["id"], project_id, sc["title"], int(sc["order"]), sc.get("act_id"), sc.get("heading_raw")),
            )
        for ch in characters:
            pdb.execute(
                'INSERT INTO characters(id, project_id, name, voice_profile, default_instruct, aliases, color, "order") '
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    ch["id"], project_id, ch["name"], dumps(ch.get("voice_profile") or {}),
                    ch.get("default_instruct"), dumps(ch.get("aliases") or []),
                    ch.get("color"), int(ch.get("order") or 0),
                ),
            )
        now = utcnow_iso()
        for ln in lines:
            pdb.execute(
                "INSERT INTO lines(id, scene_id, character_id, original_text, marked_text, params, "
                'audio_path, status, seed, markup_source, project_id, line_type, "order", created_at, updated_at, tts_plan) '
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ln["id"], ln["scene_id"], ln.get("character_id"), ln["original_text"],
                    ln.get("marked_text") if ln.get("marked_text") is not None else ln["original_text"],
                    dumps(ln.get("params") or {}), ln.get("audio_path"), ln.get("status") or "draft",
                    ln.get("seed"), ln.get("markup_source") or "manual", project_id,
                    ln.get("line_type") or "dialogue", int(ln["order"]), now, now,
                    dumps(ln["tts_plan"]) if ln.get("tts_plan") else None,
                ),
            )

    # --- markup history (addition) ---

    def add_markup_version(
        self,
        project_id: str,
        line_id: str,
        source: str,
        marked_text: str,
        ast_json: Optional[Dict[str, Any]] = None,
        xai_request_id: Optional[str] = None,
        accepted: bool = True,
    ) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        row = pdb.fetchone(
            "SELECT COALESCE(MAX(version), 0) AS m FROM markup_versions WHERE line_id=?",
            (line_id,),
        )
        version = int(row["m"]) + 1 if row else 1
        vid = new_id()
        now = utcnow_iso()
        pdb.execute(
            "INSERT INTO markup_versions(id, line_id, version, source, marked_text, ast_json, xai_request_id, created_at, accepted) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (vid, line_id, version, source, marked_text, dumps(ast_json) if ast_json is not None else None,
             xai_request_id, now, 1 if accepted else 0),
        )
        return row_to_dict(pdb.fetchone("SELECT * FROM markup_versions WHERE id=?", (vid,)))

    def list_markup_versions(self, project_id: str, line_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            "SELECT * FROM markup_versions WHERE line_id=? ORDER BY version DESC", (line_id,)
        ))
        for r in rows:
            r["ast_json"] = loads_dict(r.get("ast_json")) if r.get("ast_json") else None
        return rows

    # --- tracks / mixes ---

    def list_tracks(self, project_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            'SELECT * FROM tracks WHERE project_id=? ORDER BY "order", start_time', (project_id,)
        ))
        out = []
        for row in rows:
            item = _parse_json_fields(row, ())
            item["clips"] = self.list_clips(project_id, track_id=item["id"])
            out.append(item)
        return out

    def add_track(self, project_id: str, type: str, **kwargs: Any) -> Dict[str, Any]:
        tid = new_id()
        pdb = self.project_db(project_id)
        order = kwargs.get("order")
        if order is None:
            row = pdb.fetchone('SELECT COALESCE(MAX("order"), -1) AS m FROM tracks WHERE project_id=?', (project_id,))
            order = int(row["m"]) + 1 if row else 0
        pdb.execute(
            'INSERT INTO tracks(id, project_id, type, audio_path, volume, pan, start_time, name, character_id, end_time, fade_in, fade_out, "order", muted, solo, color) '
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid, project_id, type, kwargs.get("audio_path"),
                float(kwargs.get("volume", 1.0)), float(kwargs.get("pan", 0.0)),
                float(kwargs.get("start_time", 0.0)), kwargs.get("name"),
                kwargs.get("character_id"), kwargs.get("end_time"),
                float(kwargs.get("fade_in", 0.0)), float(kwargs.get("fade_out", 0.0)), int(order),
                1 if kwargs.get("muted") else 0,
                1 if kwargs.get("solo") else 0,
                kwargs.get("color"),
            ),
        )
        return _parse_json_fields(row_to_dict(pdb.fetchone("SELECT * FROM tracks WHERE id=?", (tid,))), ())

    def update_track(self, project_id: str, track_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        row = row_to_dict(pdb.fetchone("SELECT * FROM tracks WHERE id=? AND project_id=?", (track_id, project_id)))
        if not row:
            raise KeyError("track not found")
        merged = dict(row)
        merged.update({k: v for k, v in patch.items() if k != "id"})
        pdb.execute(
            'UPDATE tracks SET type=?, audio_path=?, volume=?, pan=?, start_time=?, name=?, character_id=?, end_time=?, fade_in=?, fade_out=?, "order"=?, muted=?, solo=?, color=? WHERE id=?',
            (
                merged["type"], merged.get("audio_path"), float(merged.get("volume") or 1),
                float(merged.get("pan") or 0), float(merged.get("start_time") or 0),
                merged.get("name"), merged.get("character_id"), merged.get("end_time"),
                float(merged.get("fade_in") or 0), float(merged.get("fade_out") or 0),
                int(merged.get("order") or 0),
                1 if merged.get("muted") else 0,
                1 if merged.get("solo") else 0,
                merged.get("color"),
                track_id,
            ),
        )
        item = _parse_json_fields(row_to_dict(pdb.fetchone("SELECT * FROM tracks WHERE id=?", (track_id,))), ())
        item["clips"] = self.list_clips(project_id, track_id=track_id)
        return item

    def delete_track(self, project_id: str, track_id: str) -> None:
        pdb = self.project_db(project_id)
        pdb.execute("DELETE FROM track_clips WHERE track_id=? AND project_id=?", (track_id, project_id))
        pdb.execute("DELETE FROM tracks WHERE id=? AND project_id=?", (track_id, project_id))

    def list_clips(self, project_id: str, track_id: Optional[str] = None) -> List[Dict[str, Any]]:
        pdb = self.project_db(project_id)
        if track_id:
            rows = rows_to_dicts(pdb.fetchall(
                'SELECT * FROM track_clips WHERE project_id=? AND track_id=? ORDER BY "order", start_time',
                (project_id, track_id),
            ))
            return [_clip_row(r) for r in rows]
        else:
            rows = rows_to_dicts(pdb.fetchall(
                'SELECT * FROM track_clips WHERE project_id=? ORDER BY start_time',
                (project_id,),
            ))
        return [_clip_row(r) for r in rows]

    def add_clip(self, project_id: str, track_id: str, **kwargs: Any) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        tid = kwargs.get("id") or new_id()
        order = kwargs.get("order")
        if order is None:
            row = pdb.fetchone(
                'SELECT COALESCE(MAX("order"), -1) AS m FROM track_clips WHERE track_id=?',
                (track_id,),
            )
            order = int(row["m"]) + 1 if row else 0
        pdb.execute(
            'INSERT INTO track_clips(id, project_id, track_id, name, start_time, duration, volume, pan, fade_in_ms, fade_out_ms, line_id, audio_path, color, "order", muted, meta) '
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid, project_id, track_id, kwargs.get("name"),
                float(kwargs.get("start_time") or 0),
                kwargs.get("duration"),
                float(kwargs.get("volume", 1.0)),
                float(kwargs.get("pan") or 0),
                int(kwargs.get("fade_in_ms") or 0),
                int(kwargs.get("fade_out_ms") or 0),
                kwargs.get("line_id"),
                kwargs.get("audio_path"),
                kwargs.get("color"),
                int(order),
                1 if kwargs.get("muted") else 0,
                dumps(kwargs.get("meta") or {}),
            ),
        )
        return _clip_row(row_to_dict(pdb.fetchone("SELECT * FROM track_clips WHERE id=?", (tid,))))

    def get_clip(self, project_id: str, clip_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM track_clips WHERE id=? AND project_id=?", (clip_id, project_id)
        ))
        if not row:
            raise KeyError("clip not found")
        return _clip_row(row)

    def update_clip(self, project_id: str, clip_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        row = self.get_clip(project_id, clip_id)
        merged = dict(row)
        merged.update({k: v for k, v in patch.items() if k != "id"})
        self.project_db(project_id).execute(
            "UPDATE track_clips SET track_id=?, name=?, start_time=?, duration=?, volume=?, pan=?, "
            'fade_in_ms=?, fade_out_ms=?, line_id=?, audio_path=?, color=?, "order"=?, muted=?, meta=? WHERE id=?',
            (
                merged.get("track_id"), merged.get("name"),
                float(merged.get("start_time") or 0), merged.get("duration"),
                float(merged.get("volume") if merged.get("volume") is not None else 1),
                float(merged.get("pan") or 0),
                int(merged.get("fade_in_ms") or 0), int(merged.get("fade_out_ms") or 0),
                merged.get("line_id"), merged.get("audio_path"), merged.get("color"),
                int(merged.get("order") or 0),
                1 if merged.get("muted") else 0,
                dumps(merged.get("meta") or {}),
                clip_id,
            ),
        )
        return self.get_clip(project_id, clip_id)

    def delete_clip(self, project_id: str, clip_id: str) -> None:
        self.project_db(project_id).execute(
            "DELETE FROM track_clips WHERE id=? AND project_id=?", (clip_id, project_id)
        )

    def iter_lines_in_play_order(self, project_id: str) -> List[Dict[str, Any]]:
        """Lines in act/scene/order, not raw scene_id sort."""
        out: List[Dict[str, Any]] = []
        for scene in self.list_scenes(project_id):
            out.extend(self.list_lines(project_id, scene_id=scene["id"]))
        return out

    def _clips_by_line_id(self, project_id: str) -> Dict[str, Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        for clip in self.list_clips(project_id):
            lid = clip.get("line_id")
            if lid:
                found[lid] = clip
        return found

    def _clip_name_for_line(self, project_id: str, line: Dict[str, Any]) -> str:
        name = "Реплика"
        cid = line.get("character_id")
        if cid:
            try:
                name = self.get_character(project_id, cid)["name"]
            except KeyError:
                pass
        raw = (line.get("original_text") or line.get("marked_text") or "").strip()
        raw = re.sub(r"\[[^\]]*\]|<[^>]+>", " ", raw)
        words = [w for w in raw.split() if w]
        preview = " ".join(words[:6])
        if len(words) > 6:
            preview += "…"
        return ("%s: %s" % (name, preview)) if preview else name

    def _voice_track_for_line(self, project_id: str, line: Dict[str, Any]) -> Dict[str, Any]:
        """One voice track per character; lines without a character get their own track."""
        char_id = line.get("character_id")
        tracks = self.list_tracks(project_id)
        if char_id:
            found = [tr for tr in tracks if tr.get("type") == "voice" and tr.get("character_id") == char_id]
        else:
            found = [tr for tr in tracks if tr.get("type") == "voice" and not tr.get("character_id")]
        if found:
            return found[0]
        name = "Голос"
        color = None
        if char_id:
            try:
                ch = self.get_character(project_id, char_id)
                name = ch["name"]
                color = ch.get("color")
            except KeyError:
                name = "Голос"
        else:
            name = "Stage direction"
        return self.add_track(project_id, type="voice", name=name, character_id=char_id, color=color)

    def _pack_line_clips(
        self,
        project_id: str,
        gap_sec: float = DEFAULT_LINE_GAP_SEC,
        *,
        from_line_id: Optional[str] = None,
        preserve_start_line_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Lay out every line-backed clip in scene/act/line order.

        Clips of different characters are packed on a single timeline (no overlaps).
        When ``from_line_id`` is set, earlier clips keep their positions and only
        this line plus everything after it is moved. ``preserve_start_line_id``
        keeps that clip's start (if it still sits after the previous clip).
        """
        default_gap = DEFAULT_LINE_GAP_SEC if gap_sec is None else float(gap_sec)
        lines = self.iter_lines_in_play_order(project_id)
        clips_by_line = self._clips_by_line_id(project_id)
        last_line: Optional[Dict[str, Any]] = None
        last_end = 0.0
        interim: List[Dict[str, Any]] = []
        started = from_line_id is None
        for item in lines:
            clip = clips_by_line.get(item["id"])
            if not clip:
                interim.append(item)
                continue
            if item["id"] == from_line_id:
                started = True
            if last_line is None:
                min_start = 0.0
            else:
                min_start = last_end + gap_after_speech(last_line, interim, default_gap)
            if not started:
                last_line = item
                last_end = float(clip.get("start_time") or 0) + float(clip.get("duration") or 0)
                interim = []
                continue
            if item["id"] == preserve_start_line_id:
                start = max(min_start, float(clip.get("start_time") or 0))
            else:
                start = min_start
            if abs(float(clip.get("start_time") or 0) - start) > 1e-6:
                clip = self.update_clip(project_id, clip["id"], {"start_time": start})
                clips_by_line[item["id"]] = clip
            last_line = item
            last_end = start + float(clip.get("duration") or 0)
            interim = []
        # pc-run-fixes-7: SFX cues anchored to lines follow them
        from localplaytts.sfx.cues import reanchor
        reanchor(self, project_id)
        return self.list_tracks(project_id)

    def upsert_line_clip(self, project_id: str, line: Dict[str, Any], duration_sec: float) -> Dict[str, Any]:
        """Place or update a voice clip for a generated line.

        New clips start after the previous line-backed clip in play order.
        If a clip already exists, its start is kept when possible; a longer or
        shorter duration then ripples through every following clip so different
        characters never overlap and line order stays monotonic.
        """
        track = self._voice_track_for_line(project_id, line)
        existing = self._clips_by_line_id(project_id).get(line["id"])
        if existing:
            patch: Dict[str, Any] = {
                "audio_path": line.get("audio_path"),
                "duration": duration_sec,
                "track_id": track["id"],
            }
            if existing.get("name") in (None, "", line.get("id")):
                patch["name"] = self._clip_name_for_line(project_id, line)
            self.update_clip(project_id, existing["id"], patch)
            self._pack_line_clips(
                project_id,
                DEFAULT_LINE_GAP_SEC,
                from_line_id=line["id"],
                preserve_start_line_id=line["id"],
            )
            return self.get_clip(project_id, existing["id"])
        start = 0.0
        # Temporary start; _pack_line_clips will compute the real one.
        created = self.add_clip(
            project_id, track["id"],
            name=self._clip_name_for_line(project_id, line),
            start_time=start,
            duration=duration_sec,
            line_id=line["id"],
            audio_path=line.get("audio_path"),
            color=track.get("color"),
        )
        self._pack_line_clips(project_id, DEFAULT_LINE_GAP_SEC, from_line_id=line["id"])
        return self.get_clip(project_id, created["id"])

    def relayout_voice_clips(self, project_id: str, gap_sec: float = DEFAULT_LINE_GAP_SEC) -> List[Dict[str, Any]]:
        """Recompute start_time of all line-backed voice clips in play order."""
        return self._pack_line_clips(project_id, gap_sec)

    def add_uploaded_clip(
        self,
        project_id: str,
        track_id: str,
        source: Path,
        original_name: str,
        start_time: Optional[float] = None,
    ) -> Dict[str, Any]:
        track = next((t for t in self.list_tracks(project_id) if t["id"] == track_id), None)
        if not track:
            raise KeyError("track not found")
        clip_id = new_id()
        rel = "audio/clips/%s.wav" % clip_id
        dest = self.layout.project_dir(project_id) / rel
        transcode_to_wav_24k(source, dest)
        from localplaytts.audio.wavutil import duration_ms
        dur = max(0.001, duration_ms(dest) / 1000.0)
        if start_time is None:
            last_end = 0.0
            for clip in self.list_clips(project_id, track_id=track_id):
                last_end = max(last_end, float(clip.get("start_time") or 0) + float(clip.get("duration") or 0))
            start_time = last_end
        name = Path(original_name).name or "Клип"
        return self.add_clip(
            project_id,
            track_id,
            id=clip_id,
            name=name,
            start_time=float(start_time),
            duration=dur,
            audio_path=rel,
            color=track.get("color"),
        )


    def list_mixes(self, project_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            "SELECT * FROM mixes WHERE project_id=? ORDER BY created_at", (project_id,)
        ))
        return [_parse_json_fields(r, _MIX_JSON) for r in rows]

    def upsert_mix(self, project_id: str, patch: Dict[str, Any], mix_id: Optional[str] = None) -> Dict[str, Any]:
        pdb = self.project_db(project_id)
        now = utcnow_iso()
        mixes = self.list_mixes(project_id)
        if not mix_id and mixes:
            mix_id = mixes[0]["id"]
        if mix_id:
            row = row_to_dict(pdb.fetchone("SELECT * FROM mixes WHERE id=? AND project_id=?", (mix_id, project_id)))
            if not row:
                raise KeyError("mix not found")
            settings = patch["settings"] if "settings" in patch else loads_dict(row.get("settings"))
            name = patch.get("name", row.get("name"))
            output_path = patch["output_path"] if "output_path" in patch else row.get("output_path")
            master_volume = patch["master_volume"] if "master_volume" in patch else row.get("master_volume", 1.0)
            normalize_lufs = patch["normalize_lufs"] if "normalize_lufs" in patch else row.get("normalize_lufs", -16)
            sample_rate = patch["sample_rate"] if "sample_rate" in patch else row.get("sample_rate", 24000)
            fmt = patch["format"] if "format" in patch else row.get("format") or "wav"
            ducking = patch["ducking"] if "ducking" in patch else row.get("ducking")
            ducking_db = patch["ducking_db"] if "ducking_db" in patch else row.get("ducking_db", -9)
            pdb.execute(
                "UPDATE mixes SET name=?, settings=?, output_path=?, updated_at=?, "
                "master_volume=?, normalize_lufs=?, sample_rate=?, format=?, ducking=?, ducking_db=? WHERE id=?",
                (
                    name, dumps(settings), output_path, now,
                    float(master_volume if master_volume is not None else 1.0),
                    float(normalize_lufs if normalize_lufs is not None else -16),
                    int(sample_rate or 24000),
                    fmt,
                    1 if ducking else 0,
                    float(ducking_db if ducking_db is not None else -9),
                    mix_id,
                ),
            )
            return _parse_json_fields(row_to_dict(pdb.fetchone("SELECT * FROM mixes WHERE id=?", (mix_id,))), _MIX_JSON)
        mid = new_id()
        pdb.execute(
            "INSERT INTO mixes(id, project_id, name, settings, output_path, created_at, updated_at, "
            "master_volume, normalize_lufs, sample_rate, format, ducking, ducking_db) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                mid, project_id, patch.get("name") or "default", dumps(patch.get("settings") or {}),
                patch.get("output_path"), now, now,
                float(patch.get("master_volume") if patch.get("master_volume") is not None else 1.0),
                float(patch.get("normalize_lufs") if patch.get("normalize_lufs") is not None else -16),
                int(patch.get("sample_rate") or 24000),
                patch.get("format") or "wav",
                1 if patch.get("ducking") else 0,
                float(patch.get("ducking_db") if patch.get("ducking_db") is not None else -9),
            ),
        )
        return _parse_json_fields(row_to_dict(pdb.fetchone("SELECT * FROM mixes WHERE id=?", (mid,))), _MIX_JSON)

    # --- jobs / cache / xai logs ---

    def add_job(self, project_id: str, scope: str, target_ids: List[str], force: bool = False) -> Dict[str, Any]:
        jid = new_id()
        now = utcnow_iso()
        self.project_db(project_id).execute(
            "INSERT INTO generation_jobs(id, project_id, scope, target_ids, status, force, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (jid, project_id, scope, dumps(target_ids), "queued", 1 if force else 0, now),
        )
        return self.get_job(project_id, jid)

    def get_job(self, project_id: str, job_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM generation_jobs WHERE id=?", (job_id,)
        ))
        if not row:
            raise KeyError("job not found")
        return _parse_json_fields(row, _JOB_JSON)

    def find_job(self, job_id: str) -> Tuple[str, Dict[str, Any]]:
        for proj in self.list_projects(include_deleted=True):
            try:
                return proj["id"], self.get_job(proj["id"], job_id)
            except KeyError:
                continue
        raise KeyError("job not found")

    def list_jobs(self, project_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            "SELECT * FROM generation_jobs ORDER BY created_at DESC"
        ))
        return [_parse_json_fields(r, _JOB_JSON) for r in rows]

    def update_job(self, project_id: str, job_id: str, **fields: Any) -> Dict[str, Any]:
        allowed = {
            "status", "progress", "message", "error", "cache_hits", "produced_clip_ids",
            "started_at", "finished_at", "cancel_requested", "failed_lines", "line_states", "limit_info",
        }
        parts = []
        values: List[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key in ("produced_clip_ids", "failed_lines", "line_states", "limit_info") and not isinstance(value, str):
                value = dumps(value)
            parts.append("%s=?" % key)
            values.append(value)
        if parts:
            values.append(job_id)
            self.project_db(project_id).execute(
                "UPDATE generation_jobs SET %s WHERE id=?" % ", ".join(parts), values
            )
        return self.get_job(project_id, job_id)

    def request_cancel(self, project_id: str, job_id: str) -> Dict[str, Any]:
        job = self.get_job(project_id, job_id)
        if job["status"] in ("done", "error", "cancelled"):
            return job
        return self.update_job(project_id, job_id, cancel_requested=1, status="cancelling")

    def cache_get(self, project_id: str, cache_key: str) -> Optional[Dict[str, Any]]:
        return row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM tts_cache WHERE cache_key=?", (cache_key,)
        ))

    def cache_put(
        self,
        project_id: str,
        cache_key: str,
        rel_path: str,
        duration_ms: int,
        sample_rate: int,
        params: Dict[str, Any],
        line_id: Optional[str] = None,
        job_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cid = new_id()
        now = utcnow_iso()
        pdb = self.project_db(project_id)
        existing = self.cache_get(project_id, cache_key)
        if existing:
            pdb.execute(
                "UPDATE tts_cache SET rel_path=?, duration_ms=?, sample_rate=?, params=?, line_id=?, job_id=? WHERE cache_key=?",
                (rel_path, int(duration_ms), int(sample_rate), dumps(params), line_id, job_id, cache_key),
            )
            return self.cache_get(project_id, cache_key)
        pdb.execute(
            "INSERT INTO tts_cache(id, project_id, line_id, job_id, cache_key, rel_path, duration_ms, sample_rate, params, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, project_id, line_id, job_id, cache_key, rel_path, int(duration_ms), int(sample_rate), dumps(params), now),
        )
        return self.cache_get(project_id, cache_key)

    def add_xai_log(self, project_id: str, **kwargs: Any) -> Dict[str, Any]:
        lid = kwargs.get("id") or new_id()
        now = kwargs.get("timestamp") or utcnow_iso()
        pdb = self.project_db(project_id)
        pdb.execute(
            "INSERT INTO xai_request_logs("
            "id, project_id, timestamp, mode, prompt_tokens, completion_tokens, estimated_cost, actual_cost, status, "
            "chars, est_tokens_in, est_tokens_out, total_tokens, model, confirmed, confirmed_at, "
            "requires_confirmation, confirmation_threshold, text_leaves_machine, cache_hit, input_hash, "
            "selection, warning, result, error, completed_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                lid, project_id, now, kwargs["mode"],
                kwargs.get("prompt_tokens"), kwargs.get("completion_tokens"),
                kwargs.get("estimated_cost"), kwargs.get("actual_cost"),
                kwargs.get("status") or "estimated",
                kwargs.get("chars"), kwargs.get("est_tokens_in"), kwargs.get("est_tokens_out"),
                kwargs.get("total_tokens"), kwargs.get("model"),
                1 if kwargs.get("confirmed") else 0, kwargs.get("confirmed_at"),
                1 if kwargs.get("requires_confirmation") else 0,
                kwargs.get("confirmation_threshold"),
                0 if kwargs.get("text_leaves_machine") is False else 1,
                1 if kwargs.get("cache_hit") else 0,
                kwargs.get("input_hash"),
                dumps(kwargs["selection"]) if kwargs.get("selection") is not None and not isinstance(kwargs.get("selection"), str) else kwargs.get("selection"),
                kwargs.get("warning"),
                dumps(kwargs["result"]) if kwargs.get("result") is not None and not isinstance(kwargs.get("result"), str) else kwargs.get("result"),
                kwargs.get("error"),
                kwargs.get("completed_at"),
            ),
        )
        return self.get_xai_log(project_id, lid)

    def get_xai_log(self, project_id: str, log_id: str) -> Dict[str, Any]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM xai_request_logs WHERE id=?", (log_id,)
        ))
        if not row:
            raise KeyError("xai request not found")
        return _parse_json_fields(row, _LOG_JSON)

    def find_xai_log(self, log_id: str) -> Tuple[str, Dict[str, Any]]:
        for proj in self.list_projects(include_deleted=True):
            try:
                return proj["id"], self.get_xai_log(proj["id"], log_id)
            except KeyError:
                continue
        raise KeyError("xai request not found")

    def update_xai_log(self, project_id: str, log_id: str, **fields: Any) -> Dict[str, Any]:
        mapping = {
            "status": "status",
            "prompt_tokens": "prompt_tokens",
            "completion_tokens": "completion_tokens",
            "estimated_cost": "estimated_cost",
            "actual_cost": "actual_cost",
            "total_tokens": "total_tokens",
            "confirmed": "confirmed",
            "confirmed_at": "confirmed_at",
            "cache_hit": "cache_hit",
            "warning": "warning",
            "result": "result",
            "error": "error",
            "completed_at": "completed_at",
            # pc-run-fixes-9 ticket fields
            "sent_at": "sent_at",
            "last_poll_at": "last_poll_at",
            "xai_request_id": "xai_request_id",
            "transport": "transport",
            "chunk_index": "chunk_index",
            "chunk_total": "chunk_total",
            "parent_ticket_id": "parent_ticket_id",
            "raw_path": "raw_path",
            "request_path": "request_path",
            "usage_json": "usage_json",
            "attempt": "attempt",
            "retry_of": "retry_of",
            "poll_count": "poll_count",
            "est_wait_s": "est_wait_s",
            "kind": "kind",
            "spend_state": "spend_state",
            "settled_at": "settled_at",
            "auto_retry": "auto_retry",
            "selection": "selection",
            "model": "model",
            "requires_confirmation": "requires_confirmation",
        }
        parts = []
        values: List[Any] = []
        for key, column in mapping.items():
            if key not in fields:
                continue
            value = fields[key]
            if key in ("result", "selection", "usage_json") and not isinstance(value, str) and value is not None:
                value = dumps(value)
            if key in ("confirmed", "cache_hit", "requires_confirmation") and isinstance(value, bool):
                value = 1 if value else 0
            parts.append("%s=?" % column)
            values.append(value)
        if parts:
            values.append(log_id)
            self.project_db(project_id).execute(
                "UPDATE xai_request_logs SET %s WHERE id=?" % ", ".join(parts), values
            )
        return self.get_xai_log(project_id, log_id)

    def list_xai_logs(self, project_id: str) -> List[Dict[str, Any]]:
        rows = rows_to_dicts(self.project_db(project_id).fetchall(
            "SELECT * FROM xai_request_logs ORDER BY timestamp DESC"
        ))
        return [_parse_json_fields(r, _LOG_JSON) for r in rows]

    def list_xai_tickets(self, project_id: str, statuses: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
        """pc-run-fixes-9: tickets of a project (optionally only the given statuses), oldest first."""
        if statuses:
            rows = self.project_db(project_id).fetchall(
                "SELECT * FROM xai_request_logs WHERE status IN (%s) ORDER BY timestamp ASC, chunk_index ASC"
                % ",".join("?" for _ in statuses), tuple(statuses))
        else:
            rows = self.project_db(project_id).fetchall(
                "SELECT * FROM xai_request_logs ORDER BY timestamp ASC, chunk_index ASC")
        return [_parse_json_fields(r, _LOG_JSON) for r in rows_to_dicts(rows)]

    def claim_xai_log(self, project_id: str, log_id: str, from_statuses: Sequence[str], to_status: str,
                      **fields: Any) -> bool:
        """fixes-10 J2: atomic status transition (compare-and-set). True only for the caller that won."""
        from localplaytts.paid.journal import claim
        return claim(self.project_db(project_id), "xai_request_logs", log_id, from_statuses, to_status, **fields)

    def xai_auto_retry_of(self, project_id: str, ticket_id: str) -> Optional[Dict[str, Any]]:
        """The automatic retry ticket created for ``ticket_id`` (at most one), if any."""
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM xai_request_logs WHERE retry_of=? AND auto_retry=1 ORDER BY timestamp ASC LIMIT 1",
            (ticket_id,)))
        return _parse_json_fields(row, _LOG_JSON) if row else None

    def xai_children(self, project_id: str, parent_id: str) -> List[Dict[str, Any]]:
        rows = self.project_db(project_id).fetchall(
            "SELECT * FROM xai_request_logs WHERE parent_ticket_id=? ORDER BY chunk_index ASC", (parent_id,))
        return [_parse_json_fields(r, _LOG_JSON) for r in rows_to_dicts(rows)]

    def find_xai_cache(self, project_id: str, input_hash: str, mode: str) -> Optional[Dict[str, Any]]:
        row = row_to_dict(self.project_db(project_id).fetchone(
            "SELECT * FROM xai_request_logs WHERE input_hash=? AND mode=? AND cache_hit=0 "
            "AND status IN ('sent','cached','accepted','partial') AND result IS NOT NULL "
            "ORDER BY timestamp DESC LIMIT 1",
            (input_hash, mode),
        ))
        return _parse_json_fields(row, _LOG_JSON) if row else None
