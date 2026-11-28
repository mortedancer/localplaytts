from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def default_data_dir() -> Path:
    raw = os.environ.get("LOCALPLAYTTS_DATA_DIR")
    if raw:
        return Path(raw).expanduser()
    return Path.cwd() / "data"


class DataLayout:
    """Filesystem layout for the app and one project folder.

    Paths are pathlib.Path throughout so the same code works on Windows and Linux.
    """

    def __init__(self, root: Path):
        self.root = Path(root)

    @property
    def app_db(self) -> Path:
        return self.root / "app.sqlite"

    @property
    def settings_path(self) -> Path:
        return self.root / "settings.json"

    @property
    def secrets_dir(self) -> Path:
        return self.root / "secrets"

    @property
    def xai_key_path(self) -> Path:
        return self.secrets_dir / "xai_key"

    @property
    def runpod_key_path(self) -> Path:
        return self.secrets_dir / "runpod_key"

    @property
    def runpod_spend_path(self) -> Path:
        return self.root / "runpod_spend.json"

    # ----- pc-run-fixes-10: RunPod paid-call tickets (SPEC_fixes10 A/D/E)
    @property
    def runpod_requests_db(self) -> Path:
        return self.root / "runpod_requests.sqlite"

    @property
    def runpod_results_dir(self) -> Path:
        return self.root / "runpod_results"

    @property
    def runpod_endpoint_path(self) -> Path:
        return self.root / "runpod_endpoint.json"

    @property
    def runpod_billing_path(self) -> Path:
        return self.root / "runpod_billing.json"

    @property
    def queue_journal_path(self) -> Path:
        return self.root / "var" / "queue_journal.jsonl"

    @property
    def projects_dir(self) -> Path:
        return self.root / "projects"

    def project_dir(self, project_id: str) -> Path:
        return self.projects_dir / project_id

    def project_db(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "meta.sqlite"

    def project_audio(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "audio" / "clips"

    def project_mixes(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "audio" / "mixes"

    def project_cache(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "cache" / "tts"

    def project_originals(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "originals"

    def project_exports(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "exports"

    def project_voices(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "voices"

    def ensure_root(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.secrets_dir.mkdir(parents=True, exist_ok=True)

    def ensure_project(self, project_id: str) -> Path:
        d = self.project_dir(project_id)
        for sub in (
            d,
            self.project_audio(project_id),
            self.project_mixes(project_id),
            self.project_cache(project_id),
            self.project_originals(project_id),
            self.project_exports(project_id),
            self.project_voices(project_id),
        ):
            sub.mkdir(parents=True, exist_ok=True)
        return d


def safe_relpath(root: Path, maybe: Path) -> Optional[Path]:
    """Return the relative path if maybe stays inside root, else None."""
    try:
        resolved = maybe.resolve()
        root_res = root.resolve()
        rel = resolved.relative_to(root_res)
        return rel
    except (OSError, ValueError):
        return None


# --- stored media paths (pc-run-fixes #1) ---------------------------------
#
# Media paths in the DB (voice_profile.reference_audio_path, line/clip audio_path)
# are stored RELATIVE TO THE PROJECT FOLDER with forward slashes
# ("audio/reference/<id>.wav"), or absolute when the file lives outside the
# project. They must never be opened relative to the process cwd: the API on the
# PC is started from the repo root, the data dir is elsewhere.

REFERENCE_KEYS = ("reference_audio_path", "reference_audio")


def _looks_absolute(raw: str) -> bool:
    if not raw:
        return False
    if Path(raw).is_absolute():
        return True
    # Windows drive / UNC path seen from any OS: "C:\\x", "C:/x", "\\\\host\\share".
    return bool(len(raw) > 2 and raw[1] == ":" and raw[2] in "\\/") or raw.startswith("\\\\")


def normalize_rel(raw: str) -> str:
    """Forward slashes, no leading ./ — the canonical stored form of a relative path."""
    out = str(raw).strip().replace("\\", "/")
    while out.startswith("./"):
        out = out[2:]
    return out


def resolve_media_path(layout: "DataLayout", project_id: str, raw: Optional[str]) -> Optional[Path]:
    """Absolute path for a stored media path, independent of the process cwd.

    * absolute -> as is;
    * relative -> <data>/projects/<id>/<rel> (canonical), else <data>/<rel> if that exists.
    Returns the canonical project path even when the file is missing, so callers
    can report a readable error with the full path.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if _looks_absolute(s):
        return Path(s)
    rel = normalize_rel(s)
    project_path = layout.project_dir(project_id) / rel
    if project_path.exists():
        return project_path
    root_path = layout.root / rel
    if root_path.exists():
        return root_path
    return project_path


def store_media_path(layout: "DataLayout", project_id: str, path: Path) -> str:
    """Canonical stored form: project-relative posix path if inside the project, else absolute."""
    p = Path(path)
    rel = safe_relpath(layout.project_dir(project_id), p)
    if rel is not None:
        return rel.as_posix()
    try:
        return str(p.resolve())
    except OSError:
        return str(p)


def resolve_voice_reference(layout: "DataLayout", project_id: str, voice: Optional[dict]) -> Optional[Path]:
    voice = voice or {}
    for key in REFERENCE_KEYS:
        raw = voice.get(key)
        if raw:
            return resolve_media_path(layout, project_id, raw)
    return None
