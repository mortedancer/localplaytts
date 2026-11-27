from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Iterable, Optional

MANIFEST_NAME = "localplaytts-project.json"
SKIP_DIR_NAMES = {"cache", "__pycache__", "secrets"}
# Top-level project folders that hold generated archives/renders: never packed into a project ZIP
# (the ZIP itself is written to <project>/exports/, and packing it made every export include all
# previous ones — and itself — so the archive grew without bound).
SKIP_TOP_DIRS = {"exports"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
KEY_NAMES = {"xai_key", "xai.key", ".env"}


def _should_skip(rel: Path, include_audio: bool) -> bool:
    parts = set(rel.parts)
    if parts & SKIP_DIR_NAMES:
        return True
    name = rel.name
    if name.endswith((".tmp", ".pyc")):
        return True
    if name in KEY_NAMES:
        return True
    if not include_audio:
        if name.lower().endswith(tuple(AUDIO_SUFFIXES)):
            return True
        if "audio" in rel.parts:
            return True
    return False


def export_project_zip(
    project_dir: Path,
    dest_zip: Path,
    manifest: dict,
    include_audio: bool = True,
    include_xai_log: bool = True,
    xai_csv: Optional[str] = None,
) -> Path:
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    project_dir = project_dir.resolve()
    dest_resolved = dest_zip.resolve()
    tmp_db = None
    try:
        with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            flags = {
                "include_audio": bool(include_audio),
                "include_xai_log": bool(include_xai_log),
            }
            payload = dict(manifest)
            payload["export"] = flags
            zf.writestr(MANIFEST_NAME, json.dumps(payload, ensure_ascii=False, indent=2))
            if include_xai_log and xai_csv:
                zf.writestr("xai_request_log.csv", xai_csv)
            for path in sorted(project_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(project_dir)
                if path.resolve() == dest_resolved or (rel.parts and rel.parts[0] in SKIP_TOP_DIRS):
                    continue
                if _should_skip(rel, include_audio=include_audio):
                    continue
                arc = "/".join(rel.parts)
                if rel.name == "meta.sqlite" and not include_xai_log:
                    tmp_db = _sqlite_without_xai_logs(path)
                    zf.write(tmp_db, arcname=arc)
                else:
                    zf.write(path, arcname=arc)
    finally:
        if tmp_db is not None:
            try:
                tmp_db.unlink()
            except OSError:
                pass
    return dest_zip


def _sqlite_without_xai_logs(src: Path) -> Path:
    dest = Path(tempfile.mkstemp(suffix=".sqlite")[1])
    shutil.copy2(src, dest)
    conn = sqlite3.connect(str(dest))
    try:
        conn.execute("DELETE FROM xai_request_logs")
        conn.commit()
        # Best-effort shrink
        try:
            conn.execute("VACUUM")
        except sqlite3.Error:
            pass
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return dest


def import_project_zip(zip_path: Path, dest_dir: Path) -> dict:
    dest_dir.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError("unsafe path in project archive: %s" % info.filename)
        if MANIFEST_NAME in zf.namelist():
            raw = zf.read(MANIFEST_NAME)
            try:
                manifest = json.loads(raw.decode("utf-8"))
            except ValueError:
                manifest = {}
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.endswith("/") or name == MANIFEST_NAME:
                continue
            # Never extract a key file if one slipped into an old archive.
            if Path(name).name in KEY_NAMES or "secrets" in Path(name).parts:
                continue
            target = dest_dir / Path(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return manifest if isinstance(manifest, dict) else {}
