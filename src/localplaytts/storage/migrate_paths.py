"""Idempotent startup migration of stored media paths (pc-run-fixes #1).

Before this fix the reference upload stored ``audio/reference/<id>.wav`` and the
TTS queue opened it relative to the process cwd. Some installs also have
workaround paths relative to the repo (``data\\smoke\\x.wav``). This pass rewrites
every character's ``voice_profile.reference_audio_path`` / ``reference_audio``
into the canonical form (see ``paths.store_media_path``):

* already canonical (project-relative posix, file present) -> unchanged;
* backslashes in a relative path -> forward slashes;
* absolute path inside the project folder -> project-relative;
* relative path that only exists relative to the process cwd (old workaround)
  -> absolute path of that file.

Only JSON values inside existing columns change; the schema is untouched.
A second run changes nothing.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from localplaytts.paths import REFERENCE_KEYS, _looks_absolute, normalize_rel, safe_relpath


def canonical_reference(layout, project_id: str, raw: Any, cwd: Optional[Path] = None) -> Optional[str]:
    """Return the canonical stored value for raw, or None if it should stay as is."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    project_dir = layout.project_dir(project_id)
    if _looks_absolute(s):
        p = Path(s)
        rel = safe_relpath(project_dir, p) if p.exists() else None
        if rel is not None:
            return rel.as_posix()
        return None
    rel = normalize_rel(s)
    if (project_dir / rel).exists():
        return rel if rel != s else None
    if (layout.root / rel).exists():
        return str((layout.root / rel).resolve())
    base = Path(cwd) if cwd is not None else Path(os.getcwd())
    legacy = base / rel
    if legacy.exists():
        return str(legacy.resolve())
    # File missing everywhere: still normalize the separators.
    return rel if rel != s else None


def migrate_media_paths(store, cwd: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Rewrite reference paths for all projects. Returns the list of changes."""
    changes: List[Dict[str, Any]] = []
    layout = store.layout
    try:
        projects = store.list_projects(include_deleted=True)
    except Exception:
        return changes
    for proj in projects:
        pid = proj.get("id")
        if not pid:
            continue
        try:
            characters = store.list_characters(pid)
        except Exception:
            continue
        for ch in characters:
            vp = dict(ch.get("voice_profile") or {})
            dirty = False
            for key in REFERENCE_KEYS:
                new = canonical_reference(layout, pid, vp.get(key), cwd=cwd)
                if new is not None and new != vp.get(key):
                    changes.append({"project_id": pid, "character_id": ch["id"], "key": key, "old": vp.get(key), "new": new})
                    vp[key] = new
                    dirty = True
            if dirty:
                try:
                    store.update_character(pid, ch["id"], {"voice_profile": vp})
                except Exception:
                    pass
    return changes
