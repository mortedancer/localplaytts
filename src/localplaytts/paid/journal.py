"""Generic paid-call journal (pc-run-fixes-9; fixes-10 §0) — shared by xAI now, RunPod next.

The rules every paid backend follows (SPEC_fixes10 §0):

1. **Ticket before sending.** A paid call is first a committed row (``status='queued'``); the
   request body goes to ``<ticket dir>/request.json`` (no headers, no key).
2. **Remote id at once.** The provider id (xAI ``request_id``, RunPod job id) is stored in the
   same UPDATE as the status change to ``submitted`` — before the first poll.
3. **Raw result before processing.** The provider's answer is written ``tmp → fsync → rename``
   (:func:`atomic_write_chunks` / :func:`atomic_write_json`) before any decoding / parsing.
4. **Nothing paid is retried automatically.** Only polling (free) repeats; a new attempt is a
   new ticket the user confirms (``attempt + 1``, ``retry_of``). ONE exception (xai-degen-fix,
   2026-11-28): an xAI answer that arrived but is unusable (degenerate / cut off / not JSON /
   missing line ids) is resent exactly once as a new journal row (``auto_retry=1``) within the limits.
5. **Spend recorded on every outcome.** Unknown outcome (``transport_error_unknown``,
   ``expired``) = «possibly spent» at the estimate, counted toward the limits.
6. **Restart loses nothing.** :class:`TicketWorker.resume` picks up every unfinished ticket.

Pieces: :func:`claim` (atomic compare-and-set status transition — double confirm / double
submit protection), :class:`Backoff`, :func:`poll_until` (free polling loop: network errors are
not failures, deadline → expired), :class:`TicketWorker` (one sequential thread per key, e.g. a
project, stoppable, resumable). The storage table is the caller's (xAI: ``xai_request_logs``;
RunPod: ``runpod_requests`` in fixes-10).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterable, Optional, Sequence

log = logging.getLogger("localplaytts.paid")

#: statuses of a ticket that is still alive (the worker owns it)
ACTIVE = ("queued", "sending", "submitted", "waiting", "received")
#: outcome unknown — the provider may have charged; counted as «possibly spent»
UNKNOWN_OUTCOME = ("transport_error_unknown", "expired")


def atomic_write_chunks(path: Path, chunks: Iterable[bytes]) -> int:
    """``path.tmp.<unique>`` → fsync → rename → fsync(dir). Returns the byte count.

    The tmp name is unique so two writers of the same path (API + poller, or two
    app instances during a restart test) cannot steal each other's ``.tmp``.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("%s.tmp.%s" % (path.name, uuid.uuid4().hex[:12]))
    n = 0
    try:
        with open(tmp, "wb") as fh:
            for chunk in chunks:
                if chunk:
                    fh.write(chunk)
                    n += len(chunk)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    try:
        dfd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return n


def atomic_write_json(path: Path, payload: Any) -> int:
    data = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return atomic_write_chunks(path, [bytes(data)])


def claim(db: Any, table: str, row_id: str, from_statuses: Sequence[str], to_status: str, **fields: Any) -> bool:
    """Atomic ``UPDATE … SET status=? WHERE id=? AND status IN (…)``; True if this caller won.

    Two concurrent confirms / submits of the same ticket: exactly one gets True.
    """
    sets = ["status=?"]
    values: list = [to_status]
    for key, value in fields.items():
        if isinstance(value, bool):
            value = 1 if value else 0
        elif isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        sets.append("%s=?" % key)
        values.append(value)
    values.append(row_id)
    values.extend(from_statuses)
    cur = db.execute(
        "UPDATE %s SET %s WHERE id=? AND status IN (%s)" % (table, ", ".join(sets), ",".join("?" for _ in from_statuses)),
        values,
    )
    return bool(cur.rowcount)


class Backoff:
    """2 s → ×1.5 → max 30 s (xAI); RunPod uses 2 → 15."""

    def __init__(self, first: float = 0.0, initial: float = 2.0, maximum: float = 30.0, factor: float = 1.5):
        self.next = float(first)
        self.initial = float(initial)
        self.maximum = float(maximum)
        self.factor = float(factor)

    def __call__(self) -> float:
        delay = self.next
        self.next = self.initial if self.next <= 0 else min(self.maximum, self.next * self.factor)
        return delay


def poll_until(poll: Callable[[], Optional[str]], *, stop: threading.Event, backoff: Backoff,
               deadline_passed: Callable[[], bool], on_network_error: Callable[[BaseException], None],
               network_errors: tuple = (OSError,)) -> str:
    """Free polling loop. ``poll()`` returns a final outcome string or None (= not yet).

    A network error is NOT a failure (``on_network_error`` records it, polling goes on);
    returns ``'expired'`` when the deadline passes, ``'stopped'`` when ``stop`` is set.
    """
    while True:
        if stop.wait(backoff()):
            return "stopped"
        if deadline_passed():
            return "expired"
        try:
            outcome = poll()
        except network_errors as exc:  # noqa: PERF203
            on_network_error(exc)
            continue
        except Exception as exc:  # httpx errors etc. — still only a failed poll
            if exc.__class__.__module__.startswith("httpx") or isinstance(exc, (ConnectionError, TimeoutError)):
                on_network_error(exc)
                continue
            raise
        if outcome:
            return outcome


class TicketWorker:
    """One sequential worker thread per key (e.g. a project): a single paid call at a time.

    ``enqueue(key, ticket_id)`` starts the thread on demand; it exits when its queue is empty.
    ``stop()`` sets the shared event (the poll loop returns 'stopped' without touching the
    ticket — a later :meth:`resume` / a new process continues it).
    """

    def __init__(self, process: Callable[[str, str, threading.Event], None], name: str = "paid"):
        self.process = process
        self.name = name
        self.stop_event = threading.Event()
        self._lock = threading.Lock()
        self._queues: Dict[str, Deque[str]] = {}
        self._threads: Dict[str, threading.Thread] = {}
        self._current: Dict[str, Optional[str]] = {}

    def enqueue(self, key: str, ticket_id: str) -> None:
        if self.stop_event.is_set():
            return
        with self._lock:
            q = self._queues.setdefault(key, deque())
            if ticket_id not in q and self._current.get(key) != ticket_id:
                q.append(ticket_id)
            th = self._threads.get(key)
            if th is None or not th.is_alive():
                th = threading.Thread(target=self._run, args=(key,), name="%s-%s" % (self.name, key[:8]), daemon=True)
                self._threads[key] = th
                th.start()

    def busy(self, key: str, ticket_id: str) -> bool:
        with self._lock:
            return self._current.get(key) == ticket_id or ticket_id in self._queues.get(key, ())

    def _run(self, key: str) -> None:
        while not self.stop_event.is_set():
            with self._lock:
                q = self._queues.get(key)
                if not q:
                    self._threads.pop(key, None)
                    self._current.pop(key, None)
                    return
                tid = q.popleft()
                self._current[key] = tid
            try:
                self.process(key, tid, self.stop_event)
            except Exception:  # noqa: BLE001 — never kill the worker; the ticket stays resumable
                log.exception("paid ticket %s failed in the worker", tid)
            finally:
                with self._lock:
                    self._current[key] = None

    def stop(self, timeout: float = 5.0) -> None:
        self.stop_event.set()
        with self._lock:
            threads = list(self._threads.values())
        for th in threads:
            if th is not threading.current_thread():
                th.join(timeout)

    def idle(self) -> bool:
        with self._lock:
            return not any(th.is_alive() for th in self._threads.values())
