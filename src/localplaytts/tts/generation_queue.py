from __future__ import annotations

import asyncio
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from localplaytts.audio.wavutil import duration_ms, read_pcm16_mono, silence, write_pcm16_mono
from localplaytts.compat import utcnow_iso
from localplaytts.markup.syntax import plan_tts
from localplaytts.tts.textprep import is_speakable, prepare_tts_text, strip_spoken_remarks
from localplaytts.storage.repo import AppStore
from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts.qwen import CUDAOOMError, OOM_HINT, QwenNotAvailable, is_cuda_oom
from localplaytts.tts.cache import key_for_line
from localplaytts.tts.mock import MockTTS, append_silence
from localplaytts.tts.qwen import QwenTTS, SIZE_TO_ID
from localplaytts.tts.vram import recommend_model
from localplaytts.tts import short_lines
from localplaytts.tts.fish_voices import fish_description, is_fish_voice, routes_to_fish, with_voice_tag
from localplaytts.tts.validate import revoice_seed, retry_seed, setting as validate_setting, validate_utterance
from localplaytts.tts.fish_markup import to_drama3
from localplaytts.tts.runpod_fish import (RunpodFatalError, RunpodFishError, RunpodSpendLimitError, build_runpod_backend,
                                         set_state_hook)
import hashlib
import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait



GENERATE_SCOPES = ("line", "scene", "character", "project")

