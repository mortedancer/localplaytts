from __future__ import annotations

import asyncio
import threading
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
from localplaytts.tts.validate import retry_seed, setting as validate_setting, validate_utterance
from localplaytts.tts.fish_markup import to_drama3
from localplaytts.tts.runpod_fish import RunpodFatalError, build_runpod_backend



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
        return first or "Qwen недоступен"
    if isinstance(exc, FileNotFoundError):
        return "Файл не найден: %s" % (getattr(exc, "filename", None) or first)
    hint = ""
    low = raw.lower()
    if "deterministic" in low or "_unsafe_index" in low:
        hint = " Выключите «Детерминированный режим torch» в Настройки → Общие → Синтез Qwen."
    return "Ошибка синтеза (%s): %s.%s Остальные реплики синтезированы." % (
        type(exc).__name__, first.rstrip(".") or "без текста", hint)


def lora_enabled(settings: Dict[str, Any]) -> bool:
    """pc-run-fixes #3a: Stress LoRA on/off switch (path stays saved when off)."""
    return settings.get("qwen_stress_lora_enabled", True) not in (False, 0, "0", "false", "no")


def build_backend(settings: Dict[str, Any], layout: Any = None, key_provider: Any = None) -> TTSBackend:
    kind = (settings.get("tts_backend") or "mock").lower()
    if kind == "runpod_fish":
        # runpod-fish: paid remote GPU; key from data/secrets/runpod_key (never in settings).
        return build_runpod_backend(settings, layout=layout, key_provider=key_provider)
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


