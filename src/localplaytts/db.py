from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

# ---------------------------------------------------------------------------
# Official spec §5 entities use these column names exactly:
#   Project, Scene, Character, Line, Track, Mix, XAIRequestLog
# Extra tables (acts, markup_versions, generation_jobs, tts_cache) are
# additions needed for history, jobs, cache and optional act grouping.
# SQLite reserved word "order" is always quoted.
# ---------------------------------------------------------------------------

APP_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  settings TEXT NOT NULL DEFAULT '{}',
  xai_token_usage_total INTEGER NOT NULL DEFAULT 0,
  xai_cost_total REAL NOT NULL DEFAULT 0,
  -- addition: soft-delete and mtime
  updated_at TEXT,
  deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS xai_daily_usage (
  -- addition: daily spend rollup for limits
  day TEXT PRIMARY KEY,
  tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0
);
"""

PROJECT_SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  settings TEXT NOT NULL DEFAULT '{}',
  xai_token_usage_total INTEGER NOT NULL DEFAULT 0,
  xai_cost_total REAL NOT NULL DEFAULT 0,
  -- additions:
  updated_at TEXT,
  session_token_usage INTEGER NOT NULL DEFAULT 0,
  session_cost_usd REAL NOT NULL DEFAULT 0
);

-- addition: optional act grouping above Scene
CREATE TABLE IF NOT EXISTS acts (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  title TEXT NOT NULL,
  "order" INTEGER NOT NULL,
  heading_raw TEXT
);

CREATE TABLE IF NOT EXISTS scenes (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  title TEXT NOT NULL,
  "order" INTEGER NOT NULL,
  -- additions:
  act_id TEXT,
  heading_raw TEXT,
  FOREIGN KEY (act_id) REFERENCES acts(id)
);

CREATE TABLE IF NOT EXISTS characters (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT NOT NULL,
  voice_profile TEXT NOT NULL DEFAULT '{}',
  default_instruct TEXT,
  -- additions:
  aliases TEXT NOT NULL DEFAULT '[]',
  color TEXT,
  "order" INTEGER NOT NULL DEFAULT 0,
  avatar_path TEXT
);

CREATE TABLE IF NOT EXISTS lines (
  id TEXT PRIMARY KEY,
  scene_id TEXT NOT NULL,
  character_id TEXT,
  original_text TEXT NOT NULL,
  marked_text TEXT NOT NULL,
  params TEXT NOT NULL DEFAULT '{}',
  audio_path TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  seed INTEGER,
  markup_source TEXT NOT NULL DEFAULT 'manual',
  -- additions:
  project_id TEXT,
  line_type TEXT NOT NULL DEFAULT 'dialogue',
  "order" INTEGER NOT NULL,
  created_at TEXT,
  updated_at TEXT,
  tts_plan TEXT,
  FOREIGN KEY (scene_id) REFERENCES scenes(id),
  FOREIGN KEY (character_id) REFERENCES characters(id)
);

CREATE TABLE IF NOT EXISTS tracks (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  type TEXT NOT NULL,
  audio_path TEXT,
  volume REAL NOT NULL DEFAULT 1.0,
  pan REAL NOT NULL DEFAULT 0.0,
  start_time REAL NOT NULL DEFAULT 0,
  -- additions (spec: «start_time, etc.»):
  name TEXT,
  character_id TEXT,
  end_time REAL,
  fade_in REAL NOT NULL DEFAULT 0,
  fade_out REAL NOT NULL DEFAULT 0,
  "order" INTEGER NOT NULL DEFAULT 0,
  -- additions:
  muted INTEGER NOT NULL DEFAULT 0,
  solo INTEGER NOT NULL DEFAULT 0,
  color TEXT
);

CREATE TABLE IF NOT EXISTS mixes (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  name TEXT,
  settings TEXT NOT NULL DEFAULT '{}',
  output_path TEXT,
  created_at TEXT,
  updated_at TEXT,
  -- official Mix fields (stage 2):
  master_volume REAL NOT NULL DEFAULT 1.0,
  normalize_lufs REAL NOT NULL DEFAULT -16,
  sample_rate INTEGER NOT NULL DEFAULT 24000,
  format TEXT NOT NULL DEFAULT 'wav',
  ducking INTEGER NOT NULL DEFAULT 0,
  ducking_db REAL NOT NULL DEFAULT -9
);

CREATE TABLE IF NOT EXISTS xai_request_logs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  mode TEXT NOT NULL,
  prompt_tokens INTEGER,
  completion_tokens INTEGER,
  estimated_cost REAL,
  actual_cost REAL,
  status TEXT NOT NULL,
  -- additions: estimate details, confirmation, cache, diff payload
  chars INTEGER,
  est_tokens_in INTEGER,
  est_tokens_out INTEGER,
  total_tokens INTEGER,
  model TEXT,
  confirmed INTEGER NOT NULL DEFAULT 0,
  confirmed_at TEXT,
  requires_confirmation INTEGER NOT NULL DEFAULT 0,
  confirmation_threshold REAL,
  text_leaves_machine INTEGER NOT NULL DEFAULT 1,
  cache_hit INTEGER NOT NULL DEFAULT 0,
  input_hash TEXT,
  selection TEXT,
  warning TEXT,
  result TEXT,
  error TEXT,
  completed_at TEXT
);

-- addition: markup history per line
CREATE TABLE IF NOT EXISTS markup_versions (
  id TEXT PRIMARY KEY,
  line_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  source TEXT NOT NULL,
  marked_text TEXT NOT NULL,
  ast_json TEXT,
  xai_request_id TEXT,
  created_at TEXT NOT NULL,
  accepted INTEGER NOT NULL DEFAULT 1,
  FOREIGN KEY (line_id) REFERENCES lines(id)
);

-- addition: generation queue
CREATE TABLE IF NOT EXISTS generation_jobs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  target_ids TEXT NOT NULL,
  status TEXT NOT NULL,
  progress REAL NOT NULL DEFAULT 0,
  message TEXT,
  error TEXT,
  cache_hits INTEGER NOT NULL DEFAULT 0,
  produced_clip_ids TEXT NOT NULL DEFAULT '[]',
  force INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0
);

-- addition: TTS cache / previous takes (Line.audio_path remains the current file)
CREATE TABLE IF NOT EXISTS tts_cache (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  line_id TEXT,
  job_id TEXT,
  cache_key TEXT NOT NULL UNIQUE,
  rel_path TEXT NOT NULL,
  duration_ms INTEGER NOT NULL,
  sample_rate INTEGER NOT NULL,
  params TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- addition: movable clips on a track (timeline)
CREATE TABLE IF NOT EXISTS track_clips (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  track_id TEXT NOT NULL,
  name TEXT,
  start_time REAL NOT NULL DEFAULT 0,
  duration REAL,
  volume REAL NOT NULL DEFAULT 1.0,
  pan REAL NOT NULL DEFAULT 0.0,
  fade_in_ms INTEGER NOT NULL DEFAULT 0,
  fade_out_ms INTEGER NOT NULL DEFAULT 0,
  line_id TEXT,
  audio_path TEXT,
  color TEXT,
  "order" INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY (track_id) REFERENCES tracks(id)
);

CREATE INDEX IF NOT EXISTS idx_scenes_order ON scenes("order");
CREATE INDEX IF NOT EXISTS idx_lines_scene ON lines(scene_id, "order");
CREATE INDEX IF NOT EXISTS idx_markup_line ON markup_versions(line_id, version);
CREATE INDEX IF NOT EXISTS idx_xai_ts ON xai_request_logs(timestamp);
CREATE INDEX IF NOT EXISTS idx_cache_key ON tts_cache(cache_key);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def exec_script(conn: sqlite3.Connection, script: str) -> None:
    conn.executescript(script)
    conn.commit()


def init_app_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    exec_script(conn, APP_SCHEMA)
    row = conn.execute("SELECT value FROM app_meta WHERE key='schema_version'").fetchone()
    if row is None:
        conn.execute("INSERT INTO app_meta(key, value) VALUES ('schema_version', '1')")
        conn.commit()
    return conn


def _existing_columns(conn: sqlite3.Connection, table: str) -> set:
    rows = conn.execute("PRAGMA table_info(%s)" % table).fetchall()
    return {r[1] for r in rows}


def add_column_if_missing(conn: sqlite3.Connection, table: str, name: str, decl: str) -> None:
    if name not in _existing_columns(conn, table):
        conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))


def migrate_project_db(conn: sqlite3.Connection) -> None:
    """Additive migrations for already-created project databases."""
    exec_script(conn, PROJECT_SCHEMA)
    for name, decl in (
        ("master_volume", "REAL NOT NULL DEFAULT 1.0"),
        ("normalize_lufs", "REAL NOT NULL DEFAULT -16"),
        ("sample_rate", "INTEGER NOT NULL DEFAULT 24000"),
        ("format", "TEXT NOT NULL DEFAULT 'wav'"),
        ("ducking", "INTEGER NOT NULL DEFAULT 0"),
        ("ducking_db", "REAL NOT NULL DEFAULT -9"),
    ):
        add_column_if_missing(conn, "mixes", name, decl)
    for name, decl in (
        ("muted", "INTEGER NOT NULL DEFAULT 0"),
        ("solo", "INTEGER NOT NULL DEFAULT 0"),
        ("color", "TEXT"),
    ):
        add_column_if_missing(conn, "tracks", name, decl)
    # pc-run-fixes-6 (do_utra #6): which lines of a job failed (job status «partial»)
    add_column_if_missing(conn, "generation_jobs", "failed_lines", "TEXT NOT NULL DEFAULT '[]'")
    # pc-run-fixes-8: per-line state of a job (queue / Runpod queue / synth / check / ready / bad /
    # error / not sent) and the limit stop (X of N, $ spent, the rest and its estimate)
    add_column_if_missing(conn, "generation_jobs", "line_states", "TEXT NOT NULL DEFAULT '{}'")
    add_column_if_missing(conn, "generation_jobs", "limit_info", "TEXT NOT NULL DEFAULT '{}'")
    # pc-run-fixes-7 (D3): export tempo per scene / line (NULL = inherit; project level is in settings)
    add_column_if_missing(conn, "scenes", "tempo", "REAL")
    add_column_if_missing(conn, "lines", "tempo", "REAL")
    # voice avatars: a role may have its own uploaded image (overrides the voice avatar)
    add_column_if_missing(conn, "characters", "avatar_path", "TEXT")
    # pc-run-fixes-7: clip mute (timeline bulk actions) and clip meta JSON (SFX cues: anchor to a
    # line, placeholder, loop, ducking, credits/license)
    add_column_if_missing(conn, "track_clips", "muted", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "track_clips", "meta", "TEXT NOT NULL DEFAULT '{}'")
    # pc-run-fixes-9: every xAI call is a persisted ticket (deferred request id, raw response on
    # disk, chunks of a long scene, user-initiated attempts only)
    for name, decl in (
        ("sent_at", "TEXT"),
        ("last_poll_at", "TEXT"),
        ("xai_request_id", "TEXT"),
        ("transport", "TEXT"),
        ("chunk_index", "INTEGER"),
        ("chunk_total", "INTEGER"),
        ("parent_ticket_id", "TEXT"),
        ("raw_path", "TEXT"),
        ("request_path", "TEXT"),
        ("usage_json", "TEXT"),
        ("attempt", "INTEGER NOT NULL DEFAULT 1"),
        ("retry_of", "TEXT"),
        ("poll_count", "INTEGER NOT NULL DEFAULT 0"),
        ("est_wait_s", "REAL"),
        ("kind", "TEXT"),
        # fixes-10 J1: spend of a ticket with an unknown outcome — 'possible' (counts toward the
        # limits at the estimate), 'settled' (the user checked console.x.ai), NULL = known usage
        ("spend_state", "TEXT"),
        ("settled_at", "TEXT"),
        # xai-degen-fix: 1 = this ticket is THE one automatic retry of a failed_parse part
        ("auto_retry", "INTEGER NOT NULL DEFAULT 0"),
    ):
        add_column_if_missing(conn, "xai_request_logs", name, decl)
    conn.commit()


def init_project_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    exec_script(conn, PROJECT_SCHEMA)
    migrate_project_db(conn)
    return conn


class LockedDb:
    """Thread-safe thin wrapper around a sqlite3 connection."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._lock = threading.RLock()

    @contextmanager
    def lock(self):
        with self._lock:
            yield self.conn

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def executescript(self, script: str) -> None:
        with self._lock:
            self.conn.executescript(script)
            self.conn.commit()

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        with self._lock:
            return list(self.conn.execute(sql, params).fetchall())

    def close(self) -> None:
        with self._lock:
            self.conn.close()


def row_to_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


def rows_to_dicts(rows: Sequence[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [{k: r[k] for k in r.keys()} for r in rows]