class SynthesisQualityError(RuntimeError):
    """The model kept returning audio that does not fit the text (pc-run-fixes #3b)."""

    def __init__(self, message: str, attempts: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.attempts = list(attempts or [])


def readable_error(exc: BaseException) -> str:
    """One readable Russian line for the UI instead of a raw torch trace (pc-run-fixes-2 #1)."""
    raw = str(exc).strip()
    first = raw.splitlines()[0].strip() if raw else ""
    if len(first) > 240:
        first = first[:239] + "…"
    if isinstance(exc, QwenNotAvailable):
        return first or "Qwen is unavailable"
    if isinstance(exc, FileNotFoundError):
        return "File not found: %s" % (getattr(exc, "filename", None) or first)
    hint = ""
    low = raw.lower()
    if "deterministic" in low or "_unsafe_index" in low:
        hint = " Turn off “torch deterministic mode” in Settings → General → Qwen synthesis."
    return "Synthesis error (%s): %s.%s The other lines were synthesized." % (
        type(exc).__name__, first.rstrip(".") or "no text", hint)


def lora_enabled(settings: Dict[str, Any]) -> bool:
    """pc-run-fixes #3a: Stress LoRA on/off switch (path stays saved when off)."""
    return settings.get("qwen_stress_lora_enabled", True) not in (False, 0, "0", "false", "no")


def build_backend(settings: Dict[str, Any], layout: Any = None, key_provider: Any = None,
                  runpod_tickets: Any = None) -> TTSBackend:
    kind = (settings.get("tts_backend") or "mock").lower()
    if kind == "runpod_fish":
        # runpod-fish: paid remote GPU; key from data/secrets/runpod_key (never in settings).
        return build_runpod_backend(settings, layout=layout, key_provider=key_provider, tickets=runpod_tickets)
    if kind == "qwen":
        return QwenTTS(
            model_size=settings.get("qwen_model_size") or "1.7B",
            model_id=settings.get("qwen_model_id") or "",
            stress_lora_path=(settings.get("qwen_stress_lora_path") or "") if lora_enabled(settings) else "",
            attn_implementation=settings.get("qwen_attn_implementation") or "auto",
            fast_code_predictor=bool(settings.get("qwen_fast_code_predictor", False)),
            talker_graph=bool(settings.get("qwen_talker_graph", False)),
            deterministic=bool(settings.get("qwen_deterministic", False)),
            model_paths={
                "custom_voice": settings.get("qwen_customvoice_path") or "",
                "base": settings.get("qwen_base_path") or "",
                "voice_design": settings.get("qwen_voicedesign_path") or "",
            },
        )
    return MockTTS(sample_rate=int(settings.get("sample_rate") or 24000))



def _ref_audio(voice, layout=None, project_id=None):
    """Reference audio as an absolute path (pc-run-fixes #1).

    Stored paths are project-relative («audio/reference/<id>.wav»); they are
    resolved against the data dir, never against the process cwd.
    """
    from localplaytts.paths import resolve_voice_reference

    raw = (voice or {}).get("reference_audio_path") or (voice or {}).get("reference_audio")
    if not raw:
        return None
    if layout is not None and project_id:
        return resolve_voice_reference(layout, project_id, voice)
    return Path(str(raw))


def _voice_with_resolved_ref(voice, ref):
    """Copy of the voice profile whose reference path is absolute (for backends that read it)."""
    if ref is None:
        return voice
    out = dict(voice or {})
    out["reference_audio_path"] = str(ref)
    if "reference_audio" in out:
        out["reference_audio"] = str(ref)
    return out


def _param_rate(params, voice):
    """Line params win; UI 'speed' is an alias for TTS rate."""
    for src in (params or {}, voice or {}):
        if src.get("rate") is not None:
            return src.get("rate")
        if src.get("speed") is not None:
            return src.get("speed")
    return None


# pc-run-fixes-8: per-line states shown in the editor and “Queue” (jobs.line_states)
def _file_sha1(path: Any) -> str:
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest() if path else ""
    except OSError:
        return ""


def _piece_key(base: str, seed: Any) -> str:
    """B3: cache key of one Fish piece = what is synthesized (text, voice, params) + the seed."""
    return hashlib.sha1(("%s|seed=%s" % (base, seed)).encode("utf-8")).hexdigest()


LINE_STATES = ("queued", "runpod_queue", "synth", "check", "ready", "bad", "error", "not_sent", "skipped")


class GenerationQueue:
    """Single-worker asyncio queue (concurrent TTS would spike VRAM).

    Paid runpod_fish lines are submitted with a prefetch of N /run jobs per worker (default
    N=4, setting runpod_fish_prefetch) so Runpod's queue keeps the worker busy (one cold start
    per job, not per line). The quality check (ASR, serialized by a lock) runs as results
    arrive and does not hold a submit slot. Local backends stay strictly one line at a time.
    runpod_fish_window > 0 keeps the older “thread window” behaviour (used by tests).
    """

    # thread-local per-line scratch (lines of one job may run in parallel threads)
    @property
    def _line_backend(self):
        return getattr(self._tl, "line_backend", None)

    @_line_backend.setter
    def _line_backend(self, value) -> None:
        self._tl.line_backend = value

    @property
    def _short_fix(self):
        return getattr(self._tl, "short_fix", None)

    @_short_fix.setter
    def _short_fix(self, value) -> None:
        self._tl.short_fix = value

    def __init__(self, store: AppStore, backend: TTSBackend, settings: Dict[str, Any]):
        self.store = store
        self.backend = backend
        # pc-run-fixes-6 (voices library B): characters with a Fish voice (description + seed)
        # are generated through runpod_fish even when the main backend is Qwen/mock.  The app
        # sets a provider returning a configured RunpodFishTTS (shared spend ledger).
        self.fish_backend_provider = None
        self._tl = threading.local()
        self._fish_lock = threading.RLock()
        self._asr_lock = threading.Lock()
        self._states_lock = threading.Lock()
        self._fish_job = None  # (backend, job_id) once a Fish line ran in the current job
        self._line_backend = None
        self.settings = settings
        self._queue: "asyncio.Queue[Optional[Dict[str, Any]]]" = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self._lock = threading.Lock()
        self._paused = False
        self._resume_event: Optional[asyncio.Event] = None
        self._active_job_id: Optional[str] = None
        self._logs: List[Dict[str, Any]] = []
        # pc-run-fixes-5 #4: lines in a row per character that came out as silence
        self._silent_streak: Dict[Tuple[str, str], int] = {}
        self._noref_warned: set = set()
        #: pc-run-fixes-10 E: the journal also goes to var/queue_journal.jsonl (survives restarts)
        self.journal_path: Optional[Path] = None
        self._journal_lock = threading.Lock()
        #: called after a job that used RunPod (health check, billing reconcile — app sets it)
        self.after_paid_job: Optional[Callable[[Any, str], None]] = None
        if hasattr(backend, "attach_log"):
            backend.attach_log(self._log)  # runpod-fish: cost lines in the queue journal

    def _ensure_event(self) -> asyncio.Event:
        if self._resume_event is None:
            self._resume_event = asyncio.Event()
            if not self._paused:
                self._resume_event.set()
        return self._resume_event

    def _log(self, level: str, message: str) -> None:
        from localplaytts.compat import utcnow_iso
        entry = {"time": utcnow_iso(), "level": level, "message": message}
        self._logs.append(entry)
        if len(self._logs) > 400:
            self._logs = self._logs[-300:]
        self._journal_write(entry)

    JOURNAL_MAX_BYTES = 10 * 1024 * 1024
    JOURNAL_KEEP = 5

    def _journal_write(self, entry: Dict[str, Any]) -> None:
        path = self.journal_path
        if path is None:
            return
        try:
            with self._journal_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.is_file() and path.stat().st_size > self.JOURNAL_MAX_BYTES:
                    for i in range(self.JOURNAL_KEEP - 1, 0, -1):
                        src = path.with_name("%s.%d" % (path.name, i))
                        if src.is_file():
                            os.replace(src, path.with_name("%s.%d" % (path.name, i + 1)))
                    os.replace(path, path.with_name(path.name + ".1"))
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def journal(self, since: Optional[str] = None, limit: int = 2000) -> List[Dict[str, Any]]:
        """E: the persisted journal (current file + rotated ones), oldest first, after ``since``."""
        path = self.journal_path
        if path is None:
            return list(self._logs)
        files = [path.with_name("%s.%d" % (path.name, i)) for i in range(self.JOURNAL_KEEP, 0, -1)] + [path]
        out: List[Dict[str, Any]] = []
        for f in files:
            if not f.is_file():
                continue
            try:
                for raw in f.read_text(encoding="utf-8").splitlines():
                    try:
                        e = json.loads(raw)
                    except ValueError:
                        continue
                    if since and str(e.get("time") or "") <= since:
                        continue
                    out.append(e)
            except OSError:
                continue
        return out[-limit:]

    def logs(self) -> List[Dict[str, Any]]:
        return list(self._logs)

    def pause(self) -> Dict[str, Any]:
        self._paused = True
        ev = self._resume_event
        if ev is not None:
            ev.clear()
        self._log("INFO", "Queue paused")
        return self.state()

    def resume(self) -> Dict[str, Any]:
        self._paused = False
        ev = self._resume_event
        if ev is not None:
            ev.set()
        self._log("INFO", "Queue resumed")
        return self.state()

    def state(self) -> Dict[str, Any]:
        active = 0
        queued = 0
        try:
            projects = self.store.list_projects()
        except Exception:
            projects = []
        for proj in projects:
            try:
                jobs = self.store.list_jobs(proj["id"])
            except Exception:
                continue
            for job in jobs:
                st = job.get("status")
                if st == "running":
                    active += 1
                elif st in ("queued", "cancelling"):
                    queued += 1
        if self._active_job_id and active == 0:
            active = 1
        return {"paused": bool(self._paused), "active": active, "queued": queued}

    async def start(self) -> None:
        self._ensure_event()
        if self._task is None:
            self._task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        if self._task is None:
            return
        await self._queue.put(None)
        try:
            await asyncio.wait_for(self._task, timeout=5)
        except Exception:
            self._task.cancel()
        self._task = None

    def _line_text(self, line: Dict[str, Any]) -> str:
        return line.get("marked_text") or line.get("original_text") or ""

    def _character_name(self, project_id: str, line: Dict[str, Any]) -> Optional[str]:
        cid = line.get("character_id")
        if not cid:
            return None
        try:
            return (self.store.get_character(project_id, cid) or {}).get("name")
        except KeyError:
            return None

    def _line_character(self, project_id: str, line_id: str) -> Optional[Dict[str, Any]]:
        try:
            cid = self.store.get_line(project_id, line_id).get("character_id")
            return self.store.get_character(project_id, cid) if cid else None
        except KeyError:
            return None

    def _reset_silent_streak(self, project_id: str, line_id: str) -> None:
        if not self._silent_streak:
            return
        ch = self._line_character(project_id, line_id)
        if ch:
            self._silent_streak.pop((project_id, ch["id"]), None)

    def _with_reference_hint(self, project_id: str, line_id: str,
                             exc: "SynthesisQualityError") -> "SynthesisQualityError":
        """pc-run-fixes-5 #4: every attempt was (near) silence → point at the voice reference.

        A quiet reference (KIRA, −36.5 dBFS) made the clone return 0.16 s of silence for every
        line; the error only said “too short / almost silence”."""
        from localplaytts.audio import refcheck

        attempts = list(exc.attempts or [])
        ch = self._line_character(project_id, line_id)
        if not ch:
            return exc
        key = (project_id, ch["id"])
        if not attempts or not all(refcheck.is_silent_attempt(a) for a in attempts):
            self._silent_streak.pop(key, None)
            return exc
        n = self._silent_streak.get(key, 0) + 1
        self._silent_streak[key] = n
        name = ch.get("name") or "character"
        voice = ch.get("voice_profile") or {}
        ref = _ref_audio(voice, self.store.layout, project_id)
        cloned = ref is not None or self._voice_mode(voice) in {"clone", "base", "base_clone"}
        # pc-run-fixes-6 (do_utra #3): “Check the reference” only when the reference really failed
        # the check (loudness / noise / length / speech) or cannot be checked; a reference that
        # passed gets other first advice (short lines, a new seed on “Voice” again).
        ref_warn: List[str] = []
        ref_state = "none"
        if cloned:
            if ref is None or not Path(ref).is_file():
                ref_state, ref_warn = "unknown", ["the character has no voice sample file"]
            else:
                try:
                    ref_warn = refcheck.check_file(Path(ref))["warnings"]
                    ref_state = "failed" if ref_warn else "passed"
                except (ValueError, OSError):
                    ref_state, ref_warn = "unknown", ["the sample cannot be read as WAV"]
        where = "character profile “%s” → “Reference audio”" % name
        streak = ("Already %d lines of “%s” in a row — silence." % (n, name)) if n >= 2 else "Every attempt was silence."
        if ref_state in ("failed", "unknown"):
            hint = "Check the voice reference (%s): %s. %s" % (where, "; ".join(ref_warn), streak)
        elif ref_state == "passed":
            short = len(self._line_text(self.store.get_line(project_id, line_id)).split()) <= 3
            hint = ("%sVoice the line again — a retry uses a new seed. %s "
                    "The sample passed the loudness and noise check; if many lines of “%s” are silent, "
                    "try another recording excerpt (12 s of clean speech) or “Denoise”."
                    % ("Short line: the clone sometimes cuts short phrases off immediately (0.16 s). " if short else "",
                       streak, name))
        elif n >= 2:
            hint = ("Check the character voice (%s): already %d lines of “%s” in a row — silence."
                    % (where, n, name))
        else:
            return exc
        if n >= 2 or ref_state in ("failed", "unknown"):
            self._log("WARN", "«%s»: %s" % (name, hint))
        return SynthesisQualityError("%s\nGeneral tips: %s" % (hint, exc), attempts)

    def _backend_for(self, voice: Dict[str, Any], project_id: str, job_id: str):
        """The backend a line of this voice is generated with (voices library B)."""
        if not routes_to_fish(voice) or getattr(self.backend, "name", "") == "runpod_fish":
            return self.backend
        with self._fish_lock:
            if self._fish_job is not None and self._fish_job[1] == job_id:
                return self._fish_job[0]
            if self.fish_backend_provider is None:
                raise RunpodFatalError("Fish voice: the runpod_fish backend is not available in this build", code="CONFIG")
            fish = self.fish_backend_provider()
            if hasattr(fish, "attach_log"):
                fish.attach_log(self._log)  # pc8: «Runpod: …» lines of Fish voices in “Queue”
            fish.begin_job(project_id, job_id)
            self._fish_job = (fish, job_id)
            return fish

    def _voice_mode(self, voice: Optional[Dict[str, Any]]) -> str:
        voice = voice or {}
        return str(voice.get("mode") or voice.get("voice_mode") or self.settings.get("qwen_default_mode") or "custom_voice")

    def _lora_path(self) -> str:
        if not lora_enabled(self.settings):
            return ""
        path = str(self.settings.get("qwen_stress_lora_path") or "").strip()
        if not path:
            path = str(getattr(self.backend, "stress_lora_path", "") or "").strip()
        if not path:
            return ""
        try:
            if not Path(path).exists():
                return ""
        except OSError:
            return ""
        return path

    def enqueue(self, project_id: str, scope: str, target_ids: List[str], force: bool = False) -> Dict[str, Any]:
        line_ids = self._resolve_line_ids(project_id, scope, target_ids)
        speakable_ids: List[str] = []
        skipped_ids: List[str] = []
        for lid in line_ids:
            try:
                line = self.store.get_line(project_id, lid)
            except KeyError:
                continue
            if is_speakable(self._line_text(line), line.get("line_type"), character_name=self._character_name(project_id, line)):
                speakable_ids.append(lid)
            else:
                skipped_ids.append(lid)
                try:
                    self.store.update_line(project_id, lid, {"status": "skipped"})
                except KeyError:
                    pass
        if skipped_ids:
            self._log("INFO", "skipped lines with no speakable text: %s" % len(skipped_ids))
        if not speakable_ids:
            job = self.store.add_job(project_id, scope=scope, target_ids=skipped_ids or line_ids, force=force)
            self.store.update_job(
                project_id, job["id"],
                status="done",
                progress=1.0,
                finished_at=utcnow_iso(),
                produced_clip_ids=[],
                message="skipped: nothing to speak",
            )
            return self.store.get_job(project_id, job["id"])
        job = self.store.add_job(project_id, scope=scope, target_ids=speakable_ids, force=force)
        for lid in speakable_ids:
            try:
                self.store.update_line(project_id, lid, {"status": "queued"})
            except KeyError:
                continue
        self._queue.put_nowait({"project_id": project_id, "job_id": job["id"]})
        return job

    def _resolve_line_ids(self, project_id: str, scope: str, target_ids: List[str]) -> List[str]:
        # pc-run-fixes-3 #2: an unknown scope (e.g. "lines") used to fall through and run
        # whatever it got; it is a client error now.
        if scope not in GENERATE_SCOPES:
            raise ValueError("unknown scope “%s”: allowed %s" % (scope, ", ".join(GENERATE_SCOPES)))
        lines = self.store.list_lines(project_id)
        if scope == "project" or not target_ids:
            if scope == "project":
                return [ln["id"] for ln in lines]
        if scope == "line":
            return list(target_ids)
        if scope == "scene":
            wanted = set(target_ids)
            return [ln["id"] for ln in lines if ln["scene_id"] in wanted]
        if scope == "character":
            wanted = set(target_ids)
            return [ln["id"] for ln in lines if ln.get("character_id") in wanted]
        return list(target_ids)

    async def _worker(self) -> None:
        while True:
            item = await self._queue.get()
            if item is None:
                return
            ev = self._ensure_event()
            while self._paused:
                await ev.wait()
            self._active_job_id = item["job_id"]
            try:
                await asyncio.get_event_loop().run_in_executor(
                    None, self._run_job, item["project_id"], item["job_id"]
                )
            except Exception:
                # The job updater already records failures; keep the worker alive.
                pass
            finally:
                self._active_job_id = None

    def _run_job(self, project_id: str, job_id: str) -> None:
        job = self.store.get_job(project_id, job_id)
        if job.get("cancel_requested"):
            self.store.update_job(project_id, job_id, status="cancelled", finished_at=utcnow_iso(), progress=0)
            return
        self.store.update_job(project_id, job_id, status="running", started_at=utcnow_iso(), progress=0)
        if hasattr(self.backend, "begin_job"):
            self.backend.begin_job(project_id, job_id)
        try:
            self._run_job_lines(project_id, job_id, job)
        finally:
            fish = self._fish_job
            self._fish_job = None
            self._line_backend = None
            entry = None
            paid_be = None
            if fish is not None:
                try:
                    final_f = self.store.get_job(project_id, job_id).get("status") or "done"
                except KeyError:
                    final_f = "done"
                entry = fish[0].end_job(job_id, status=final_f)
                paid_be = fish[0]
            if hasattr(self.backend, "end_job"):
                try:
                    final = self.store.get_job(project_id, job_id).get("status") or "done"
                except KeyError:
                    final = "done"
                entry = self.backend.end_job(job_id, status=final) or entry
                if getattr(self.backend, "name", "") == "runpod_fish":
                    paid_be = self.backend
            if paid_be is not None and entry:
                self._sync_spend_message(project_id, job_id, entry)
                hook = self.after_paid_job
                if hook is not None:
                    try:
                        hook(paid_be, job_id)
                    except Exception:  # noqa: BLE001
                        pass

    # ----- pc-run-fixes-8: per-line state + parallel Fish sending -----------------------------
    def _set_state(self, state: str, line_id: Optional[str] = None) -> None:
        ctx = getattr(self._tl, "ctx", None)
        if ctx is None:
            return
        project_id, job_id, states = ctx
        lid = line_id or getattr(self._tl, "line_id", None)
        if not lid:
            return
        with self._states_lock:
            if states.get(lid) == state:
                return
            states[lid] = state
            snapshot = dict(states)
        try:
            self.store.update_job(project_id, job_id, line_states=snapshot)
        except Exception:  # noqa: BLE001
            pass

    def _is_fish_line(self, project_id: str, line_id: str) -> bool:
        if getattr(self.backend, "name", "") == "runpod_fish":
            return True
        try:
            line = self.store.get_line(project_id, line_id)
        except KeyError:
            return False
        ch = self._line_character(project_id, line_id) if line.get("character_id") else None
        return bool(ch and routes_to_fish(ch.get("voice_profile")))

    PREFETCH_DEFAULT = 4
    PREFETCH_MIN = 2
    PREFETCH_MAX = 8

    def _legacy_fish_window(self) -> int:
        """Positive runpod_fish_window keeps the old full-process thread window (tests / override)."""
        try:
            return max(0, int(self.settings.get("runpod_fish_window") or 0))
        except (TypeError, ValueError):
            return 0

    def _fish_window(self, n: int) -> int:
        # Compat: explicit window still caps the old thread pool; 0 no longer means “all 64”.
        w = self._legacy_fish_window()
        if w > 0:
            return max(1, min(w, n, 64))
        return self._fish_prefetch(n)

    def _fish_prefetch(self, n: int) -> int:
        try:
            k = int(self.settings.get("runpod_fish_prefetch") or self.PREFETCH_DEFAULT)
        except (TypeError, ValueError):
            k = self.PREFETCH_DEFAULT
        if k <= 0:
            k = self.PREFETCH_DEFAULT
        k = max(self.PREFETCH_MIN, min(k, self.PREFETCH_MAX))
        workers = 1
        try:
            be = self._fish_job[0] if self._fish_job else None
            if be is None and self.fish_backend_provider is not None:
                be = self.fish_backend_provider()
            info = be.endpoint_info() if be is not None and hasattr(be, "endpoint_info") else {}
            workers = int((info or {}).get("workersMax") or 1) or 1
        except Exception:  # noqa: BLE001
            workers = 1
        return max(1, min(n, k * max(1, workers)))

    def _run_job_lines(self, project_id: str, job_id: str, job: Dict[str, Any]) -> None:
        line_ids = list(job.get("target_ids") or [])
        total = max(1, len(line_ids))
        produced: List[str] = []
        quality_errors: List[tuple] = []
        line_errors: List[tuple] = []
        not_sent: List[str] = []
        states: Dict[str, str] = {lid: "queued" for lid in line_ids}
        lock = threading.Lock()
        counters = {"cache_hits": 0, "finished": 0, "ok": 0}
        stop = {"fatal": None, "limit": None, "cancelled": False}
        force = bool(job.get("force"))
        try:
            self.store.update_job(project_id, job_id, line_states=states, limit_info={})
        except Exception:  # noqa: BLE001
            pass

        def progress_message() -> str:
            bad = len(quality_errors) + len(line_errors)
            extra = (", reject/error: %d" % bad) if bad else ""
            return "%d of %d done%s%s" % (counters["ok"], len(line_ids), extra, self._spend_suffix())

        def finish_line(line_id: str, state: str) -> None:
            with lock:
                counters["finished"] += 1
                fin = counters["finished"]
            self._tl.ctx = (project_id, job_id, states)
            self._set_state(state, line_id)
            self.store.update_job(project_id, job_id, progress=min(1.0, fin / total),
                                  produced_clip_ids=list(produced), cache_hits=counters["cache_hits"],
                                  message=progress_message())

        def process(line_id: str) -> None:
            self._tl.ctx = (project_id, job_id, states)
            self._tl.line_id = line_id
            set_state_hook(lambda st: self._set_state(st))
            try:
                cur = self.store.get_job(project_id, job_id)
                if cur.get("cancel_requested"):
                    stop["cancelled"] = True
                if stop["cancelled"] or stop["fatal"] or stop["limit"]:
                    with lock:
                        not_sent.append(line_id)
                    return
                try:
                    result = self._generate_line(project_id, line_id, job_id, force=force)
                except SynthesisQualityError as exc:
                    exc = self._with_reference_hint(project_id, line_id, exc)
                    with lock:
                        quality_errors.append((line_id, str(exc)))
                    self._mark_quality_error(project_id, line_id, exc)
                    finish_line(line_id, "bad")
                    return
                except RunpodSpendLimitError as exc:
                    # pc8: the job limit is reached — this line was NOT sent (no money spent)
                    with lock:
                        if not stop["limit"]:
                            stop["limit"] = str(exc)
                        not_sent.append(line_id)
                    self._log("WARN", str(exc))
                    return
                except RunpodFishError as exc:
                    if exc.code == "CANCELLED" and self._cancel_requested(project_id, job_id):
                        # C: taken back from RunPod's queue by “Cancel” — not sent, not paid
                        with lock:
                            stop["cancelled"] = True
                            not_sent.append(line_id)
                        return
                    if isinstance(exc, RunpodFatalError):
                        # no key / wrong endpoint / no weights: every next line fails the same way
                        text = str(exc)
                        with lock:
                            first = stop["fatal"] is None
                            if first:
                                stop["fatal"] = text
                            line_errors.append((line_id, text))
                        self._mark_line_error(project_id, line_id, text)
                        if first:
                            self._log("ERROR", text)
                        finish_line(line_id, "error")
                        return
                    text = readable_error(exc)
                    with lock:
                        line_errors.append((line_id, text))
                    self._mark_line_error(project_id, line_id, text)
                    self._log("ERROR", "line %s: %s" % (line_id, text))
                    finish_line(line_id, "error")
                    return
                except RunpodFatalError as exc:
                    # no key / wrong endpoint / no weights: every next line fails the same way
                    text = str(exc)
                    with lock:
                        first = stop["fatal"] is None
                        if first:
                            stop["fatal"] = text
                        line_errors.append((line_id, text))
                    self._mark_line_error(project_id, line_id, text)
                    if first:
                        self._log("ERROR", text)
                    finish_line(line_id, "error")
                    return
                except Exception as exc:  # noqa: BLE001
                    if isinstance(exc, CUDAOOMError) or is_cuda_oom(exc):
                        try:
                            self.store.update_line(project_id, line_id, {"status": "error"})
                        except KeyError:
                            pass
                        raise CUDAOOMError(OOM_HINT) from exc
                    # pc-run-fixes-2 #1: one failing line gets a readable error, the rest goes on
                    text = readable_error(exc)
                    with lock:
                        line_errors.append((line_id, text))
                    self._mark_line_error(project_id, line_id, text)
                    self._log("ERROR", "line %s: %s" % (line_id, text))
                    finish_line(line_id, "error")
                    return
                self._reset_silent_streak(project_id, line_id)
                with lock:
                    if result.get("cache_hit"):
                        counters["cache_hits"] += 1
                    if result.get("skipped"):
                        state = "skipped"
                    else:
                        state = "ready"
                        counters["ok"] += 1
                        if result.get("line_id"):
                            produced.append(result["line_id"])
                finish_line(line_id, state)
            finally:
                set_state_hook(None)
                self._tl.line_id = None
                self._line_backend = None

        try:
            fish_ids = [lid for lid in line_ids if self._is_fish_line(project_id, lid)]
            local_ids = [lid for lid in line_ids if lid not in set(fish_ids)]
            pool = None
            futures = []
            if len(fish_ids) > 1 and self._legacy_fish_window() > 0:
                # Older behaviour (explicit window): K threads run each line to the end, including ASR.
                k = self._fish_window(len(fish_ids))
                self._log("INFO", "RunPod: sending %d lines at once (window %d) — the worker does not go cold between them"
                          % (len(fish_ids), k))
                pool = ThreadPoolExecutor(max_workers=k, thread_name_prefix="fish-line")
                futures = [pool.submit(process, lid) for lid in fish_ids]
            elif len(fish_ids) > 1:
                k = self._fish_prefetch(len(fish_ids))
                # The “sending N lines at once” wording is the pc8 acceptance phrase:
                # /run is queued without waiting for ASR, so the worker stays warm.
                self._log("INFO", "RunPod: sending %d lines at once (prefetch %d) — the worker does not go cold between them"
                          % (len(fish_ids), k))
                # +1 slot covers poll latency so the GPU queue is not empty while we
                # notice COMPLETED and start the next /run (tight idle in scaled tests).
                self._run_fish_prefetch(fish_ids, process, project_id, job_id, force, lock, counters,
                                        produced, quality_errors, line_errors, not_sent, stop, states, k + 1)
                fish_ids = []  # already processed
            else:
                local_ids = line_ids
            try:
                for lid in local_ids:
                    process(lid)
                for fut in futures:
                    fut.result()
            finally:
                if pool is not None:
                    pool.shutdown(wait=True)
            self._tl.ctx = (project_id, job_id, states)
            if stop["cancelled"]:
                for lid in not_sent:
                    try:
                        if (self.store.get_line(project_id, lid) or {}).get("status") == "queued":
                            self.store.update_line(project_id, lid, {"status": "stale" if
                                                                     self.store.get_line(project_id, lid).get("audio_path") else "marked"})
                    except (KeyError, ValueError):
                        pass
                msg = progress_message()
                rp = self._runpod_cancel_summary(job_id)
                if rp:
                    msg = "cancelled: %s; %s" % (rp, msg)
                self.store.update_job(project_id, job_id, status="cancelled", finished_at=utcnow_iso(),
                                      progress=counters["finished"] / total, produced_clip_ids=produced,
                                      cache_hits=counters["cache_hits"], message=msg)
                return
            if stop["fatal"] and not stop["limit"]:
                for lid in not_sent:
                    self._mark_line_error(project_id, lid, "not synthesized: " + stop["fatal"])
                    self._set_state("error", lid)
                spend_be = self._fish_job[0] if self._fish_job else self.backend
                spend = spend_be.job_spend() if hasattr(spend_be, "job_spend") else {}
                self.store.update_job(
                    project_id, job_id, status="error", progress=1.0, finished_at=utcnow_iso(),
                    produced_clip_ids=produced, cache_hits=counters["cache_hits"],
                    message="stopped: done %d of %d; RunPod ≈ $%.4f" % (
                        counters["ok"], len(line_ids), float(spend.get("usd") or 0.0)),
                    error=stop["fatal"])
                return
            if stop["limit"]:
                self._finish_limit(project_id, job_id, line_ids, not_sent, counters, produced, states, stop["limit"],
                                   quality_errors, line_errors)
                return
            if quality_errors or line_errors:
                # pc-run-fixes-6 (do_utra #6): «partial» (done N of M, failed lines listed) when
                # anything was synthesized; «error» only when every line failed.
                failed = [{"line_id": lid, "kind": "quality" if (lid, msg) in quality_errors else "error",
                           "message": msg[:500]} for lid, msg in line_errors + quality_errors]
                order = {lid: i for i, lid in enumerate(line_ids)}
                failed.sort(key=lambda f: order.get(f["line_id"], 0))
                parts = []
                if line_errors:
                    first_id, first_msg = line_errors[0]
                    parts.append("Synthesis error in %d line(s) (first %s): %s" % (len(line_errors), first_id, first_msg))
                if quality_errors:
                    first_id, first_msg = quality_errors[0]
                    parts.append("Synthesis rejected in %d line(s) (first %s): %s" % (len(quality_errors), first_id, first_msg))
                bad = len(quality_errors) + len(line_errors)
                ok = len(line_ids) - bad
                self.store.update_job(
                    project_id, job_id,
                    status="partial" if ok > 0 else "error",
                    progress=1.0,
                    finished_at=utcnow_iso(),
                    produced_clip_ids=produced,
                    cache_hits=counters["cache_hits"],
                    failed_lines=failed,
                    message=("partial: done %d of %d, with errors %d%s" % (ok, len(line_ids), bad, self._spend_suffix()))
                    if ok > 0 else ("every line failed: %d of %d%s" % (bad, len(line_ids), self._spend_suffix())),
                    error=" | ".join(parts),
                )
                return
            self.store.update_job(
                project_id, job_id,
                status="done",
                progress=1.0,
                finished_at=utcnow_iso(),
                produced_clip_ids=produced,
                cache_hits=counters["cache_hits"],
                message="%d of %d done%s" % (counters["ok"], len(line_ids), self._spend_suffix()),
            )
        except Exception as exc:  # noqa: BLE001
            oom = isinstance(exc, CUDAOOMError) or is_cuda_oom(exc)
            self.store.update_job(
                project_id, job_id,
                status="error",
                error=OOM_HINT if oom else ("%s: %s" % (type(exc).__name__, exc)),
                finished_at=utcnow_iso(),
                produced_clip_ids=produced,
                cache_hits=counters["cache_hits"],
            )
        finally:
            self._tl.ctx = None

    def _finish_limit(self, project_id: str, job_id: str, line_ids: List[str], not_sent: List[str],
                      counters: Dict[str, int], produced: List[str], states: Dict[str, str], reason: str,
                      quality_errors: List[tuple], line_errors: List[tuple]) -> None:
        """pc8 item 6: the job limit stopped sending. Status «partial»; the lines left are “not sent (limit)” (not “synthesis error”) and limit_info carries X of N, $ spent and
        the estimate for the rest (“Send the remainder”)."""
        order = {lid: i for i, lid in enumerate(line_ids)}
        rest = sorted(set(not_sent), key=lambda x: order.get(x, 0))
        texts = []
        for lid in rest:
            try:
                line = self.store.get_line(project_id, lid)
            except KeyError:
                continue
            texts.append(self._line_text(line))
            params = dict(line.get("params") or {})
            params["tts_pending"] = "limit"
            params["tts_error"] = "not sent (RunPod job limit)"
            try:
                self.store.update_line(project_id, lid, {
                    "status": "stale" if line.get("audio_path") else "marked", "params": params})
            except (KeyError, ValueError):
                pass
            self._set_state("not_sent", lid)
        be = self._fish_job[0] if self._fish_job else self.backend
        spend = be.job_spend() if hasattr(be, "job_spend") else {}
        rest_usd = 0.0
        if hasattr(be, "estimate_batch") and texts:
            try:
                rest_usd = float(be.estimate_batch(texts)["usd_total"])
            except Exception:  # noqa: BLE001
                rest_usd = 0.0
        info = {"stopped": True, "done": counters["ok"], "total": len(line_ids),
                "usd": round(float(spend.get("usd") or 0.0), 4), "limit_usd": spend.get("limit"),
                "remaining_ids": rest, "remaining": len(rest), "remaining_usd": round(rest_usd, 4),
                "bad": len(quality_errors) + len(line_errors), "reason": reason[:400]}
        failed = [{"line_id": lid, "kind": "not_sent", "message": "not sent (limit)"} for lid in rest]
        failed += [{"line_id": lid, "kind": "quality" if (lid, msg) in quality_errors else "error",
                    "message": msg[:500]} for lid, msg in line_errors + quality_errors]
        self.store.update_job(
            project_id, job_id, status="partial", progress=1.0, finished_at=utcnow_iso(),
            produced_clip_ids=produced, cache_hits=counters["cache_hits"], failed_lines=failed,
            limit_info=info,
            message="job limit: voiced %d of %d, spent ≈ $%.4f; remaining %d ≈ $%.4f" % (
                counters["ok"], len(line_ids), info["usd"], len(rest), rest_usd),
            error=reason[:500])

    # ----- pc-run-fixes-10 A5/E: restart recovery ------------------------------------------------
    INTERRUPTED_MSG = "The API was restarted; in-flight RunPod replies are being picked up"

    def recover_after_restart(self, tickets: Any = None, ledger: Any = None) -> Dict[str, int]:
        """At startup (before the queue runs): jobs left «running»/«queued»/«cancelling» by the
        previous process → «interrupted»; lines «generating» without a live ticket → back to their
        previous state with “interrupted”; lines WITH a live ticket stay «generating» — the poller
        applies the answer when it comes."""
        from localplaytts.paid.runpod_tickets import ACTIVE as RP_ACTIVE
        live: Dict[Tuple[str, str], Dict[str, Any]] = {}
        if tickets is not None:
            # a ticket left «submitting» died between the ticket and the /run answer: RunPod may
            # have taken it → unknown outcome, counted as possibly spent, never re-sent (A2)
            for t in tickets.list(("submitting",)):
                if not tickets.owned_by_someone(t["id"]):
                    tickets.claim(t["id"], ("submitting",), "submit_unknown", spend_state="possible",
                                  error="The API was restarted during submit — the job may have been accepted and billed")
            for t in tickets.list(RP_ACTIVE + ("raw_saved",)):
                if t.get("project_id") and t.get("line_id"):
                    live[(t["project_id"], t["line_id"])] = t
        n_jobs = n_lines = 0
        try:
            projects = self.store.list_projects()
        except Exception:  # noqa: BLE001
            projects = []
        for proj in projects:
            pid = proj["id"]
            try:
                jobs = self.store.list_jobs(pid)
            except Exception:  # noqa: BLE001
                continue
            for job in jobs:
                if job.get("status") in ("running", "queued", "cancelling"):
                    waiting = sum(1 for (p_, _l), t in live.items() if p_ == pid and t.get("gen_job_id") == job["id"])
                    msg = self.INTERRUPTED_MSG + ((" (in flight: %d)" % waiting) if waiting else "")
                    if job.get("status") == "queued":
                        msg = "The API was restarted before the job began — run it again (paid lines need a new price confirmation)"
                    self.store.update_job(pid, job["id"], status="interrupted", finished_at=utcnow_iso(),
                                          message=msg)
                    if ledger is not None and job.get("status") != "queued":
                        try:
                            if ledger.job(job["id"]):
                                ledger.update(job["id"], status="interrupted")
                        except Exception:  # noqa: BLE001
                            pass
                    self._log("WARN", "job %s: %s" % (job["id"][:8], msg))
                    n_jobs += 1
            try:
                lines = self.store.list_lines(pid)
            except Exception:  # noqa: BLE001
                continue
            for ln in lines:
                if ln.get("status") not in ("generating", "queued"):
                    continue
                t = live.get((pid, ln["id"]))
                params = dict(ln.get("params") or {})
                if t is not None:
                    params["tts_pending"] = "runpod"
                    params["tts_error"] = "interrupted by an API restart — waiting for a RunPod reply (ticket %s); it will be applied" % t["id"][:8]
                    if t.get("seed") is not None and params.get("fish_resume_seed") is None:
                        params["fish_resume_seed"] = int(t["seed"])
                    self.store.update_line(pid, ln["id"], {"params": params, "status": "generating"})
                    continue
                params["tts_error"] = "interrupted by an API restart"
                self.store.update_line(pid, ln["id"], {"status": "stale" if ln.get("audio_path") else "marked",
                                                       "params": params})
                n_lines += 1
        return {"jobs": n_jobs, "lines": n_lines, "live_tickets": len(live)}

    def apply_recovered_ticket(self, ticket: Dict[str, Any], tickets: Any) -> str:
        """A5: an answer saved by the poller (nobody waited for it). Into the piece cache always;
        a one-piece line whose text/voice did not change gets it as its current take
        (``applied``); otherwise it is kept as a “recovered take” (``orphaned_applied``).
        Nothing is thrown away."""
        tid = ticket["id"]
        pid, lid = ticket.get("project_id"), ticket.get("line_id")
        raw = Path(ticket.get("raw_path") or "")
        if not raw.is_file():
            tickets.update(tid, error="raw reply not found")
            return "error"
        rate = int(ticket.get("sample_rate") or self.settings.get("sample_rate") or 24000)
        if not pid or not lid:
            tickets.claim(tid, ("raw_saved",), "orphaned_applied")
            return "orphaned_applied"
        try:
            line = self.store.get_line(pid, lid)
        except KeyError:
            tickets.claim(tid, ("raw_saved",), "orphaned_applied", error="the line was deleted — the reply was saved in %s" % raw.name)
            return "orphaned_applied"
        from localplaytts.tts.runpod_fish import RunpodFishTTS
        rel = "audio/clips/%s_rp_%s.wav" % (lid, tid[:8])
        dest = self.store.layout.project_dir(pid) / rel
        RunpodFishTTS._write_resampled(raw.read_bytes(), dest, rate)
        samples, srate = read_pcm16_mono(dest)
        meta = ticket.get("meta") or {}
        if ticket.get("dedupe_key") and meta.get("piece_base") and ticket.get("seed") is not None:
            try:
                write_pcm16_mono(self._piece_cache_path(pid, _piece_key(meta["piece_base"], ticket["seed"])), samples, srate)
            except OSError:
                pass
        params = dict(line.get("params") or {})
        dur = max(0.001, len(samples) / float(srate or rate))
        take = {"audio_path": rel, "duration_sec": round(dur, 3), "seed": ticket.get("seed"), "created_at": utcnow_iso(),
                "source": "recovered", "engine": "runpod_fish", "paid": True, "ticket_id": tid,
                "label": "recovered after a restart", "usd": ticket.get("usd")}
        same = ticket.get("line_sha1") and ticket.get("line_sha1") == self.line_sig(pid, line)
        whole = int(ticket.get("piece_total") or 1) == 1
        if same and whole:
            takes = [take] + [dict(t) for t in (params.get("takes") or []) if isinstance(t, dict) and t.get("audio_path")]
            params["takes"] = self._trim_takes(pid, lid, takes, rel)
            params["duration_sec"] = round(dur, 3)
            for k in ("tts_error", "tts_check", "tts_pending", "fish_resume_seed"):
                params.pop(k, None)
            updated = self.store.update_line(pid, lid, {"audio_path": rel, "status": "ready", "params": params})
            try:
                self.store.upsert_line_clip(pid, updated, duration_sec=dur)
            except Exception:  # noqa: BLE001
                pass
            tickets.claim(tid, ("raw_saved",), "applied", take_path=rel)
            self._log("INFO", "RunPod: the reply for ticket %s (%s) arrived after a restart — applied to line %s"
                      % (tid[:8], ticket.get("remote_id"), lid))
            return "applied"
        # changed line, or one piece of a several-piece line: keep it, never throw it away
        if whole:
            take["status"] = "recovered"
            takes = [dict(t) for t in (params.get("takes") or []) if isinstance(t, dict) and t.get("audio_path")] + [take]
            params["takes"] = self._trim_takes(pid, lid, takes, line.get("audio_path") or "")
        params.pop("tts_pending", None)
        upd: Dict[str, Any] = {"params": params, "status": line.get("status") or "marked"}
        if line.get("status") == "generating":
            params["tts_error"] = ("interrupted by a restart — the RunPod reply was saved%s; a rerun will reuse finished chunks without billing"
                                   % ("" if whole else " (chunk %s/%s)" % ((ticket.get("piece_index") or 0) + 1, ticket.get("piece_total"))))
            upd["status"] = "stale" if line.get("audio_path") else "marked"
        self.store.update_line(pid, lid, upd)
        tickets.claim(tid, ("raw_saved",), "orphaned_applied", take_path=rel if whole else None)
        self._log("INFO", "RunPod: the reply for ticket %s was saved as a recovered take of line %s" % (tid[:8], lid))
        return "orphaned_applied"

    def _sync_spend_message(self, project_id: str, job_id: str, entry: Dict[str, Any]) -> None:
        """D4: the job message shows the SAME number as the ledger (the idle tail is added at
        end_job, after the last progress message was written)."""
        import re as _re
        try:
            job = self.store.get_job(project_id, job_id)
        except KeyError:
            return
        usd = float(entry.get("usd") or 0.0)
        possibly = float(entry.get("possibly_spent_usd") or 0.0)
        msg = str(job.get("message") or "")
        tail = " (including worker idle time)" if entry.get("idle_tail_s") else ""
        extra = (" + ≈ $%.4f may have been charged" % possibly) if possibly > 0 else ""
        new = _re.sub(r"(Run[Pp]od) ≈ \$[0-9.]+", lambda m: "%s ≈ $%.4f%s%s" % (m.group(1), usd, tail, extra), msg, count=1)
        new = _re.sub(r"spent ≈ \$[0-9.]+", "spent ≈ $%.4f%s%s" % (usd, tail, extra), new, count=1)
        new = _re.sub(r"spent \$[0-9.]+", "spent $%.4f%s%s" % (usd, tail, extra), new, count=1)
        if new != msg:
            try:
                self.store.update_job(project_id, job_id, message=new)
            except Exception:  # noqa: BLE001
                pass

    def _cancel_requested(self, project_id: str, job_id: str) -> bool:
        try:
            return bool(self.store.get_job(project_id, job_id).get("cancel_requested"))
        except KeyError:
            return False

    def _tickets(self):
        be = self._fish_job[0] if self._fish_job else self.backend
        t = getattr(be, "tickets", None)
        if t is None and self.fish_backend_provider is not None:
            try:
                t = getattr(self.fish_backend_provider(), "tickets", None)
            except Exception:  # noqa: BLE001
                t = None
        return t

    def _runpod_cancel_summary(self, job_id: str) -> str:
        """C: “cancelled from the RunPod queue: K, finished and saved: J, spent $Y”."""
        tickets = self._tickets()
        if tickets is None:
            return ""
        rows = tickets.list(gen_job_id=job_id)
        if not rows:
            return ""
        k = sum(1 for t in rows if t["status"] == "cancelled" and not t.get("exec_ms"))
        j = sum(1 for t in rows if t["status"] in ("applied", "raw_saved", "orphaned_applied"))
        usd = sum(float(t.get("usd") or 0) for t in rows)
        return "cancelled from the RunPod queue: %d, finished and saved: %d, spent $%.4f" % (k, j, usd)

    def _spend_suffix(self) -> str:
        """runpod-fish: “ · RunPod ≈ $0.0123 of $1.00” for job messages (empty for local backends)."""
        be = self._fish_job[0] if self._fish_job else self.backend
        if not hasattr(be, "job_spend"):
            return ""
        spend = be.job_spend() or {}
        if not spend.get("requests"):
            return ""
        return " · RunPod ≈ $%.4f of $%g" % (float(spend.get("usd") or 0.0), float(spend.get("limit") or 0.0))

    def _mark_line_error(self, project_id: str, line_id: str, text: str) -> None:
        try:
            line = self.store.get_line(project_id, line_id)
            params = dict(line.get("params") or {})
            self._attach_rejected(project_id, line_id, params)
            params["tts_error"] = text
            params.pop("tts_check", None)
            self.store.update_line(project_id, line_id, {"status": "error", "params": params})
        except KeyError:
            pass

    def _attach_rejected(self, project_id: str, line_id: str, params: Dict[str, Any]) -> int:
        """B1: paid takes rejected by the check go into the line's “Takes” even when the line
        failed (they can be listened to and picked with takes/select)."""
        rej = list(getattr(self._tl, "rejected", None) or [])
        if not rej:
            return 0
        takes = [dict(t) for t in (params.get("takes") or []) if isinstance(t, dict) and t.get("audio_path")]
        takes = self._merge_rejected(takes)
        params["takes"] = self._trim_takes(project_id, line_id, takes, "")
        return len(rej)

    def _mark_quality_error(self, project_id: str, line_id: str, exc: "SynthesisQualityError") -> None:
        try:
            line = self.store.get_line(project_id, line_id)
            params = dict(line.get("params") or {})
            kept = self._attach_rejected(project_id, line_id, params)
            params["tts_error"] = ("rejected — the paid take was kept (%d); you can listen and pick it in Takes. " % kept
                                   if kept else "") + str(exc)
            params["tts_check"] = exc.attempts
            self.store.update_line(project_id, line_id, {"status": "error", "params": params})
        except KeyError:
            pass

    MAX_TAKES = 5

    def _update_takes(self, project_id: str, line_id: str, line: Dict[str, Any], params: Dict[str, Any],
                      current_rel: str, current: Dict[str, Any]) -> List[Dict[str, Any]]:
        takes = [dict(t) for t in (params.get("takes") or []) if isinstance(t, dict) and t.get("audio_path")]
        prev = line.get("audio_path")
        if prev and prev != current_rel and not any(t["audio_path"] == prev for t in takes):
            takes.insert(0, {"audio_path": prev, "duration_sec": params.get("duration_sec"),
                             "seed": params.get("gen_seed", params.get("last_seed")),
                             "created_at": line.get("updated_at"), "source": "previous",
                             "mode": params.get("mode") or None})
        takes = [current] + [t for t in takes if t["audio_path"] != current_rel]
        takes = self._merge_rejected(takes)
        return self._trim_takes(project_id, line_id, takes, current_rel)

    @staticmethod
    def _paid_recent(take: Dict[str, Any], days: float = 7.0) -> bool:
        """B1: a take paid on RunPod in the last 7 days is never evicted automatically."""
        if not (take.get("paid") or take.get("engine") == "runpod_fish"):
            return False
        from datetime import datetime, timezone
        try:
            ts = datetime.fromisoformat(str(take.get("created_at") or "").replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except ValueError:
            return True
        return (datetime.now(timezone.utc) - ts).total_seconds() < days * 86400

    def _trim_takes(self, project_id: str, line_id: str, takes: List[Dict[str, Any]], current_rel: str) -> List[Dict[str, Any]]:
        keep: List[Dict[str, Any]] = []
        free_slots = self.MAX_TAKES
        for t in takes:
            if free_slots > 0:
                keep.append(t)
                free_slots -= 1
            elif self._paid_recent(t):
                keep.append(t)            # beyond MAX_TAKES, but paid recently: kept
            else:
                self._drop_previous_take(project_id, line_id, t["audio_path"], current_rel)
        return keep

    def _drop_previous_take(self, project_id: str, line_id: str, previous: Optional[str], current_rel: str) -> None:
        """Remove the line's previous take (only audio/clips/<line_id>.wav or <line_id>_*.wav)."""
        if not previous or previous == current_rel:
            return
        prev = str(previous).replace("\\", "/")
        name = prev.rsplit("/", 1)[-1]
        if not prev.startswith("audio/clips/") or "/" in prev[len("audio/clips/"):]:
            return
        if not (name == "%s.wav" % line_id or (name.startswith("%s_" % line_id) and name.endswith(".wav"))):
            return
        try:
            base = self.store.layout.project_dir(project_id).resolve()
            target = (base / prev).resolve()
            if base in target.parents and target.is_file():
                target.unlink()
        except OSError:
            pass

    def _synth_checked(self, request: TTSRequest, dest: Path, text: str, context: Optional[str] = None):
        """Generate one utterance; retry with other seeds while the result looks broken.

        pc-run-fixes #3b: a too short / too long / too quiet / mostly silent result is
        never accepted.  After ``tts_retry_attempts`` extra tries a SynthesisQualityError
        with a readable reason is raised and the line gets status ``error``.
        """
        enabled = bool(validate_setting(self.settings, "tts_validate_enabled"))
        if getattr(self._tl, "skip_qc", False):
            enabled = False  # prefetch: generate now, quality check on the ASR worker after /run
        retries = max(0, int(validate_setting(self.settings, "tts_retry_attempts")))
        paid = self._paid_backend()
        if paid:
            # pc-run-fixes-10 B2: every attempt on the paid backend is a billed /run — no
            # automatic retry unless the user turned runpod_fish_auto_retry on (and saw the price)
            retries = self._auto_retry()
        if getattr(request, "seed_locked", False):
            # A Fish voice is description + seed: another seed is another voice — no retries.
            retries = 0
        base_seed = int(request.seed or 0)
        dedupe_base = getattr(request, "dedupe_base", None)
        verdict = None
        attempts = []
        for attempt in range(retries + 1 if enabled else 1):
            request.seed = retry_seed(base_seed, attempt)
            if dedupe_base:
                request.dedupe_key = _piece_key(dedupe_base, request.seed)
                ctx = dict(getattr(request, "ticket_ctx", None) or {})
                ctx["attempt"] = attempt + 1
                request.ticket_ctx = ctx
            tmp = dest.with_name("%s.%s.part.wav" % (dest.stem, uuid.uuid4().hex[:8]))  # pc8: parallel Fish lines may share dest
            result = (self._line_backend or self.backend).generate(request, tmp)
            samples, rate = read_pcm16_mono(result.path)
            if not enabled:
                self._drop_tmp(tmp)
                return samples, rate, request.seed
            self._set_state("check")
            with self._asr_lock:  # whisper on CPU: one check at a time, even with parallel lines
                verdict = validate_utterance(text, samples, rate, self.settings, rate=request.rate)
            for note in verdict.notes:  # pc-run-fixes-4: e.g. garble ASR failed — say so
                self._log("WARN", note)
            attempts.append(dict(verdict.as_dict(), seed=request.seed))
            if verdict.ok:
                self._drop_tmp(tmp)
                if attempt:
                    self._log("INFO", "retry %d (seed %d) produced a normal result" % (attempt, request.seed))
                return samples, rate, request.seed
            if paid:
                # pc-run-fixes-10 B1: a paid take rejected by the check is KEPT as a “rejected” take
                self._keep_rejected(tmp, verdict, request.seed, result, rate, len(samples))
            else:
                self._drop_tmp(tmp)
            self._log("WARN", "attempt %d/%d: %s%s" % (attempt + 1, retries + 1, verdict.reason,
                                                     " — the paid take was kept" if paid else ""))
        # pc7 D9 (setting tts_short_line_context): a short line said together with the
        # neighbouring phrase, then only its own words are kept (ASR word times or energy cut).
        if enabled and context and bool(short_lines.setting(self.settings, "tts_short_line_context")) \
                and short_lines.is_short(text, self.settings):
            n_words = len(short_lines.words(text))
            spoken_text = request.text
            for attempt in range(retries + 1):
                request.seed = retry_seed(base_seed, attempt)
                request.text = short_lines.with_context(context, spoken_text)
                tmp = dest.with_name("%s.%s.ctx.wav" % (dest.stem, uuid.uuid4().hex[:8]))
                if dedupe_base:
                    request.dedupe_key = _piece_key(dedupe_base + "|ctx|" + request.text, request.seed)
                try:
                    result = (self._line_backend or self.backend).generate(request, tmp)
                    samples, rate = read_pcm16_mono(result.path)
                finally:
                    request.text = spoken_text
                    if not paid:
                        self._drop_tmp(tmp)
                with self._asr_lock:
                    wt = short_lines.asr_word_times(samples, rate, self.settings)
                cut, how = short_lines.cut_last_words(
                    samples, rate, n_words, wt, float(validate_setting(self.settings, "tts_voiced_threshold_dbfs")))
                if cut is None:
                    attempts.append({"ok": False, "reason": how, "seed": request.seed, "context": True})
                    if paid:
                        self._keep_rejected(tmp, None, request.seed, result, rate, len(samples), reason=how, context=True)
                    continue
                with self._asr_lock:
                    v2 = validate_utterance(text, cut, rate, self.settings, rate=request.rate)
                attempts.append(dict(v2.as_dict(), seed=request.seed, context=True, cut=how))
                if paid and not v2.ok:
                    self._keep_rejected(tmp, v2, request.seed, result, rate, len(samples), context=True)
                elif paid:
                    self._drop_tmp(tmp)
                if v2.ok:
                    self._log("INFO", "short line “%s” was voiced together with the neighbouring phrase (seed %d, slice: %s)"
                              % (text.strip()[:40], request.seed, "according to ASR" if how == "asr" else "on a pause"))
                    self._short_fix = {"method": "context", "cut": how, "seed": request.seed}
                    return cut, rate, request.seed
                verdict = v2
        raise SynthesisQualityError(
            "%s Attempts: %d. Try another seed/voice or toggle the accelerations "
            "in Settings → Qwen." % (verdict.reason if verdict else "", retries + 1),
            attempts,
        )

    # ----- pc-run-fixes-10: paid backend helpers (B1/B2/B3) --------------------------------------
    def _paid_backend(self) -> bool:
        return getattr(self._line_backend or self.backend, "name", "") == "runpod_fish"

    def _auto_retry(self) -> int:
        try:
            return max(0, min(5, int(self.settings.get("runpod_fish_auto_retry") or 0)))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _drop_tmp(tmp: Path) -> None:
        try:
            Path(tmp).unlink()
        except OSError:
            pass

    def _keep_rejected(self, tmp: Path, verdict: Any, seed: int, result: Any, rate: int, n_samples: int,
                       reason: Optional[str] = None, context: bool = False) -> None:
        """B1: move a rejected PAID take to audio/clips/<line>_rej_<id>.wav and remember it for the
        line's “Takes” (status “rejected”, reason, ASR similarity, seed, ticket)."""
        ctx = getattr(self._tl, "ctx", None)
        line_id = getattr(self._tl, "line_id", None)
        if ctx is None or not line_id:
            self._drop_tmp(tmp)
            return
        project_id = ctx[0]
        rel = "audio/clips/%s_rej_%s.wav" % (line_id, uuid.uuid4().hex[:8])
        target = self.store.layout.project_dir(project_id) / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, target)
        except OSError:
            self._drop_tmp(tmp)
            return
        d = verdict.as_dict() if verdict is not None and hasattr(verdict, "as_dict") else {}
        meta = getattr(result, "meta", None) or {}
        piece = getattr(self._tl, "piece", None) or {}
        take = {"audio_path": rel, "status": "rejected", "paid": True, "engine": "runpod_fish",
                "reason": (reason or getattr(verdict, "reason", "") or "failed the quality check")[:300],
                "asr_similarity": d.get("similarity", d.get("asr_similarity")), "seed": seed,
                "ticket_id": meta.get("ticket_id"), "usd": meta.get("usd"), "created_at": utcnow_iso(),
                "duration_sec": round(n_samples / float(rate or 24000), 3), "source": "rejected",
                "label": "failed the quality check", "context": context or None}
        if piece.get("total", 1) > 1:
            take["piece"] = "%d/%d" % (piece.get("index", 0) + 1, piece["total"])
        rej = getattr(self._tl, "rejected", None)
        if rej is None:
            rej = self._tl.rejected = []
        rej.append(take)

    def _merge_rejected(self, takes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        rej = list(getattr(self._tl, "rejected", None) or [])
        self._tl.rejected = []
        have = {t.get("audio_path") for t in takes}
        return takes + [t for t in rej if t["audio_path"] not in have]

    def line_sig(self, project_id: str, line: Dict[str, Any]) -> str:
        """A5: what the line says and with which voice — a recovered answer is applied only if
        this did not change while it was on RunPod."""
        voice = {}
        if line.get("character_id"):
            try:
                voice = (self.store.get_character(project_id, line["character_id"]) or {}).get("voice_profile") or {}
            except KeyError:
                voice = {}
        raw = self._line_text(line) + "|" + json.dumps(voice, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _synth_fish_pieces(self, project_id, line_id, job_id, drama_pieces, spoken_total, voice_sig, line_sig,
                           gen_seed, params, voice, backend_voice, sample_rate, ref_path, fish_desc, dest, short_ctx,
                           pieces: List[int], use_cache: bool = True) -> None:
        """Drama 3 pieces of one line. B3: a piece already synthesized (same text, voice,
        params, seed) comes from cache/pieces/<key>.wav for free; each new one is a ticket."""
        last_rate = sample_rate
        used_seed = gen_seed
        idx = -1
        self._tl.pieces_done = []
        for piece in drama_pieces:
            if piece["spoken"]:
                idx += 1
                base = "%s|%s" % (piece["text"], voice_sig)
                key = _piece_key(base, gen_seed)
                cached = self._piece_cache_path(project_id, key)
                samples = None
                if use_cache and cached.is_file():
                    try:
                        samples, last_rate = read_pcm16_mono(cached)
                        self._log("INFO", "RunPod: chunk %d/%d of line %s came from the chunk cache — not billed"
                                  % (idx + 1, spoken_total, line_id))
                    except Exception:  # noqa: BLE001
                        samples = None
                if samples is None:
                    request = TTSRequest(
                        text=piece["text"],
                        instruct=None,
                        rate=None,
                        seed=gen_seed,
                        temperature=params.get("temperature", voice.get("temperature")),
                        top_p=params.get("top_p", voice.get("top_p")),
                        language=voice.get("language") or "Russian",
                        speaker=voice.get("qwen_speaker"),
                        voice_profile=backend_voice,
                        sample_rate=sample_rate,
                        reference_audio=ref_path,
                        reference_transcript=voice.get("reference_transcript"),
                        voice_description=voice.get("voice_description") or voice.get("description"),
                    )
                    if fish_desc and voice.get("seed") is not None:
                        request.seed_locked = True  # noqa: dataclass field
                    request.dedupe_base = base
                    request.reuse_done = use_cache   # “Regenerate” pays for a new take
                    request.ticket_ctx = {"kind": "line", "project_id": project_id, "line_id": line_id,
                                          "piece_index": idx, "piece_total": spoken_total, "line_sha1": line_sig,
                                          "piece_base": base, "gen_job_id": job_id}
                    self._tl.piece = {"index": idx, "total": spoken_total}
                    samples, last_rate, used_seed = self._synth_checked(request, dest, piece["spoken"], context=short_ctx)
                    self._tl.piece = None
                    if self._paid_backend():
                        try:
                            ckey = _piece_key(base, used_seed)
                            write_pcm16_mono(self._piece_cache_path(project_id, ckey), samples, last_rate)
                            if ckey != key:
                                write_pcm16_mono(cached, samples, last_rate)
                        except OSError:
                            pass
                pieces.extend(samples)
                self._tl.pieces_done.append(idx)
            if piece.get("silence_after_ms"):
                pieces.extend(silence(last_rate, int(piece["silence_after_ms"])))
        self._tl.last_rate = last_rate
        self._tl.used_seed = used_seed

    def _piece_cache_path(self, project_id: str, key: str) -> Path:
        return self.store.layout.project_dir(project_id) / "cache" / "pieces" / ("%s.wav" % key)

    def fish_request_texts(self, project_id: str, line: Dict[str, Any], character: Optional[Dict[str, Any]],
                           fish_desc: str = "") -> List[str]:
        """B4: the texts of the RunPod requests one line becomes (Drama 3 pieces, voice tag
        included) — the same split the synthesis uses, for the price dialog."""
        marked = self._line_text(line)
        if character:
            names = [character.get("name")] + [str(a) for a in (character.get("aliases") or [])]
        else:
            try:
                names = [c.get("name") for c in self.store.list_characters(project_id)]
            except Exception:  # noqa: BLE001
                names = []
        marked = strip_spoken_remarks(marked, names)
        voice = (character or {}).get("voice_profile") or {}
        params = line.get("params") or {}
        pieces = to_drama3(
            marked,
            default_instruct=params.get("instruct") or (character or {}).get("default_instruct"),
            rate=_param_rate(params, voice),
            break_mode=str(self.settings.get("runpod_fish_break_mode") or "tag"),
            stress_mode=str(self.settings.get("runpod_fish_stress_mode") or "strip"),
            split_ms=int(self.settings.get("runpod_fish_split_ms") or 700),
        )
        out = [p["text"] for p in pieces if p.get("spoken")]
        if fish_desc:
            out = [with_voice_tag(t, fish_desc) for t in out]
        return out

    def _short_context(self, project_id: str, line: Dict[str, Any], text: str) -> Optional[str]:
        """pc7 D9: the neighbouring phrase for a short line (previous speakable line of the scene,
        else the next one) — only when the setting is on."""
        if not bool(short_lines.setting(self.settings, "tts_short_line_context")) or not short_lines.is_short(text, self.settings):
            return None
        try:
            lines = self.store.list_lines(project_id, scene_id=line.get("scene_id"))
        except Exception:  # noqa: BLE001
            return None
        idx = next((i for i, x in enumerate(lines) if x.get("id") == line.get("id")), None)
        if idx is None:
            return None
        def ok(x: Dict[str, Any]) -> bool:
            t = self._line_text(x)
            return bool(x.get("character_id")) and len(short_lines.words(t)) >= 3
        for x in list(reversed(lines[:idx])) + lines[idx + 1:]:
            if ok(x):
                return self._line_text(x)
        return None

    def _generate_line(self, project_id: str, line_id: str, job_id: str, force: bool = False,
                       skip_qc: bool = False, finalize: bool = True) -> Dict[str, Any]:
        self._tl.rejected = []
        self._tl.piece = None
        self._tl.skip_qc = bool(skip_qc)
        line = self.store.get_line(project_id, line_id)
        marked = self._line_text(line)
        if not is_speakable(marked, line.get("line_type"), character_name=self._character_name(project_id, line)):
            try:
                self.store.update_line(project_id, line_id, {"status": "skipped"})
            except KeyError:
                pass
            self._log("INFO", "line %s skipped: nothing to speak" % line_id)
            return {"line_id": line_id, "skipped": True, "cache_hit": False}
        self.store.update_line(project_id, line_id, {"status": "generating"})
        self._set_state("synth")
        character = None
        if line.get("character_id"):
            try:
                character = self.store.get_character(project_id, line["character_id"])
            except KeyError:
                character = None
        # Only the speaker's own name (and aliases) can be a leading cue: “Kira. Are you
        # all right?” said by FYODOR is a vocative and must be spoken (pc-run-fixes, “Until Morning”).
        if character:
            names = [character.get("name")] + [str(a) for a in (character.get("aliases") or [])]
        else:
            try:
                names = [c.get("name") for c in self.store.list_characters(project_id)]
            except Exception:
                names = []
        marked = strip_spoken_remarks(marked, names)
        voice = (character or {}).get("voice_profile") or {}
        default_instruct = (character or {}).get("default_instruct")
        line_backend = self._backend_for(voice, project_id, job_id)
        self._line_backend = line_backend if line_backend is not self.backend else None
        fish_voice = is_fish_voice(voice) and getattr(line_backend, "name", "") == "runpod_fish"
        fish_desc = fish_description(voice) if fish_voice else ""
        if fish_voice and not fish_desc and not (voice.get("reference_audio_path") or voice.get("reference_audio")):
            raise ValueError("the Fish voice has no description — pick the voice in the library again")
        params = line.get("params") or {}
        self._short_fix = None
        short_ctx = self._short_context(project_id, line, marked)
        plan = plan_tts(
            marked,
            ellipsis_break_ms=int(self.settings.get("ellipsis_break_ms") or 400),
            default_instruct=params.get("instruct") or default_instruct,
            default_rate=_param_rate(params, voice),
        )
        mode = self._voice_mode(voice)
        lora_path = self._lora_path()
        plan_text = prepare_tts_text(plan.get("text") or "", mode=mode, lora_path=lora_path)
        utterances = []
        for utt in plan.get("utterances") or []:
            item = dict(utt)
            item["text"] = prepare_tts_text(utt.get("text") or "", mode=mode, lora_path=lora_path)
            utterances.append(item)
        drama_pieces = None
        if getattr(line_backend, "markup_native", False):
            # runpod-fish: Drama 3 reads directions/pauses/word tags from the text itself.
            drama_pieces = to_drama3(
                marked,
                default_instruct=params.get("instruct") or default_instruct,
                rate=_param_rate(params, voice),
                break_mode=str(self.settings.get("runpod_fish_break_mode") or "tag"),
                stress_mode=str(self.settings.get("runpod_fish_stress_mode") or "strip"),
                split_ms=int(self.settings.get("runpod_fish_split_ms") or 700),
            )
            if fish_desc:
                # Fish voice from the library: its description leads every request.
                for piece in drama_pieces:
                    if piece.get("spoken"):
                        piece["text"] = with_voice_tag(piece["text"], fish_desc)
            # The cache key must change with any markup change the model hears.
            plan_text = "\n".join("%s|%d" % (p["text"], p["silence_after_ms"]) for p in drama_pieces) or plan_text
        seed = line.get("seed")
        if seed is None:
            seed = voice.get("seed")
        if seed is None:
            seed = params.get("seed")
        backend_name = line_backend.name
        model_id = ""
        resolver = getattr(line_backend, "resolved_model_id", None)
        if callable(resolver):
            model_id = resolver(voice.get("mode") or voice.get("voice_mode"))
        elif isinstance(line_backend, QwenTTS):
            # Backend from an older build without resolved_model_id: do not fail the job.
            model_id = str(getattr(line_backend, "model_id", "") or "")
        key = key_for_line(
            text=plan_text,
            instruct=plan.get("instruct"),
            rate=plan.get("rate"),
            seed=seed,
            voice=voice,
            backend=backend_name,
            model_id=model_id,
            temperature=params.get("temperature", voice.get("temperature")),
            top_p=params.get("top_p", voice.get("top_p")),
            sample_rate=int(self.settings.get("sample_rate") or 24000),
            language=voice.get("language") or self.settings.get("language") or "Russian",
        )
        # pc-run-fixes #3a: every generation is seeded.  Without an explicit seed the seed
        # is derived from the cache key (text, voice, model, params), so the same job
        # always produces the same take and the cache key itself is unchanged.
        gen_seed = int(seed) if seed is not None else (int(key[:8], 16) & 0x7FFFFFFF)
        # pc-run-fixes-6 (do_utra #1): pressing “Voice” again on a bad line gave the very same
        # 3 bad takes (seed from the text, retries at fixed offsets). The first synthesis of a
        # line stays deterministic; every later real synthesis (cache bypassed) starts from a new
        # base seed derived from the run number, recorded on the take.
        gen_run = int(params.get("gen_runs") or 0)
        first_seed = gen_seed
        layout = self.store.layout
        ref_path = _ref_audio(voice, layout, project_id)
        backend_voice = _voice_with_resolved_ref(voice, ref_path)
        cache_dir = layout.project_cache(project_id)
        audio_dir = layout.project_audio(project_id)
        cache_dir.mkdir(parents=True, exist_ok=True)
        audio_dir.mkdir(parents=True, exist_ok=True)
        rel_cached = "cache/tts/%s.wav" % key
        cached = None if force else self.store.cache_get(project_id, key)
        dest = layout.project_dir(project_id) / rel_cached
        cache_hit = False
        sample_rate = int(self.settings.get("sample_rate") or 24000)
        if cached and (layout.project_dir(project_id) / cached["rel_path"]).is_file() and not force:
            dest = layout.project_dir(project_id) / cached["rel_path"]
            cache_hit = True
            duration = int(cached["duration_ms"])
            sample_rate = int(cached["sample_rate"])
        else:
            # Generate each utterance, concatenate with planned silences.
            from localplaytts.audio.wavutil import concat as wav_concat

            # A Fish library voice: the seed IS the voice — keep it on re-voice.
            # The line's own seed is the user's deliberate choice: same seed → same take, always.
            locked = line.get("seed") is not None or (fish_desc and voice.get("seed") is not None)
            gen_seed = first_seed if locked else revoice_seed(first_seed, gen_run)
            resume_seed = params.get("fish_resume_seed")
            resumed = False
            if drama_pieces is not None and resume_seed is not None and not locked:
                resumed = True
                # pc-run-fixes-10 B3: the last paid run of this line broke off (network, HTTP,
                # restart) — same seed again, so the pieces already paid for come from the cache
                gen_seed = int(resume_seed)
            params = dict(params)
            params["gen_runs"] = gen_run + 1
            try:
                # persisted now, so a run that ends in “rejected” counts too (status stays «generating»:
                # a params patch alone would flip it to «stale» — pc10 restart recovery needs it)
                self.store.update_line(project_id, line_id, {"params": params, "status": "generating"})
            except KeyError:
                pass

            pieces: List[int] = []
            last_rate = sample_rate
            used_seed = gen_seed
            if drama_pieces is not None:
                if ref_path is None and not fish_desc:
                    warn_key = (job_id, (character or {}).get("id"))
                    if warn_key not in self._noref_warned:
                        self._noref_warned.add(warn_key)
                        self._log("WARN", "RunPod/Drama 3: character “%s” has no voice reference — the timbre will be "
                                  "random from line to line; set a clone on the character card"
                                  % ((character or {}).get("name") or "no name"))
                if not drama_pieces:
                    raise ValueError("no speakable text remained after markup")
                spoken_total = sum(1 for p in drama_pieces if p.get("spoken"))
                spoken_idx = -1
                voice_sig = json.dumps({"desc": fish_desc, "ref": str(ref_path or ""),
                                        "ref_sha": _file_sha1(ref_path), "vseed": voice.get("seed"),
                                        "t": params.get("temperature", voice.get("temperature")),
                                        "p": params.get("top_p", voice.get("top_p")), "sr": sample_rate,
                                        "ep": str(self.settings.get("runpod_fish_endpoint_id") or "")},
                                       sort_keys=True, ensure_ascii=False)
                line_sig = self.line_sig(project_id, line)
                try:
                    self._synth_fish_pieces(project_id, line_id, job_id, drama_pieces, spoken_total, voice_sig,
                                            line_sig, gen_seed, params, voice, backend_voice, sample_rate, ref_path,
                                            fish_desc, dest, short_ctx, pieces, use_cache=(not force) or resumed)
                except SynthesisQualityError:
                    raise
                except Exception:
                    # B3: remember the seed — the next run reuses the pieces already paid for
                    try:
                        cur = dict(self.store.get_line(project_id, line_id).get("params") or {})
                        cur["fish_resume_seed"] = gen_seed
                        cur["fish_resume_done"] = list(getattr(self._tl, "pieces_done", None) or [])
                        self.store.update_line(project_id, line_id, {"params": cur})
                    except (KeyError, ValueError):
                        pass
                    raise
                last_rate = getattr(self._tl, "last_rate", None) or last_rate
                used_seed = getattr(self._tl, "used_seed", None) or used_seed
                params.pop("fish_resume_seed", None)
                params.pop("fish_resume_done", None)
            elif not utterances:
                request = TTSRequest(
                    text=plan_text or " ",
                    instruct=plan.get("instruct"),
                    rate=plan.get("rate"),
                    seed=gen_seed,
                    temperature=params.get("temperature", voice.get("temperature")),
                    top_p=params.get("top_p", voice.get("top_p")),
                    language=voice.get("language") or "Russian",
                    speaker=voice.get("qwen_speaker"),
                    voice_profile=backend_voice,
                    sample_rate=sample_rate,
                    reference_audio=ref_path,
                    reference_transcript=voice.get("reference_transcript"),
                    voice_description=voice.get("voice_description") or voice.get("description"),
                )
                samples, last_rate, used_seed = self._synth_checked(request, dest, plan_text, context=short_ctx)
                pieces.extend(samples)
            else:
                for utt in utterances:
                    if utt["text"]:
                        request = TTSRequest(
                            text=utt["text"],
                            instruct=plan.get("instruct"),
                            rate=utt.get("rate") or plan.get("rate"),
                            seed=gen_seed,
                            temperature=params.get("temperature", voice.get("temperature")),
                            top_p=params.get("top_p", voice.get("top_p")),
                            language=voice.get("language") or "Russian",
                            speaker=voice.get("qwen_speaker"),
                            voice_profile=backend_voice,
                            sample_rate=sample_rate,
                            reference_audio=ref_path,
                            reference_transcript=voice.get("reference_transcript"),
                            voice_description=voice.get("voice_description") or voice.get("description"),
                        )
                        samples, last_rate, used_seed = self._synth_checked(request, dest, utt["text"], context=short_ctx)
                        pieces.extend(samples)
                    if utt.get("silence_after_ms"):
                        pieces.extend(silence(last_rate, int(utt["silence_after_ms"])))
            # pc8: lines of a batch run in parallel and two lines with the same spoken text share
            # the cache file — write to a private temp file, then replace atomically.
            out_tmp = dest.with_name("%s.%s.out.part.wav" % (dest.stem, uuid.uuid4().hex[:8]))
            write_pcm16_mono(out_tmp, pieces, last_rate)
            os.replace(out_tmp, dest)
            sample_rate = last_rate
            duration = duration_ms(dest)
            self.store.cache_put(
                project_id, key, rel_cached, duration, sample_rate,
                params={"plan": plan, "seed": seed, "gen_seed": used_seed, "voice": voice},
                line_id=line_id, job_id=job_id,
            )

        packet = {
            "line_id": line_id, "project_id": project_id, "job_id": job_id,
            "dest": str(dest), "duration": duration, "cache_hit": cache_hit,
            "params": params, "line": line, "voice": voice, "plan": plan,
            "seed": seed, "gen_seed": gen_seed, "used_seed": used_seed if not cache_hit else None,
            "gen_run": gen_run, "backend_name": backend_name, "key": key,
            "qc_text": plan_text or marked, "skip_qc": bool(skip_qc), "finalized": False,
        }
        if not finalize:
            return packet
        return self._finalize_generated_line(packet)

    def _finalize_generated_line(self, packet: Dict[str, Any]) -> Dict[str, Any]:
        project_id, line_id, job_id = packet["project_id"], packet["line_id"], packet["job_id"]
        dest = Path(packet["dest"])
        duration = int(packet["duration"])
        cache_hit = bool(packet["cache_hit"])
        params = dict(packet["params"] or {})
        line, voice, plan = packet["line"], packet["voice"], packet["plan"]
        seed, gen_seed, used_seed = packet["seed"], packet["gen_seed"], packet.get("used_seed")
        gen_run, backend_name, key = packet["gen_run"], packet["backend_name"], packet["key"]
        layout = self.store.layout
        # Copy the current line audio into a versioned audio/clips/<line_id>_<job>.wav.
        # ui-integration: a new path per generation lets the timeline engine / browser cache
        # (keyed by clip id + audio_path) pick up a regenerated take instead of the stale one.
        version = (str(job_id or "") or key)[:8]
        current_rel = "audio/clips/%s_%s.wav" % (line_id, version)
        current_path = layout.project_dir(project_id) / current_rel
        if dest.resolve() != current_path.resolve():
            current_path.parent.mkdir(parents=True, exist_ok=True)
            current_path.write_bytes(dest.read_bytes())
        stored_params = dict(params)
        stored_params["duration_sec"] = max(0.001, duration / 1000.0)
        stored_params["last_seed"] = seed if seed is not None else gen_seed
        if not cache_hit and used_seed is not None:
            stored_params["gen_seed"] = used_seed
        # pc-run-fixes-6: keep the last MAX_TAKES takes (newest first) so an earlier good one can
        # be picked again (POST .../lines/{id}/takes/select); older files are removed as before.
        stored_params["takes"] = self._update_takes(
            project_id, line_id, line, params, current_rel,
            {"audio_path": current_rel, "duration_sec": stored_params["duration_sec"],
             "seed": stored_params.get("gen_seed", stored_params["last_seed"]),
             "run": (gen_run + 1) if not cache_hit else None,
             "created_at": utcnow_iso(), "mode": self._voice_mode(voice),
             "speaker": voice.get("qwen_speaker") or None, "voice_ref": voice.get("voice_ref") or None,
             # pc7 D6: what this take is (shown in “Takes”)
             "source": "cache" if cache_hit else "generation", "engine": backend_name,
             "rate": plan.get("rate"),
             "voice_name": voice.get("voice_name") or voice.get("fish_voice_id") or voice.get("qwen_speaker") or None})
        # pc7: which editor voice version made this take (“made with an old voice version” badge)
        if voice.get("voice_ref"):
            stored_params["voice_ref"] = voice.get("voice_ref")
        else:
            stored_params.pop("voice_ref", None)
        if getattr(self, "_short_fix", None) and not cache_hit:
            stored_params["short_fix"] = self._short_fix
        elif not cache_hit:
            stored_params.pop("short_fix", None)
        stored_params.pop("tts_error", None)
        stored_params.pop("tts_check", None)
        stored_params.pop("tts_pending", None)
        updated = self.store.update_line(
            project_id, line_id,
            {
                "audio_path": current_rel,
                "status": "ready",
                "seed": seed,
                "tts_plan": plan,
                "params": stored_params,
            },
        )
        try:
            self.store.upsert_line_clip(project_id, updated, duration_sec=max(0.001, duration / 1000.0))
        except Exception:
            pass
        packet["finalized"] = True
        packet["audio_path"] = current_rel
        packet["duration_ms"] = duration
        return {"line_id": line_id, "audio_path": current_rel, "duration_ms": duration, "cache_hit": cache_hit}

    def _qc_and_finalize_packet(self, packet: Dict[str, Any]) -> Dict[str, Any]:
        """Quality check on the ASR worker, then write the clip. Used by prefetch so /run is already done."""
        if packet.get("skipped"):
            return packet
        if not packet.get("cache_hit"):
            dest = Path(packet["dest"])
            text = str(packet.get("qc_text") or "")
            enabled = bool(validate_setting(self.settings, "tts_validate_enabled"))
            if enabled and text.strip() and dest.is_file():
                self._tl.ctx = (packet["project_id"], packet["job_id"], getattr(self._tl, "states_snapshot", {}) or {})
                self._set_state("check", packet["line_id"])
                samples, rate = read_pcm16_mono(dest)
                with self._asr_lock:
                    verdict = validate_utterance(text, samples, rate, self.settings)
                for note in verdict.notes:
                    self._log("WARN", note)
                if not verdict.ok:
                    raise SynthesisQualityError(
                        "%s Attempts: 1. Try another seed/voice or toggle the accelerations "
                        "in Settings → Qwen." % (verdict.reason or ""),
                        [dict(verdict.as_dict())],
                    )
        return self._finalize_generated_line(packet)

    def _run_fish_prefetch(self, fish_ids, process, project_id, job_id, force, lock, counters,
                           produced, quality_errors, line_errors, not_sent, stop, states, npref: int) -> None:
        """Keep ≤ N /run in flight. ASR/clip writes run on a single worker and do not take a slot."""
        gen_ex = ThreadPoolExecutor(max_workers=max(1, npref), thread_name_prefix="fish-submit")
        qc_ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fish-qc")
        pending = list(fish_ids)
        in_gen: Dict[Any, str] = {}
        in_qc: Dict[Any, str] = {}

        def apply_success(result: Dict[str, Any], line_id: str) -> None:
            with lock:
                if result.get("cache_hit"):
                    counters["cache_hits"] += 1
                if result.get("skipped"):
                    state = "skipped"
                else:
                    state = "ready"
                    counters["ok"] += 1
                    if result.get("line_id"):
                        produced.append(result["line_id"])
            # finish_line is closed over in _run_job_lines — call via process's twin
            self._tl.ctx = (project_id, job_id, states)
            with lock:
                counters["finished"] += 1
                fin = counters["finished"]
            self._set_state(state, line_id)
            self.store.update_job(project_id, job_id, progress=min(1.0, fin / max(1, len(fish_ids))),
                                  produced_clip_ids=list(produced), cache_hits=counters["cache_hits"],
                                  message=self._prefetch_progress(counters, quality_errors, line_errors, fish_ids))

        def apply_failure(line_id: str, exc: BaseException) -> None:
            # Reuse process() error handling by calling process only for leftover? Handle here.
            if isinstance(exc, SynthesisQualityError):
                exc = self._with_reference_hint(project_id, line_id, exc)
                with lock:
                    quality_errors.append((line_id, str(exc)))
                self._mark_quality_error(project_id, line_id, exc)
                self._prefetch_finish_line(project_id, job_id, states, counters, produced, quality_errors,
                                           line_errors, fish_ids, line_id, "bad")
                return
            if isinstance(exc, RunpodSpendLimitError):
                # Stacked official reserves can trip the cap while other /run are
                # still in flight. Requeue and only freeze the job when nothing is
                # left to settle.
                with lock:
                    if in_gen:
                        pending.insert(0, line_id)
                        stop["limit_hold"] = str(exc)
                    else:
                        if not stop["limit"]:
                            stop["limit"] = str(exc)
                        not_sent.append(line_id)
                self._log("WARN", str(exc))
                return
            if isinstance(exc, RunpodFishError):
                if exc.code == "CANCELLED" and self._cancel_requested(project_id, job_id):
                    with lock:
                        stop["cancelled"] = True
                        not_sent.append(line_id)
                    return
                if isinstance(exc, RunpodFatalError):
                    text = str(exc)
                    with lock:
                        first = stop["fatal"] is None
                        if first:
                            stop["fatal"] = text
                        line_errors.append((line_id, text))
                    self._mark_line_error(project_id, line_id, text)
                    if first:
                        self._log("ERROR", text)
                    self._prefetch_finish_line(project_id, job_id, states, counters, produced, quality_errors,
                                               line_errors, fish_ids, line_id, "error")
                    return
                text = readable_error(exc)
                with lock:
                    line_errors.append((line_id, text))
                self._mark_line_error(project_id, line_id, text)
                self._log("ERROR", "line %s: %s" % (line_id, text))
                self._prefetch_finish_line(project_id, job_id, states, counters, produced, quality_errors,
                                           line_errors, fish_ids, line_id, "error")
                return
            if isinstance(exc, CUDAOOMError) or is_cuda_oom(exc):
                try:
                    self.store.update_line(project_id, line_id, {"status": "error"})
                except KeyError:
                    pass
                raise CUDAOOMError(OOM_HINT) from exc
            text = readable_error(exc)
            with lock:
                line_errors.append((line_id, text))
            self._mark_line_error(project_id, line_id, text)
            self._log("ERROR", "line %s: %s" % (line_id, text))
            self._prefetch_finish_line(project_id, job_id, states, counters, produced, quality_errors,
                                       line_errors, fish_ids, line_id, "error")

        def start_more() -> None:
            if stop.get("limit_hold") and not in_gen:
                # in-flight /run settled — try again with a fact-based reserve
                stop["limit_hold"] = None
            while len(in_gen) < npref and pending:
                if stop["cancelled"] or stop["fatal"] or stop["limit"] or self._cancel_requested(project_id, job_id):
                    if self._cancel_requested(project_id, job_id):
                        stop["cancelled"] = True
                    while pending:
                        with lock:
                            not_sent.append(pending.pop(0))
                    return
                if stop.get("limit_hold"):
                    return
                lid = pending.pop(0)
                fut = gen_ex.submit(self._generate_line, project_id, lid, job_id, force, True, False)
                in_gen[fut] = lid

        try:
            start_more()
            while in_gen or in_qc or pending:
                if stop["cancelled"] and not in_gen:
                    break
                waitables = list(in_gen) + (list(in_qc) if not stop["cancelled"] else [])
                if not waitables:
                    start_more()
                    if not in_gen and (stop["cancelled"] or not in_qc):
                        break
                    if not in_gen and not in_qc and not pending:
                        break
                    continue
                finished, _ = wait(waitables, timeout=0.1, return_when=FIRST_COMPLETED)
                if self._cancel_requested(project_id, job_id):
                    stop["cancelled"] = True
                if not finished:
                    start_more()
                    continue
                for fut in finished:
                    if fut in in_gen:
                        lid = in_gen.pop(fut)
                        try:
                            packet = fut.result()
                        except Exception as exc:  # noqa: BLE001
                            apply_failure(lid, exc)
                        else:
                            if packet.get("skipped"):
                                apply_success(packet, lid)
                            elif stop["cancelled"]:
                                with lock:
                                    not_sent.append(lid)
                            else:
                                in_qc[qc_ex.submit(self._qc_and_finalize_packet, packet)] = lid
                        start_more()
                    elif fut in in_qc:
                        lid = in_qc.pop(fut)
                        try:
                            result = fut.result()
                        except Exception as exc:  # noqa: BLE001
                            apply_failure(lid, exc)
                        else:
                            apply_success(result, lid)
        finally:
            gen_ex.shutdown(wait=True)
            qc_ex.shutdown(wait=not stop["cancelled"])

    def _prefetch_progress(self, counters, quality_errors, line_errors, fish_ids) -> str:
        bad = len(quality_errors) + len(line_errors)
        extra = (", reject/error: %d" % bad) if bad else ""
        return "%d of %d done%s%s" % (counters["ok"], len(fish_ids), extra, self._spend_suffix())

    def _prefetch_finish_line(self, project_id, job_id, states, counters, produced, quality_errors,
                              line_errors, fish_ids, line_id, state) -> None:
        with threading.Lock():
            pass
        counters["finished"] += 1
        fin = counters["finished"]
        self._tl.ctx = (project_id, job_id, states)
        self._set_state(state, line_id)
        self.store.update_job(project_id, job_id, progress=min(1.0, fin / max(1, len(fish_ids))),
                              produced_clip_ids=list(produced), cache_hits=counters["cache_hits"],
                              message=self._prefetch_progress(counters, quality_errors, line_errors, fish_ids))