class GenerationQueue:
    """Single-worker asyncio queue (concurrent TTS would spike VRAM)."""

    def __init__(self, store: AppStore, backend: TTSBackend, settings: Dict[str, Any]):
        self.store = store
        self.backend = backend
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

    def logs(self) -> List[Dict[str, Any]]:
        return list(self._logs)

    def pause(self) -> Dict[str, Any]:
        self._paused = True
        ev = self._resume_event
        if ev is not None:
            ev.clear()
        self._log("INFO", "Очередь приостановлена")
        return self.state()

    def resume(self) -> Dict[str, Any]:
        self._paused = False
        ev = self._resume_event
        if ev is not None:
            ev.set()
        self._log("INFO", "Очередь продолжена")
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

        A quiet reference (СОНЯ, −36.5 dBFS) made the clone return 0.16 s of silence for every
        line; the error only said «слишком короткий / почти тишина»."""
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
        name = ch.get("name") or "персонаж"
        voice = ch.get("voice_profile") or {}
        ref = _ref_audio(voice, self.store.layout, project_id)
        ref_warn: List[str] = []
        if ref is not None and Path(ref).is_file():
            try:
                ref_warn = refcheck.check_file(Path(ref))["warnings"]
            except (ValueError, OSError):
                ref_warn = ["референс не читается как WAV"]
        cloned = ref is not None or self._voice_mode(voice) in {"clone", "base", "base_clone"}
        where = "профиль персонажа «%s» → «Референсная аудиозапись»" % name
        if ref_warn:
            hint = "%s Проверьте референс голоса (%s): %s." % (
                ("Уже %d реплик «%s» подряд — тишина." % (n, name)) if n >= 2 else "Все попытки — тишина.",
                where, "; ".join(ref_warn))
        elif n >= 2:
            hint = ("Уже %d реплик персонажа «%s» подряд — тишина. Проверьте %s (%s)."
                    % (n, name, "референс голоса" if cloned else "голос персонажа", where))
        elif cloned:
            hint = ("Все попытки — тишина. Если так у всех реплик «%s», проверьте референс голоса (%s)."
                    % (name, where))
        else:
            return exc
        if n >= 2 or ref_warn:
            self._log("WARN", "«%s»: %s" % (name, hint))
        return SynthesisQualityError("%s %s" % (exc, hint), attempts)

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
            self._log("INFO", "пропущено строк без произносимого текста: %s" % len(skipped_ids))
        if not speakable_ids:
            job = self.store.add_job(project_id, scope=scope, target_ids=skipped_ids or line_ids, force=force)
            self.store.update_job(
                project_id, job["id"],
                status="done",
                progress=1.0,
                finished_at=utcnow_iso(),
                produced_clip_ids=[],
                message="пропущено: нечего произносить",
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
            raise ValueError("неизвестный scope «%s»: допустимо %s" % (scope, ", ".join(GENERATE_SCOPES)))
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
            if hasattr(self.backend, "end_job"):
                try:
                    final = self.store.get_job(project_id, job_id).get("status") or "done"
                except KeyError:
                    final = "done"
                self.backend.end_job(job_id, status=final)

    def _run_job_lines(self, project_id: str, job_id: str, job: Dict[str, Any]) -> None:
        line_ids = job.get("target_ids") or []
        total = max(1, len(line_ids))
        produced: List[str] = []
        quality_errors: List[tuple] = []
        line_errors: List[tuple] = []
        cache_hits = 0
        try:
            for index, line_id in enumerate(line_ids):
                job = self.store.get_job(project_id, job_id)
                if job.get("cancel_requested"):
                    self.store.update_job(
                        project_id, job_id,
                        status="cancelled",
                        finished_at=utcnow_iso(),
                        progress=index / total,
                        produced_clip_ids=produced,
                        cache_hits=cache_hits,
                    )
                    return
                try:
                    result = self._generate_line(project_id, line_id, job_id, force=bool(job.get("force")))
                except SynthesisQualityError as exc:
                    exc = self._with_reference_hint(project_id, line_id, exc)
                    quality_errors.append((line_id, str(exc)))
                    self._mark_quality_error(project_id, line_id, exc)
                    self.store.update_job(
                        project_id, job_id, progress=(index + 1) / total,
                        message="line %s/%s (брак: %d)" % (index + 1, total, len(quality_errors)),
                    )
                    continue
                except RunpodFatalError as exc:
                    # runpod-fish: spending limit / no key / wrong endpoint / no weights — every
                    # next line would fail the same way (or cost money): stop here, readable.
                    text = str(exc)
                    self._mark_line_error(project_id, line_id, text)
                    rest = line_ids[index + 1:]
                    for lid in rest:
                        try:
                            if (self.store.get_line(project_id, lid) or {}).get("status") == "queued":
                                self._mark_line_error(project_id, lid, "не синтезировано: " + text)
                        except KeyError:
                            pass
                    self._log("ERROR", text)
                    spend = self.backend.job_spend() if hasattr(self.backend, "job_spend") else {}
                    self.store.update_job(
                        project_id, job_id,
                        status="error",
                        progress=(index + 1) / total,
                        finished_at=utcnow_iso(),
                        produced_clip_ids=produced,
                        cache_hits=cache_hits,
                        message="остановлено на строке %d из %d; Runpod ≈ $%.4f" % (
                            index + 1, len(line_ids), float(spend.get("usd") or 0.0)),
                        error=text,
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    if isinstance(exc, CUDAOOMError) or is_cuda_oom(exc):
                        # Out of GPU memory affects every next line: stop the job.
                        try:
                            self.store.update_line(project_id, line_id, {"status": "error"})
                        except KeyError:
                            pass
                        raise CUDAOOMError(OOM_HINT) from exc
                    # pc-run-fixes-2 #1: one failing line no longer kills the job with a raw
                    # torch trace — the line gets a readable error, the rest is synthesized.
                    text = readable_error(exc)
                    line_errors.append((line_id, text))
                    self._mark_line_error(project_id, line_id, text)
                    self._log("ERROR", "строка %s: %s" % (line_id, text))
                    self.store.update_job(
                        project_id, job_id, progress=(index + 1) / total,
                        message="line %s/%s (ошибок: %d)" % (index + 1, total, len(line_errors) + len(quality_errors)),
                    )
                    continue
                self._reset_silent_streak(project_id, line_id)
                if result.get("cache_hit"):
                    cache_hits += 1
                if result.get("line_id") and not result.get("skipped"):
                    produced.append(result["line_id"])
                self.store.update_job(
                    project_id, job_id,
                    progress=(index + 1) / total,
                    produced_clip_ids=produced,
                    cache_hits=cache_hits,
                    message="line %s/%s%s" % (index + 1, total, self._spend_suffix()),
                )
            if quality_errors or line_errors:
                parts = []
                if line_errors:
                    first_id, first_msg = line_errors[0]
                    parts.append("Ошибка синтеза в %d репл. (первая %s): %s" % (len(line_errors), first_id, first_msg))
                if quality_errors:
                    first_id, first_msg = quality_errors[0]
                    parts.append("Брак синтеза в %d репл. (первая %s): %s" % (len(quality_errors), first_id, first_msg))
                bad = len(quality_errors) + len(line_errors)
                self.store.update_job(
                    project_id, job_id,
                    status="error",
                    progress=1.0,
                    finished_at=utcnow_iso(),
                    produced_clip_ids=produced,
                    cache_hits=cache_hits,
                    message="готово, с ошибками: %d из %d (остальные синтезированы)%s" % (
                        bad, len(line_ids), self._spend_suffix()),
                    error=" | ".join(parts),
                )
                return
            self.store.update_job(
                project_id, job_id,
                status="done",
                progress=1.0,
                finished_at=utcnow_iso(),
                produced_clip_ids=produced,
                cache_hits=cache_hits,
                message="ok" + self._spend_suffix(),
            )
        except Exception as exc:  # noqa: BLE001
            oom = isinstance(exc, CUDAOOMError) or is_cuda_oom(exc)
            self.store.update_job(
                project_id, job_id,
                status="error",
                error=OOM_HINT if oom else ("%s: %s" % (type(exc).__name__, exc)),
                finished_at=utcnow_iso(),
                produced_clip_ids=produced,
                cache_hits=cache_hits,
            )

    def _spend_suffix(self) -> str:
        """runpod-fish: « · Runpod ≈ $0.0123 из $1.00» for job messages (empty for local backends)."""
        if not hasattr(self.backend, "job_spend"):
            return ""
        spend = self.backend.job_spend() or {}
        if not spend.get("requests"):
            return ""
        return " · Runpod ≈ $%.4f из $%g" % (float(spend.get("usd") or 0.0), float(spend.get("limit") or 0.0))

    def _mark_line_error(self, project_id: str, line_id: str, text: str) -> None:
        try:
            line = self.store.get_line(project_id, line_id)
            params = dict(line.get("params") or {})
            params["tts_error"] = text
            params.pop("tts_check", None)
            self.store.update_line(project_id, line_id, {"status": "error", "params": params})
        except KeyError:
            pass

    def _mark_quality_error(self, project_id: str, line_id: str, exc: "SynthesisQualityError") -> None:
        try:
            line = self.store.get_line(project_id, line_id)
            params = dict(line.get("params") or {})
            params["tts_error"] = str(exc)
            params["tts_check"] = exc.attempts
            self.store.update_line(project_id, line_id, {"status": "error", "params": params})
        except KeyError:
            pass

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

    def _synth_checked(self, request: TTSRequest, dest: Path, text: str):
        """Generate one utterance; retry with other seeds while the result looks broken.

        pc-run-fixes #3b: a too short / too long / too quiet / mostly silent result is
        never accepted.  After ``tts_retry_attempts`` extra tries a SynthesisQualityError
        with a readable reason is raised and the line gets status ``error``.
        """
        enabled = bool(validate_setting(self.settings, "tts_validate_enabled"))
        retries = max(0, int(validate_setting(self.settings, "tts_retry_attempts")))
        base_seed = int(request.seed or 0)
        verdict = None
        attempts = []
        for attempt in range(retries + 1 if enabled else 1):
            request.seed = retry_seed(base_seed, attempt)
            tmp = dest.with_suffix(".part.wav")
            result = self.backend.generate(request, tmp)
            samples, rate = read_pcm16_mono(result.path)
            try:
                tmp.unlink()
            except OSError:
                pass
            if not enabled:
                return samples, rate, request.seed
            verdict = validate_utterance(text, samples, rate, self.settings, rate=request.rate)
            for note in verdict.notes:  # pc-run-fixes-4: e.g. garble ASR failed — say so
                self._log("WARN", note)
            attempts.append(dict(verdict.as_dict(), seed=request.seed))
            if verdict.ok:
                if attempt:
                    self._log("INFO", "повтор %d (seed %d) дал нормальный результат" % (attempt, request.seed))
                return samples, rate, request.seed
            self._log("WARN", "попытка %d/%d: %s" % (attempt + 1, retries + 1, verdict.reason))
        raise SynthesisQualityError(
            "%s Попыток: %d. Попробуйте другой seed/голос или включите/выключите ускорения "
            "в Настройки → Qwen." % (verdict.reason if verdict else "", retries + 1),
            attempts,
        )

    def _generate_line(self, project_id: str, line_id: str, job_id: str, force: bool = False) -> Dict[str, Any]:
        line = self.store.get_line(project_id, line_id)
        marked = self._line_text(line)
        if not is_speakable(marked, line.get("line_type"), character_name=self._character_name(project_id, line)):
            try:
                self.store.update_line(project_id, line_id, {"status": "skipped"})
            except KeyError:
                pass
            self._log("INFO", "строка %s пропущена: нечего произносить" % line_id)
            return {"line_id": line_id, "skipped": True, "cache_hit": False}
        self.store.update_line(project_id, line_id, {"status": "generating"})
        character = None
        if line.get("character_id"):
            try:
                character = self.store.get_character(project_id, line["character_id"])
            except KeyError:
                character = None
        # Only the speaker's own name (and aliases) can be a leading cue: «Соня. Ты в
        # порядке?» said by АСТРОВ is a vocative and must be spoken (pc-run-fixes).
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
        params = line.get("params") or {}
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
        if getattr(self.backend, "markup_native", False):
            # runpod-fish: Drama 3 reads directions/pauses/word tags from the text itself.
            drama_pieces = to_drama3(
                marked,
                default_instruct=params.get("instruct") or default_instruct,
                rate=_param_rate(params, voice),
                break_mode=str(self.settings.get("runpod_fish_break_mode") or "tag"),
                stress_mode=str(self.settings.get("runpod_fish_stress_mode") or "strip"),
                split_ms=int(self.settings.get("runpod_fish_split_ms") or 700),
            )
            # The cache key must change with any markup change the model hears.
            plan_text = "\n".join("%s|%d" % (p["text"], p["silence_after_ms"]) for p in drama_pieces) or plan_text
        seed = line.get("seed")
        if seed is None:
            seed = voice.get("seed")
        if seed is None:
            seed = params.get("seed")
        backend_name = self.backend.name
        model_id = ""
        resolver = getattr(self.backend, "resolved_model_id", None)
        if callable(resolver):
            model_id = resolver(voice.get("mode") or voice.get("voice_mode"))
        elif isinstance(self.backend, QwenTTS):
            # Backend from an older build without resolved_model_id: do not fail the job.
            model_id = str(getattr(self.backend, "model_id", "") or "")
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

            pieces: List[int] = []
            last_rate = sample_rate
            used_seed = gen_seed
            if drama_pieces is not None:
                if ref_path is None:
                    warn_key = (job_id, (character or {}).get("id"))
                    if warn_key not in self._noref_warned:
                        self._noref_warned.add(warn_key)
                        self._log("WARN", "Runpod/Drama 3: у персонажа «%s» нет референса голоса — тембр будет "
                                  "случайным от реплики к реплике; задайте клон в карточке персонажа"
                                  % ((character or {}).get("name") or "без имени"))
                if not drama_pieces:
                    raise ValueError("после разметки не осталось произносимого текста")
                for piece in drama_pieces:
                    if piece["spoken"]:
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
                        samples, last_rate, used_seed = self._synth_checked(request, dest, piece["spoken"])
                        pieces.extend(samples)
                    if piece.get("silence_after_ms"):
                        pieces.extend(silence(last_rate, int(piece["silence_after_ms"])))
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
                samples, last_rate, used_seed = self._synth_checked(request, dest, plan_text)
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
                        samples, last_rate, used_seed = self._synth_checked(request, dest, utt["text"])
                        pieces.extend(samples)
                    if utt.get("silence_after_ms"):
                        pieces.extend(silence(last_rate, int(utt["silence_after_ms"])))
            write_pcm16_mono(dest, pieces, last_rate)
            sample_rate = last_rate
            duration = duration_ms(dest)
            self.store.cache_put(
                project_id, key, rel_cached, duration, sample_rate,
                params={"plan": plan, "seed": seed, "gen_seed": used_seed, "voice": voice},
                line_id=line_id, job_id=job_id,
            )

        # Copy the current line audio into a versioned audio/clips/<line_id>_<job>.wav.
        # ui-integration: a new path per generation lets the timeline engine / browser cache
        # (keyed by clip id + audio_path) pick up a regenerated take instead of the stale one.
        version = (str(job_id or "") or key)[:8]
        current_rel = "audio/clips/%s_%s.wav" % (line_id, version)
        current_path = layout.project_dir(project_id) / current_rel
        if dest.resolve() != current_path.resolve():
            current_path.parent.mkdir(parents=True, exist_ok=True)
            current_path.write_bytes(dest.read_bytes())
        self._drop_previous_take(project_id, line_id, line.get("audio_path"), current_rel)
        stored_params = dict(params)
        stored_params["duration_sec"] = max(0.001, duration / 1000.0)
        stored_params["last_seed"] = seed if seed is not None else gen_seed
        if not cache_hit:
            stored_params["gen_seed"] = used_seed
        stored_params.pop("tts_error", None)
        stored_params.pop("tts_check", None)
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
        return {"line_id": line_id, "audio_path": current_rel, "duration_ms": duration, "cache_hit": cache_hit}
