"""RunPod paid-call tickets (pc-run-fixes-10, SPEC_fixes10 A1) on the generic journal.

One row per ``POST /run`` in ``data/runpod_requests.sqlite`` (WAL). The row is committed
(``submitting``) BEFORE the request goes out; the RunPod job id is stored together with the
``submitted`` status before the first ``/status`` poll; the answer is saved to
``data/runpod_results/<ticket>.json`` (+ ``.wav``) before decoding; nothing is ever re-sent.

Statuses::

    submitting → submitted(remote_id) → in_queue → in_progress → completed → raw_saved → applied
    failed · timed_out · cancelled · cancelling · cancel_failed · submit_unknown · expired ·
    orphaned_applied · rejected (definite HTTP refusal of /run — not charged)

The table doubles as the piece cache index (``dedupe_key`` = hash of what is synthesized): a
finished ticket's raw answer is reused for free, a live one is waited for instead of re-sent.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from localplaytts.compat import utcnow_iso
from localplaytts.paid.journal import claim as _claim

#: the provider still owns these: the poller keeps asking /status (free)
ACTIVE = ("submitted", "in_queue", "in_progress", "cancelling", "cancel_failed")
#: answer saved, not consumed yet (the poller applies it when nobody waits)
SAVED = ("raw_saved",)
#: outcome unknown — counted as «possibly spent» (est_usd) in the job / day limits
UNKNOWN = ("submit_unknown", "expired")
#: finished with a result on disk (piece cache source)
DONE_WITH_AUDIO = ("raw_saved", "applied", "orphaned_applied")
TERMINAL = ("applied", "orphaned_applied", "failed", "timed_out", "cancelled", "rejected", "submit_unknown",
            "expired")

COLUMNS = {
    "id": "TEXT PRIMARY KEY",
    "kind": "TEXT",                 # line | preview | batch | health
    "gen_job_id": "TEXT",           # ledger job (generation job id, preview-YYYYMMDD, adhoc …)
    "project_id": "TEXT",
    "line_id": "TEXT",
    "piece_index": "INTEGER",
    "piece_total": "INTEGER",
    "attempt": "INTEGER DEFAULT 1",
    "endpoint_id": "TEXT",
    "text_sha1": "TEXT",            # sha1 of the text sent
    "line_sha1": "TEXT",            # sha1 of the line text + voice when sent (A5 apply check)
    "dedupe_key": "TEXT",           # piece cache key (text|seed|voice|params)
    "seed": "INTEGER",
    "sample_rate": "INTEGER",
    "status": "TEXT",
    "remote_id": "TEXT",
    "created_at": "TEXT",
    "submitted_at": "TEXT",
    "last_poll_at": "TEXT",
    "completed_at": "TEXT",
    "deadline_ts": "REAL",          # epoch: no answer by then → expired
    "est_usd": "REAL DEFAULT 0",
    "exec_ms": "INTEGER",
    "delay_ms": "INTEGER",
    "cold_start": "INTEGER",
    "server_load_s": "REAL",
    "gpu_s": "REAL",
    "usd": "REAL",
    "usd_source": "TEXT",           # estimate | worker | billing
    "spend_state": "TEXT",          # possible | settled (unknown outcomes)
    "raw_path": "TEXT",
    "take_path": "TEXT",
    "error": "TEXT",
    "poll_errors": "INTEGER DEFAULT 0",
    "meta_json": "TEXT",
}


class _Db:
    """Tiny thread-safe sqlite wrapper with the ``execute → cursor`` contract of journal.claim."""

    def __init__(self, path: Optional[Path]):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path) if self.path else ":memory:", check_same_thread=False,
                                     isolation_level=None, timeout=30)
        self._conn.row_factory = sqlite3.Row
        if self.path:
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass

    def execute(self, sql: str, params: Sequence[Any] = ()):
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass


class RunpodTickets:
    TABLE = "runpod_requests"

    def __init__(self, path: Optional[Path], results_dir: Optional[Path] = None):
        self.db = _Db(path)
        if results_dir:
            self.results_dir = Path(results_dir)
        elif path:
            self.results_dir = Path(path).parent / "runpod_results"
        else:  # in-memory store (unit tests): raw answers still go to disk, in a temp dir
            import tempfile
            self.results_dir = Path(tempfile.mkdtemp(prefix="rp-results-"))
        #: tickets a live generate() thread of THIS process is waiting on (the poller skips them)
        self._owned: Dict[str, int] = {}
        self._own_lock = threading.Lock()
        self._migrate()

    # ----- in-process ownership (inline waiter vs background poller)
    def own(self, tid: str) -> None:
        with self._own_lock:
            self._owned[tid] = self._owned.get(tid, 0) + 1

    def disown(self, tid: str) -> None:
        with self._own_lock:
            n = self._owned.get(tid, 0) - 1
            if n > 0:
                self._owned[tid] = n
            else:
                self._owned.pop(tid, None)

    def owned_by_someone(self, tid: str) -> bool:
        with self._own_lock:
            return tid in self._owned

    def _migrate(self) -> None:
        """Additive + idempotent: create the table, add any missing column."""
        self.db.execute("CREATE TABLE IF NOT EXISTS %s (%s)" % (
            self.TABLE, ", ".join("%s %s" % (k, v) for k, v in COLUMNS.items())))
        have = {r["name"] for r in self.db.fetchall("PRAGMA table_info(%s)" % self.TABLE)}
        for col, decl in COLUMNS.items():
            if col not in have:
                self.db.execute("ALTER TABLE %s ADD COLUMN %s %s" % (self.TABLE, col, decl))
        for idx, cols in (("status", "status"), ("job", "gen_job_id"), ("dedupe", "dedupe_key"), ("line", "line_id")):
            self.db.execute("CREATE INDEX IF NOT EXISTS ix_rp_%s ON %s(%s)" % (idx, self.TABLE, cols))

    # ----- rows
    @staticmethod
    def _row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        out = dict(row)
        try:
            out["meta"] = json.loads(out.pop("meta_json") or "{}")
        except ValueError:
            out["meta"] = {}
        out["cold_start"] = None if out.get("cold_start") is None else bool(out["cold_start"])
        return out

    def create(self, **fields: Any) -> Dict[str, Any]:
        tid = fields.pop("id", None) or uuid.uuid4().hex
        meta = fields.pop("meta", None)
        row = {"id": tid, "status": "submitting", "created_at": utcnow_iso(), "attempt": 1, "poll_errors": 0}
        row.update({k: v for k, v in fields.items() if k in COLUMNS})
        if meta is not None:
            row["meta_json"] = json.dumps(meta, ensure_ascii=False)
        cols = list(row)
        self.db.execute("INSERT INTO %s (%s) VALUES (%s)" % (self.TABLE, ",".join(cols), ",".join("?" for _ in cols)),
                        [row[c] for c in cols])
        return self.get(tid)

    def get(self, tid: str) -> Dict[str, Any]:
        rows = self.db.fetchall("SELECT * FROM %s WHERE id=?" % self.TABLE, (tid,))
        if not rows:
            raise KeyError(tid)
        return self._row(rows[0])  # type: ignore[return-value]

    def update(self, tid: str, **fields: Any) -> Dict[str, Any]:
        meta = fields.pop("meta", None)
        if meta is not None:
            fields["meta_json"] = json.dumps(meta, ensure_ascii=False)
        fields = {k: v for k, v in fields.items() if k in COLUMNS or k == "meta_json"}
        if fields:
            self.db.execute("UPDATE %s SET %s WHERE id=?" % (self.TABLE, ", ".join("%s=?" % k for k in fields)),
                            list(fields.values()) + [tid])
        return self.get(tid)

    def claim(self, tid: str, from_statuses: Iterable[str], to_status: str, **fields: Any) -> bool:
        return _claim(self.db, self.TABLE, tid, tuple(from_statuses), to_status, **fields)

    def bump_poll_error(self, tid: str, error: str) -> None:
        self.db.execute("UPDATE %s SET poll_errors=COALESCE(poll_errors,0)+1, last_poll_at=?, error=? WHERE id=?"
                        % self.TABLE, (utcnow_iso(), error[:300], tid))

    def list(self, statuses: Optional[Iterable[str]] = None, gen_job_id: Optional[str] = None,
             project_id: Optional[str] = None, line_id: Optional[str] = None, kind: Optional[str] = None,
             limit: int = 500) -> List[Dict[str, Any]]:
        where, args = [], []
        if statuses is not None:
            st = list(statuses)
            if not st:
                return []
            where.append("status IN (%s)" % ",".join("?" for _ in st))
            args.extend(st)
        for col, val in (("gen_job_id", gen_job_id), ("project_id", project_id), ("line_id", line_id), ("kind", kind)):
            if val is not None:
                where.append("%s=?" % col)
                args.append(val)
        sql = "SELECT * FROM %s%s ORDER BY created_at DESC LIMIT %d" % (
            self.TABLE, (" WHERE " + " AND ".join(where)) if where else "", int(limit))
        return [self._row(r) for r in self.db.fetchall(sql, args)]  # type: ignore[misc]

    def by_dedupe(self, key: str) -> List[Dict[str, Any]]:
        return [self._row(r) for r in self.db.fetchall(  # type: ignore[misc]
            "SELECT * FROM %s WHERE dedupe_key=? ORDER BY created_at DESC" % self.TABLE, (key,))]

    # ----- money
    def possibly_spent(self, gen_job_id: Optional[str] = None, day_prefix: Optional[str] = None) -> float:
        """Σ est_usd of tickets whose outcome is unknown (submit_unknown / expired, not settled)."""
        where = ["status IN (%s)" % ",".join("?" for _ in UNKNOWN), "COALESCE(spend_state,'possible')='possible'"]
        args: List[Any] = list(UNKNOWN)
        if gen_job_id is not None:
            where.append("gen_job_id=?")
            args.append(gen_job_id)
        if day_prefix:
            where.append("created_at LIKE ?")
            args.append(day_prefix + "%")
        rows = self.db.fetchall("SELECT COALESCE(SUM(est_usd),0) AS s FROM %s WHERE %s" % (self.TABLE, " AND ".join(where)), args)
        return round(float(rows[0]["s"] or 0.0), 6)

    def raw_json_path(self, tid: str) -> Optional[Path]:
        return (self.results_dir / ("%s.json" % tid)) if self.results_dir else None

    def raw_wav_path(self, tid: str) -> Optional[Path]:
        return (self.results_dir / ("%s.wav" % tid)) if self.results_dir else None

    def close(self) -> None:
        self.db.close()
