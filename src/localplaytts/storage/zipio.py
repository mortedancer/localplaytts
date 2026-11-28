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
KEY_NAMES = {"xai_key", "xai.key", ".env", "runpod_key", "runpod.key", "runpod_key.txt"}
# Raw SQLite side files: a live database is packed as a consistent snapshot (backup API) instead.
SQLITE_SIDE_SUFFIXES = ("-wal", "-shm", "-journal")
SQLITE_SUFFIXES = (".sqlite", ".sqlite3", ".db")


def is_secret_name(name: str) -> bool:
    low = name.lower()
    return (
        low in KEY_NAMES
        or low.startswith(".env")
        or low.endswith((".key", ".pem"))
        or "secret" in low
        or (low.startswith(("runpod_key", "xai_key")))
    )


def _should_skip(rel: Path, include_audio: bool) -> bool:
    parts = set(rel.parts)
    if parts & SKIP_DIR_NAMES:
        return True
    name = rel.name
    if name.endswith((".tmp", ".pyc")):
        return True
    if is_secret_name(name):
        return True
    if name.endswith(SQLITE_SIDE_SUFFIXES):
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
    extra_files: Optional[dict] = None,
    extra_text: Optional[dict] = None,
) -> Path:
    """extra_files / extra_text: {arcname: Path | str} added as is (D3: the tempo mix and
    tempo timecodes under exports/tempo/)."""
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
            for arc, text in (extra_text or {}).items():
                zf.writestr(arc, text)
            for arc, src in (extra_files or {}).items():
                if Path(src).is_file():
                    zf.write(src, arcname=arc)
            for path in sorted(project_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(project_dir)
                if path.resolve() == dest_resolved or (rel.parts and rel.parts[0] in SKIP_TOP_DIRS):
                    continue
                if _should_skip(rel, include_audio=include_audio):
                    continue
                arc = "/".join(rel.parts)
                if rel.name.endswith(SQLITE_SUFFIXES):
                    snap = sqlite_snapshot(path)
                    if snap is None:
                        zf.write(path, arcname=arc)
                        continue
                    try:
                        if rel.name == "meta.sqlite" and not include_xai_log:
                            _strip_xai_logs(snap)
                        zf.write(snap, arcname=arc)
                    finally:
                        try:
                            snap.unlink()
                        except OSError:
                            pass
                else:
                    zf.write(path, arcname=arc)
    finally:
        if tmp_db is not None:
            try:
                tmp_db.unlink()
            except OSError:
                pass
    return dest_zip


def sqlite_snapshot(src: Path) -> Optional[Path]:
    """A consistent copy of a (possibly live, WAL-mode) database via the SQLite backup API.

    The copy includes committed data still in the -wal file. It is a single self-contained file
    (journal_mode DELETE), so no -wal/-shm is needed. Returns None when src is not a SQLite db.
    """
    fd, name = tempfile.mkstemp(suffix=".sqlite")
    import os
    os.close(fd)
    dest = Path(name)
    try:
        src_conn = sqlite3.connect("file:%s?mode=ro" % src.as_posix(), uri=True, timeout=10)
        try:
            dst_conn = sqlite3.connect(str(dest))
            try:
                src_conn.backup(dst_conn)
                dst_conn.execute("PRAGMA journal_mode=DELETE")
                dst_conn.commit()
            finally:
                dst_conn.close()
        finally:
            src_conn.close()
    except sqlite3.Error:
        try:
            dest.unlink()
        except OSError:
            pass
        return None
    return dest


def _strip_xai_logs(dest: Path) -> None:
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


def _sqlite_without_xai_logs(src: Path) -> Path:
    dest = sqlite_snapshot(src)
    if dest is None:
        dest = Path(tempfile.mkstemp(suffix=".sqlite")[1])
        shutil.copy2(src, dest)
    _strip_xai_logs(dest)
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
            base = Path(name).name
            if is_secret_name(base) or "secrets" in Path(name).parts or base.endswith(SQLITE_SIDE_SUFFIXES):
                continue
            target = dest_dir / Path(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return manifest if isinstance(manifest, dict) else {}
