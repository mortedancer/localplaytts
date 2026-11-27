from __future__ import annotations

import logging
import threading

import os
from contextlib import asynccontextmanager
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from localplaytts import APP_NAME, APP_TITLE_RU, DEFAULT_HOST, DEFAULT_PORT, __version__
from localplaytts.config import Settings
from localplaytts.export import bundle as export_bundle
from localplaytts.markup.ruaccent_adapter import RuAccentAdapter
from localplaytts.markup.syntax import parse_markup, plan_tts
from localplaytts.parse.script import parse_bytes, parse_text
from localplaytts.secret_store import SecretStore, runpod_key_status_payload, xai_key_status_payload
from localplaytts.storage.repo import AppStore
from localplaytts.export.render import RenderError, render_mix
from localplaytts.gpu import gpu_status, vram_snapshot
from localplaytts.tts.qwen import CUDAOOMError, QwenNotAvailable, VOICE_MODES, normalize_voice_mode, OOM_HINT
from localplaytts.tts.generation_queue import GenerationQueue, build_backend
from localplaytts.tts.presets import CHERRY_ORCHARD_NAME, CHERRY_ORCHARD_SCRIPT, CUSTOMVOICE_PRESETS
from localplaytts.tts.vram import recommend_model
from localplaytts.xai.service import ConfirmationRequired, LimitExceeded, XAIService
from localplaytts.xai.mock import transport_from_env
from localplaytts.jsonutil import dumps
from localplaytts.xai.session import collect_logs, session_spend
from localplaytts.api.schemas import (
    TrackClipOut,
    CharacterOut, LineOut, MixOut, ProjectOut, SceneOut, TrackOut, XAIRequestLogOut,
)

# ---------------------------------------------------------------------------
# Pydantic models use official ТЗ §5 field names.
# Extra fields are documented in the description as additions.
# ---------------------------------------------------------------------------


class PreviewBody(BaseModel):
    """POST /tts/preview. pc-run-fixes-5 #7: must live at module level — defined inside
    create_app() with ``from __future__ import annotations`` FastAPI could not resolve it:
    the endpoint answered 422 (body read as a query parameter) and app.openapi() crashed."""

    speaker: Optional[str] = None
    text: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    seed: Optional[int] = None


class ProjectCreate(BaseModel):
    name: str
    settings: Dict[str, Any] = Field(default_factory=dict)


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None


class SceneCreate(BaseModel):
    title: str
    order: Optional[int] = None
    act_id: Optional[str] = Field(None, description="addition: optional act grouping")
    heading_raw: Optional[str] = Field(None, description="addition")


class ScenePatch(BaseModel):
    title: Optional[str] = None
    order: Optional[int] = None
    act_id: Optional[str] = None
    heading_raw: Optional[str] = None


class CharacterCreate(BaseModel):
    name: str
    voice_profile: Dict[str, Any] = Field(default_factory=dict)
    default_instruct: Optional[str] = None
    aliases: Optional[List[str]] = Field(None, description="addition")
    color: Optional[str] = Field(None, description="addition")
    order: Optional[int] = Field(None, description="addition")


class CharacterPatch(BaseModel):
    name: Optional[str] = None
    voice_profile: Optional[Dict[str, Any]] = None
    default_instruct: Optional[str] = None
    aliases: Optional[List[str]] = None
    color: Optional[str] = None
    order: Optional[int] = None


class LineCreate(BaseModel):
    scene_id: str
    character_id: Optional[str] = None
    original_text: str
    marked_text: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    audio_path: Optional[str] = None
    status: str = "draft"
    seed: Optional[int] = None
    markup_source: str = Field("manual", description="manual | local | xai")
    line_type: str = Field("dialogue", description="addition: dialogue | stage_direction | heading")
    order: Optional[int] = Field(None, description="addition")


class LinePatch(BaseModel):
    scene_id: Optional[str] = None
    character_id: Optional[str] = None
    original_text: Optional[str] = None
    marked_text: Optional[str] = None
    params: Optional[Dict[str, Any]] = None
    audio_path: Optional[str] = None
    status: Optional[str] = None
    seed: Optional[int] = None
    markup_source: Optional[str] = None
    line_type: Optional[str] = None
    order: Optional[int] = None


class LineSplit(BaseModel):
    offset: int = Field(..., description="Split original_text at this character offset")


class LineMerge(BaseModel):
    line_ids: List[str] = Field(..., min_length=2, max_length=2)


class TrackCreate(BaseModel):
    type: str = Field(..., description="voice | music | sfx; extensions: atmosphere, master")
    audio_path: Optional[str] = None
    volume: float = 1.0
    pan: float = 0.0
    start_time: float = 0.0
    name: Optional[str] = Field(None, description="addition")
    character_id: Optional[str] = Field(None, description="addition")
    end_time: Optional[float] = Field(None, description="addition")
    fade_in: float = Field(0.0, description="addition")
    fade_out: float = Field(0.0, description="addition")
    order: Optional[int] = Field(None, description="addition")
    muted: bool = False
    solo: bool = False
    color: Optional[str] = None


class TrackPatch(BaseModel):
    type: Optional[str] = None
    audio_path: Optional[str] = None
    volume: Optional[float] = None
    pan: Optional[float] = None
    start_time: Optional[float] = None
    name: Optional[str] = None
    character_id: Optional[str] = None
    end_time: Optional[float] = None
    fade_in: Optional[float] = None
    fade_out: Optional[float] = None
    order: Optional[int] = None
    muted: Optional[bool] = None
    solo: Optional[bool] = None
    color: Optional[str] = None


class ClipCreate(BaseModel):
    track_id: Optional[str] = None
    name: Optional[str] = None
    start_time: float = 0.0
    duration: Optional[float] = None
    volume: float = 1.0
    pan: float = 0.0
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    line_id: Optional[str] = None
    audio_path: Optional[str] = None
    color: Optional[str] = None
    order: Optional[int] = None


class ClipPatch(BaseModel):
    track_id: Optional[str] = None
    name: Optional[str] = None
    start_time: Optional[float] = None
    duration: Optional[float] = None
    volume: Optional[float] = None
    pan: Optional[float] = None
    fade_in_ms: Optional[int] = None
    fade_out_ms: Optional[int] = None
    line_id: Optional[str] = None
    audio_path: Optional[str] = None
    color: Optional[str] = None
    order: Optional[int] = None


class RelayoutBody(BaseModel):
    gap_sec: float = Field(0.3, ge=0, description="Default pause between consecutive speech clips")


class MixPatch(BaseModel):
    name: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    output_path: Optional[str] = None
    id: Optional[str] = None
    master_volume: Optional[float] = None
    normalize_lufs: Optional[float] = None
    sample_rate: Optional[int] = None
    format: Optional[str] = Field(None, description="wav | flac | mp3")
    ducking: Optional[bool] = None
    ducking_db: Optional[float] = None


class GenerateRequest(BaseModel):
    scope: str = Field("line", description="line | scene | character | project")
    target_ids: List[str] = Field(default_factory=list)
    force: bool = False


class MarkupPut(BaseModel):
    marked_text: str
    markup_source: str = "manual"
    params: Optional[Dict[str, Any]] = None


class AutoStressRequest(BaseModel):
    line_ids: Optional[List[str]] = None
    as_acute: bool = True


class XAIEstimateRequest(BaseModel):
    mode: str = Field(..., description="format-only | stress | emotion | full | selection-only | expand")
    text: Optional[str] = None
    line_ids: Optional[List[str]] = None
    confirm: bool = False


class XAIPreviewEstimateRequest(BaseModel):
    mode: str = "format-only"
    text: str = ""
    fmt: str = "txt"


class XAIAcceptRequest(BaseModel):
    mode: str = Field("all", description="all | partial")
    line_ids: Optional[List[str]] = None


class KeyBody(BaseModel):
    key: str


def _http_keyerror(exc: KeyError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc) or "not found")


def create_app(
    data_dir: Optional[Path] = None,
    settings_override: Optional[Dict[str, Any]] = None,
    xai_transport: Any = None,
    tts_backend: Any = None,
) -> FastAPI:
    settings = Settings(data_dir=data_dir, initial=settings_override)
    store = AppStore(settings.layout)
    secrets = SecretStore(settings.layout)
    try:
        # pc-run-fixes #1: canonical, cwd-independent reference paths (idempotent).
        from localplaytts.storage.migrate_paths import migrate_media_paths

        migrate_media_paths(store)
    except Exception:
        pass
    backend = tts_backend or build_backend(settings.as_dict(), layout=settings.layout,
                                           key_provider=secrets.get_runpod_key)
    queue = GenerationQueue(store, backend, settings.as_dict())
    ruaccent = RuAccentAdapter(
        enabled=bool(settings.get("ruaccent_enabled")),
        model_size=str(settings.get("ruaccent_model_size") or "turbo3.1"),
        workdir=settings.get("ruaccent_workdir") or None,
        allow_download=False,
    )
    if xai_transport is None:
        xai_transport = transport_from_env()
    xai = XAIService(
        store,
        settings.as_dict(),
        transport=xai_transport,
        key_provider=secrets.get_xai_key,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await queue.start()
        # pc-run-fixes-3 #3: say it out loud when the garble ASR tier cannot run.
        try:
            from localplaytts.tts.garble import asr_status

            st = asr_status(settings.as_dict(), probe=False)
            if st.get("warning"):
                logging.getLogger("localplaytts").warning(st["warning"])
                queue._log("WARN", st["warning"])
            elif st.get("mode") == "external":
                # pc-run-fixes-4: a REAL probe (worker start + mini-transcription) in the
                # background; it also warms the worker up. Failure -> WARN in the journal.
                cfg = settings.as_dict()

                def _probe() -> None:
                    try:
                        res = asr_status(cfg, wait=True)
                    except Exception as exc:  # noqa: BLE001
                        res = {"warning": "Детектор каши: проверка ASR упала: %s" % exc}
                    if res.get("warning"):
                        logging.getLogger("localplaytts").warning(res["warning"])
                        queue._log("WARN", res["warning"])
                    else:
                        queue._log("INFO", "Детектор каши: ASR-воркер прошёл пробное распознавание")

                threading.Thread(target=_probe, daemon=True, name="garble-asr-startup-probe").start()
        except Exception:  # noqa: BLE001
            pass
        try:
            yield
        finally:
            await queue.stop()
            store.close()

    app = FastAPI(
        title="%s (%s)" % (APP_TITLE_RU, APP_NAME),
        version=__version__,
        description=(
            "Local backend for voicing Russian plays. Official ТЗ §5 field names "
            "are used on Project, Scene, Character, Line, Track, Mix and XAIRequestLog. "
            "Default port 4120. No model weights are downloaded by this API."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(CUDAOOMError)
    async def _cuda_oom_handler(request, exc):  # type: ignore[no-untyped-def]
        return JSONResponse(
            status_code=507,
            content={"detail": str(exc) or OOM_HINT, "code": "cuda_oom", "hint": "Освободить память GPU"},
        )

    @app.exception_handler(QwenNotAvailable)
    async def _qwen_unavailable_handler(request, exc):  # type: ignore[no-untyped-def]
        return JSONResponse(status_code=503, content={"detail": str(exc), "code": "qwen_unavailable"})

    app.state.settings = settings
    app.state.store = store
    app.state.queue = queue
    app.state.xai = xai
    app.state.secrets = secrets
    app.state.ruaccent = ruaccent

    def get_store() -> AppStore:
        return store

    # ----- system -----

    @app.get("/api/v1/health", tags=["system"])
    def health() -> Dict[str, Any]:
        return {"ok": True, "name": APP_NAME, "title": APP_TITLE_RU, "version": __version__, "port": settings.get("port")}

    def _garble_asr_status() -> Dict[str, Any]:
        from localplaytts.tts.garble import asr_status

        try:
            # pc-run-fixes-4: never block the status call on the worker probe (model load can
            # take ~20 s): mode=checking until the background probe has a result.
            return asr_status(settings.as_dict(), wait=False)
        except Exception as exc:  # noqa: BLE001
            return {"mode": "unavailable", "warning": "Детектор каши: не удалось проверить ASR (%s)" % exc}

    @app.get("/api/v1/system/status", tags=["system"])
    def system_status() -> Dict[str, Any]:
        """Live TTS backend / device / GPU snapshot. Never invents demo figures."""
        try:
            gpu = gpu_status()
        except Exception:
            gpu = {"available": False, "label": "нет данных", "gpu_name": None}
        loaded = getattr(backend, "_loaded_key", None)
        voice_mode = None
        if loaded and isinstance(loaded, (tuple, list)) and loaded:
            voice_mode = str(loaded[0])
        backend_name = settings.get("tts_backend") or getattr(backend, "name", None) or "mock"
        size = settings.get("qwen_model_size")
        gpu_available = bool(gpu.get("available"))
        gpu_label = gpu.get("label") or "нет данных"
        return {
            "ok": True,
            "version": __version__,
            "backend": backend_name,
            "qwen_model_size": size,
            "voice_mode": voice_mode,
            "gpu_available": gpu_available,
            "gpu_label": gpu_label if gpu_available else "нет данных",
            "gpu_name": gpu.get("gpu_name") if gpu_available else None,
            "device": (gpu.get("gpu_name") or "GPU") if gpu_available else None,
            "available": gpu_available,
            "label": gpu_label if gpu_available else "нет данных",
            "vram_used_gb": gpu.get("vram_used_gb") if gpu_available else None,
            "vram_total_gb": gpu.get("vram_total_gb") if gpu_available else None,
            "temperature_c": gpu.get("temperature_c") if gpu_available else None,
            # pc-run-fixes-3 #3: which ASR tier the garble detector really uses + warning.
            "garble_asr": _garble_asr_status(),
        }

    @app.get("/api/v1/settings", tags=["system"])
    def get_settings() -> Dict[str, Any]:
        return settings.public_dict()

    @app.patch("/api/v1/settings", tags=["system"])
    def patch_settings(patch: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        try:
            data = settings.update(patch, persist=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        # Keep the in-memory xAI service in sync with saved settings.
        xai.settings = settings.as_dict()
        queue.settings = settings.as_dict()
        if hasattr(backend, "apply_settings"):
            try:
                backend.apply_settings(settings.as_dict())
            except Exception:
                pass
        # Refresh RUAccent workdir / enable flag without restarting.
        try:
            ruaccent.enabled = bool(settings.get("ruaccent_enabled"))
            ruaccent.model_size = str(settings.get("ruaccent_model_size") or "turbo3.1")
            ruaccent.workdir = settings.get("ruaccent_workdir") or None
            ruaccent._impl = None
        except Exception:
            pass
        return data

    @app.put("/api/v1/settings/xai-key", tags=["system"])
    def put_xai_key(body: KeyBody) -> Dict[str, Any]:
        try:
            secrets.set_xai_key(body.key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        payload = xai_key_status_payload(secrets)
        return payload

    @app.get("/api/v1/settings/xai-key/status", tags=["system"])
    def xai_key_status() -> Dict[str, Any]:
        """has_key flag and a local-only label. The key itself is never returned.
        This endpoint does not contact xAI."""
        return xai_key_status_payload(secrets)

    @app.delete("/api/v1/settings/xai-key", tags=["system"])
    def delete_xai_key() -> Dict[str, Any]:
        secrets.delete_xai_key()
        return {"configured": False}

    # ----- runpod-fish: key (never returned) and spend ledger -----
    @app.put("/api/v1/settings/runpod-key", tags=["system"])
    def put_runpod_key(body: KeyBody) -> Dict[str, Any]:
        try:
            secrets.set_runpod_key(body.key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        return runpod_key_status_payload(secrets)

    @app.get("/api/v1/settings/runpod-key/status", tags=["system"])
    def runpod_key_status() -> Dict[str, Any]:
        """has_key flag and a local label. The key is never returned; Runpod is not contacted."""
        return runpod_key_status_payload(secrets)

    @app.delete("/api/v1/settings/runpod-key", tags=["system"])
    def delete_runpod_key() -> Dict[str, Any]:
        secrets.delete_runpod_key()
        return runpod_key_status_payload(secrets)

    def _runpod_ledger():
        led = getattr(backend, "ledger", None)
        if led is None:
            from localplaytts.tts.runpod_fish import SpendLedger
            led = SpendLedger(settings.layout.runpod_spend_path)
        return led

    @app.get("/api/v1/runpod/status", tags=["system"])
    def runpod_status(project_id: Optional[str] = None) -> Dict[str, Any]:
        """Endpoint/key/limit/price + money spent (ledger). Never contacts Runpod."""
        led = _runpod_ledger()
        summary = led.summary(project_id)
        active = backend.job_spend() if hasattr(backend, "job_spend") else {}
        problem = backend.config_problem() if hasattr(backend, "config_problem") else None
        return {
            "backend_active": getattr(backend, "name", None) == "runpod_fish",
            "endpoint_id": settings.get("runpod_fish_endpoint_id") or "",
            "price_usd_per_s": settings.get("runpod_fish_gpu_price_usd_per_s"),
            "job_limit_usd": settings.get("runpod_fish_job_limit_usd"),
            "key": runpod_key_status_payload(secrets),
            "problem": problem,
            "spent_total_usd": summary["total_usd"],
            "spent_gpu_s": summary["gpu_s"],
            "requests": summary["requests"],
            "active_job": active or None,
            "jobs": summary["jobs"],
        }

    @app.get("/api/v1/tts/capabilities", tags=["system"])
    def tts_capabilities() -> Dict[str, Any]:
        rec = recommend_model()
        return {
            "backend": settings.get("tts_backend"),
            "qwen_model_size": settings.get("qwen_model_size") or "1.7B",
            "voice_modes": list(VOICE_MODES),
            "recommendation": rec,
            "ruaccent": ruaccent.info(),
            "ffmpeg": {
                "available": bool(shutil.which("ffmpeg")),
                "path": shutil.which("ffmpeg"),
            },
        }

    @app.get("/api/v1/system/gpu", tags=["system"])
    def get_gpu_status() -> Dict[str, Any]:
        """GPU / VRAM snapshot. Never fails — returns «нет данных» when unknown."""
        try:
            status = gpu_status()
            snap = vram_snapshot()
            return {"ok": True, **status, "vram": snap}
        except Exception:
            return {"ok": True, "available": False, "label": "нет данных", "vram": {"label": "нет данных", "available": False}}

    @app.post("/api/v1/system/gpu/unload", tags=["system"])
    def unload_gpu() -> Dict[str, Any]:
        """Unload the TTS model, run gc, call torch.cuda.empty_cache, return free VRAM before and after.

        The UI button «Освободить память GPU» calls this endpoint. Missing torch/CUDA
        yields «нет данных» and a 200 — the server never crashes.
        """
        try:
            result = backend.free_vram()
            if not result.get("available"):
                result["label"] = result.get("label") or "нет данных"
            return result
        except Exception:
            snap = {"label": "нет данных", "available": False, "free_mib": None, "total_mib": None}
            return {
                "available": False,
                "label": "нет данных",
                "before": snap,
                "after": snap,
                "unloaded": False,
            }

    @app.get("/api/v1/tts/voices", tags=["system"])
    def tts_voices() -> Dict[str, Any]:
        cloned: List[Dict[str, Any]] = []
        try:
            for proj in store.list_projects():
                for ch in store.list_characters(proj["id"]):
                    vp = ch.get("voice_profile") or {}
                    mode = (vp.get("mode") or vp.get("voice_mode") or "").lower()
                    if mode in {"clone", "base", "base_clone"} or vp.get("reference_audio_path"):
                        if mode and mode not in {"clone", "base", "base_clone"} and not vp.get("reference_audio_path"):
                            continue
                        if not (mode in {"clone", "base", "base_clone"} or vp.get("reference_audio_path")):
                            continue
                        cloned.append({
                            "id": "clone:%s:%s" % (proj["id"], ch["id"]),
                            "name": ch.get("name") or "Клон",
                            "kind": "cloned",
                            "gender": vp.get("gender") or "other",
                            "style_tags": vp.get("style_tags") or ["клон"],
                            "project_id": proj["id"],
                            "project_name": proj.get("name"),
                            "character_id": ch["id"],
                            "reference_audio_path": vp.get("reference_audio_path"),
                        })
        except Exception:
            cloned = []
        presets = [
            {**row, "kind": "preset", "qwen_speaker": row["id"]}
            for row in CUSTOMVOICE_PRESETS
        ]
        return {
            "modes": [
                {
                    "id": "custom_voice",
                    "label": "CustomVoice",
                    "needs": ["qwen_speaker"],
                    "weights": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice (or 0.6B-CustomVoice)",
                },
                {
                    "id": "clone",
                    "label": "Base clone",
                    "needs": ["reference_audio_path", "reference_transcript"],
                    "weights": "Qwen/Qwen3-TTS-12Hz-1.7B-Base (or 0.6B-Base)",
                    "lora": "siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf (1.7B only, local path)",
                },
                {
                    "id": "voice_design",
                    "label": "VoiceDesign",
                    "needs": ["voice_description"],
                    "weights": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
                },
            ],
            "presets": presets,
            "cloned": cloned,
            "note": "Режим выбирается в профиле персонажа (voice_profile.mode). В памяти держится только одна модель; смена режима сначала выгружает предыдущую.",
        }

    # ----- projects -----

    @app.get("/api/v1/projects", tags=["projects"], response_model=List[ProjectOut])
    def list_projects(include_deleted: bool = False) -> List[Dict[str, Any]]:
        return store.list_projects(include_deleted=include_deleted)

    @app.post("/api/v1/projects", tags=["projects"], status_code=201, response_model=ProjectOut)
    def create_project(body: ProjectCreate) -> Dict[str, Any]:
        return store.create_project(body.name, body.settings)

    @app.get("/api/v1/projects/{project_id}", tags=["projects"], response_model=ProjectOut)
    def get_project(project_id: str) -> Dict[str, Any]:
        try:
            return store.get_project(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.patch("/api/v1/projects/{project_id}", tags=["projects"], response_model=ProjectOut)
    def patch_project(project_id: str, body: ProjectPatch) -> Dict[str, Any]:
        try:
            patch = body.model_dump(exclude_unset=True)
            return store.update_project(project_id, patch)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.delete("/api/v1/projects/{project_id}", tags=["projects"])
    def delete_project(
        project_id: str,
        confirm: bool = Query(False, description="Required for hard delete"),
        hard: bool = Query(False, description="Permanently remove files after a soft delete"),
    ) -> Dict[str, Any]:
        try:
            if hard:
                if not confirm:
                    raise HTTPException(status_code=400, detail="hard delete requires confirm=true")
                store.hard_delete_project(project_id)
                return {"deleted": True, "hard": True, "id": project_id}
            return store.soft_delete_project(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/projects/{project_id}/restore", tags=["projects"], response_model=ProjectOut)
    def restore_project(project_id: str) -> Dict[str, Any]:
        try:
            return store.restore_project(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.get("/api/v1/projects/{project_id}/export", tags=["projects"])
    def export_project_zip(
        project_id: str,
        include_audio: bool = Query(True),
        include_xai_log: bool = Query(True),
    ):
        try:
            csv = None
            if include_xai_log:
                try:
                    csv = xai.export_csv(project_id)
                except Exception:
                    csv = None
            path = store.export_zip(
                project_id,
                include_audio=include_audio,
                include_xai_log=include_xai_log,
                xai_csv=csv,
            )
        except KeyError as exc:
            raise _http_keyerror(exc)
        return FileResponse(path, filename=path.name, media_type="application/zip")

    @app.post("/api/v1/projects/import", tags=["projects"])
    def import_project_zip(file: UploadFile = File(...)) -> Dict[str, Any]:
        tmp = settings.layout.root / "tmp-import.zip"
        tmp.write_bytes(file.file.read())
        try:
            return store.import_zip(tmp)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    # ----- import / parse -----

    def _parse_incoming(text: Optional[str], fmt: str, data: Optional[bytes], filename: str) -> Any:
        if data:
            return parse_bytes(data, filename=filename, fmt=fmt)
        if text is None:
            raise HTTPException(status_code=400, detail="provide text or a file")
        return parse_text(text, fmt=fmt)

    @app.post("/api/v1/projects/{project_id}/parse-preview", tags=["import"])
    async def parse_preview(
        project_id: str,
        text: Optional[str] = Form(None),
        fmt: str = Form("txt"),
        file: Optional[UploadFile] = File(None),
    ) -> Dict[str, Any]:
        store.get_project(project_id)
        payload = await file.read() if file is not None else None
        name = file.filename if file is not None else ""
        script = _parse_incoming(text, fmt, payload, name or "")
        entities = script.to_entities(project_id)
        return {
            "acts": entities["acts"],
            "scenes": entities["scenes"],
            "characters": entities["characters"],
            "lines": entities["lines"],
            "warnings": script.warnings,
            "committed": False,
        }

    @app.post("/api/v1/parse-preview", tags=["import"])
    async def parse_preview_standalone(
        text: Optional[str] = Form(None),
        fmt: str = Form("txt"),
        file: Optional[UploadFile] = File(None),
    ) -> Dict[str, Any]:
        """Preview a parse without creating a project."""
        payload = await file.read() if file is not None else None
        name = file.filename if file is not None else ""
        script = _parse_incoming(text, fmt, payload, name or "")
        entities = script.to_entities("preview")
        return {
            "acts": entities["acts"],
            "scenes": entities["scenes"],
            "characters": entities["characters"],
            "lines": entities["lines"],
            "warnings": script.warnings,
            "committed": False,
        }

    @app.post("/api/v1/projects/{project_id}/import", tags=["import"])
    async def import_script(
        project_id: str,
        text: Optional[str] = Form(None),
        fmt: str = Form("txt"),
        file: Optional[UploadFile] = File(None),
    ) -> Dict[str, Any]:
        store.get_project(project_id)
        payload = await file.read() if file is not None else None
        name = file.filename if file is not None else "script.txt"
        if payload:
            orig = settings.layout.project_originals(project_id)
            orig.mkdir(parents=True, exist_ok=True)
            (orig / Path(name).name).write_bytes(payload)
        script = _parse_incoming(text, fmt, payload, name)
        entities = script.to_entities(project_id)
        store.replace_script(project_id, entities["acts"], entities["scenes"], entities["characters"], entities["lines"])
        return {
            "acts": store.list_acts(project_id),
            "scenes": store.list_scenes(project_id),
            "characters": store.list_characters(project_id),
            "lines": store.list_lines(project_id),
            "warnings": script.warnings,
            "committed": True,
        }

    # ----- structure -----

    @app.get("/api/v1/projects/{project_id}/acts", tags=["acts"])
    def list_acts(project_id: str) -> List[Dict[str, Any]]:
        return store.list_acts(project_id)

    @app.post("/api/v1/projects/{project_id}/acts", tags=["acts"], status_code=201)
    def add_act(project_id: str, body: SceneCreate) -> Dict[str, Any]:
        return store.add_act(project_id, title=body.title, order=body.order, heading_raw=body.heading_raw)

    @app.get("/api/v1/projects/{project_id}/scenes", tags=["scenes"], response_model=List[SceneOut])
    def list_scenes(project_id: str) -> List[Dict[str, Any]]:
        return store.list_scenes(project_id)

    @app.post("/api/v1/projects/{project_id}/scenes", tags=["scenes"], status_code=201, response_model=SceneOut)
    def add_scene(project_id: str, body: SceneCreate) -> Dict[str, Any]:
        return store.add_scene(project_id, title=body.title, order=body.order, act_id=body.act_id, heading_raw=body.heading_raw)

    @app.get("/api/v1/projects/{project_id}/scenes/{scene_id}", tags=["scenes"], response_model=SceneOut)
    def get_scene(project_id: str, scene_id: str) -> Dict[str, Any]:
        try:
            return store.get_scene(project_id, scene_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.patch("/api/v1/projects/{project_id}/scenes/{scene_id}", tags=["scenes"], response_model=SceneOut)
    def patch_scene(project_id: str, scene_id: str, body: ScenePatch) -> Dict[str, Any]:
        try:
            return store.update_scene(project_id, scene_id, body.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.delete("/api/v1/projects/{project_id}/scenes/{scene_id}", tags=["scenes"])
    def delete_scene(project_id: str, scene_id: str) -> Dict[str, Any]:
        try:
            store.delete_scene(project_id, scene_id)
            return {"deleted": True, "id": scene_id}
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.get("/api/v1/projects/{project_id}/characters", tags=["characters"], response_model=List[CharacterOut])
    def list_characters(project_id: str) -> List[Dict[str, Any]]:
        return store.list_characters(project_id)

    @app.post("/api/v1/projects/{project_id}/characters", tags=["characters"], status_code=201, response_model=CharacterOut)
    def add_character(project_id: str, body: CharacterCreate) -> Dict[str, Any]:
        return store.add_character(
            project_id, name=body.name, voice_profile=body.voice_profile,
            default_instruct=body.default_instruct, aliases=body.aliases,
            color=body.color, order=body.order,
        )

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}", tags=["characters"], response_model=CharacterOut)
    def get_character(project_id: str, character_id: str) -> Dict[str, Any]:
        try:
            return store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.patch("/api/v1/projects/{project_id}/characters/{character_id}", tags=["characters"], response_model=CharacterOut)
    def patch_character(project_id: str, character_id: str, body: CharacterPatch) -> Dict[str, Any]:
        try:
            return store.update_character(project_id, character_id, body.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference", tags=["characters"])
    async def upload_character_reference(
        project_id: str,
        character_id: str,
        file: UploadFile = File(...),
        transcript: Optional[str] = Form(None),
        normalize: Optional[bool] = Form(False),
    ) -> Dict[str, Any]:
        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        filename = file.filename or "reference.wav"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".m4a", ".aac"}:
            raise HTTPException(status_code=422, detail="поддерживаются wav, mp3, m4a")
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=422, detail="пустой файл")
        if len(raw) > 10 * 1024 * 1024:
            raise HTTPException(status_code=422, detail="файл больше 10 МБ")
        import subprocess
        import tempfile
        layout = store.layout
        project_dir = layout.project_dir(project_id)
        dest_rel = "audio/reference/%s.wav" % character_id
        dest = project_dir / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("upload" + suffix)
            src.write_bytes(raw)
            converted = Path(tmp) / "ref.wav"
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(src)],
                capture_output=True, text=True,
            )
            try:
                duration = float((probe.stdout or "").strip() or "0")
            except ValueError:
                duration = 0.0
            if duration < 3 or duration > 15:
                raise HTTPException(
                    status_code=422,
                    detail="референс должен длиться от 3 до 15 секунд (сейчас %.1f с)" % duration,
                )
            conv = subprocess.run(
                ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "24000", str(converted)],
                capture_output=True, text=True,
            )
            if conv.returncode != 0 or not converted.is_file():
                raise HTTPException(status_code=422, detail="не удалось преобразовать аудио (нужен ffmpeg)")
            # pc-run-fixes-5 #4: loudness/length check (a −36.5 dBFS reference made every
            # СОНЯ line 0.16 s of silence); optional normalization on request.
            from localplaytts.audio import refcheck
            from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono

            ref_samples, ref_rate = read_pcm16_mono(converted)
            ref_check = refcheck.check(ref_samples, ref_rate)
            if normalize and ref_check["quiet"]:
                before = ref_check["rms_dbfs"]
                ref_samples, gain = refcheck.normalize(ref_samples)
                write_pcm16_mono(converted, ref_samples, ref_rate)
                ref_check = refcheck.check(ref_samples, ref_rate)
                ref_check.update(normalized=True, gain_db=gain, rms_dbfs_before=before)
            dest.write_bytes(converted.read_bytes())
        vp = dict(character.get("voice_profile") or {})
        vp["reference_audio_path"] = dest_rel
        # content revision: a new/normalized reference must not reuse cached takes
        vp["reference_sha"] = refcheck.file_digest(dest)
        vp.setdefault("mode", "clone")
        if transcript:
            vp["reference_transcript"] = transcript
        updated = store.update_character(project_id, character_id, {"voice_profile": vp})
        updated["reference_duration_sec"] = duration
        updated["reference_check"] = ref_check
        if ref_check["warnings"]:
            logging.getLogger("localplaytts").warning(
                "референс персонажа %s: %s", character.get("name") or character_id, "; ".join(ref_check["warnings"]))
        return updated

    def _reference_file(project_id: str, character_id: str):
        from localplaytts.paths import resolve_voice_reference

        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        path = resolve_voice_reference(store.layout, project_id, character.get("voice_profile") or {})
        if path is None or not Path(path).is_file():
            raise HTTPException(status_code=404, detail="у персонажа нет референса")
        return character, Path(path)

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}/reference/check", tags=["characters"])
    def check_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-5 #4: duration / RMS / peak / voiced share of the current reference."""
        from localplaytts.audio import refcheck

        _character, path = _reference_file(project_id, character_id)
        try:
            return refcheck.check_file(path)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail="не удалось прочитать референс: %s" % exc)

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference/normalize", tags=["characters"])
    def normalize_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-5 #4: raise a quiet reference to ≈ −20 dBFS RMS (peak ≤ −1 dBFS).
        The first original is kept next to it as <id>.orig.wav."""
        from localplaytts.audio import refcheck

        character, path = _reference_file(project_id, character_id)
        project_dir = store.layout.project_dir(project_id).resolve()
        if project_dir not in path.resolve().parents:
            raise HTTPException(status_code=422, detail="референс вне папки проекта — нормализуйте его вручную")
        before = refcheck.check_file(path)
        res = refcheck.normalize_file(path, path.with_name(path.stem + ".orig.wav"))
        res["rms_dbfs_before"] = before["rms_dbfs"]
        vp = dict(character.get("voice_profile") or {})
        vp["reference_sha"] = refcheck.file_digest(path)
        store.update_character(project_id, character_id, {"voice_profile": vp})
        return res

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}/reference", tags=["characters"])
    def get_character_reference(project_id: str, character_id: str):
        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        rel = (character.get("voice_profile") or {}).get("reference_audio_path")
        if not rel:
            raise HTTPException(status_code=404, detail="нет референсного аудио")
        from localplaytts.paths import resolve_media_path

        path = resolve_media_path(store.layout, project_id, rel)
        if path is None or not path.is_file():
            raise HTTPException(status_code=404, detail="файл референса не найден")
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    @app.get("/api/v1/projects/{project_id}/lines", tags=["lines"], response_model=List[LineOut])
    def list_lines(project_id: str, scene_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return store.list_lines(project_id, scene_id=scene_id)

    @app.post("/api/v1/projects/{project_id}/lines", tags=["lines"], status_code=201, response_model=LineOut)
    def add_line(project_id: str, body: LineCreate) -> Dict[str, Any]:
        return store.add_line(
            project_id, scene_id=body.scene_id, original_text=body.original_text,
            character_id=body.character_id, marked_text=body.marked_text,
            params=body.params, status=body.status, seed=body.seed,
            markup_source=body.markup_source, line_type=body.line_type, order=body.order,
            audio_path=body.audio_path,
        )

    @app.get("/api/v1/projects/{project_id}/lines/{line_id}", tags=["lines"], response_model=LineOut)
    def get_line(project_id: str, line_id: str) -> Dict[str, Any]:
        try:
            return store.get_line(project_id, line_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.patch("/api/v1/projects/{project_id}/lines/{line_id}", tags=["lines"], response_model=LineOut)
    def patch_line(project_id: str, line_id: str, body: LinePatch) -> Dict[str, Any]:
        try:
            patch = body.model_dump(exclude_unset=True)
            if "marked_text" in patch and "markup_source" not in patch:
                patch["markup_source"] = "manual"
            line = store.update_line(project_id, line_id, patch)
            if "marked_text" in patch:
                store.add_markup_version(project_id, line_id, source=line["markup_source"], marked_text=line["marked_text"])
            return line
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.delete("/api/v1/projects/{project_id}/lines/{line_id}", tags=["lines"])
    def delete_line(project_id: str, line_id: str) -> Dict[str, Any]:
        try:
            store.delete_line(project_id, line_id)
            return {"deleted": True, "id": line_id}
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/projects/{project_id}/lines/{line_id}/split", tags=["lines"])
    def split_line(project_id: str, line_id: str, body: LineSplit) -> Dict[str, Any]:
        try:
            line = store.get_line(project_id, line_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        text = line["original_text"]
        if body.offset <= 0 or body.offset >= len(text):
            raise HTTPException(status_code=400, detail="offset must be inside original_text")
        left, right = text[:body.offset].rstrip(), text[body.offset:].lstrip()
        store.update_line(project_id, line_id, {"original_text": left, "marked_text": left, "markup_source": "manual"})
        created = store.add_line(
            project_id, scene_id=line["scene_id"], original_text=right,
            character_id=line.get("character_id"), marked_text=right,
            params=line.get("params") or {}, markup_source="manual",
            line_type=line.get("line_type") or "dialogue",
            order=int(line["order"]) + 1,
        )
        # Shift following lines in the same scene
        for other in store.list_lines(project_id, scene_id=line["scene_id"]):
            if other["id"] not in (line_id, created["id"]) and other["order"] >= created["order"]:
                store.update_line(project_id, other["id"], {"order": other["order"] + 1})
        return {"left": store.get_line(project_id, line_id), "right": created}

    @app.post("/api/v1/projects/{project_id}/lines/merge", tags=["lines"])
    def merge_lines(project_id: str, body: LineMerge) -> Dict[str, Any]:
        a = store.get_line(project_id, body.line_ids[0])
        b = store.get_line(project_id, body.line_ids[1])
        if a["scene_id"] != b["scene_id"]:
            raise HTTPException(status_code=400, detail="lines must belong to the same scene")
        first, second = (a, b) if a["order"] <= b["order"] else (b, a)
        joined = (first["original_text"] + " " + second["original_text"]).strip()
        marked = (first["marked_text"] + " " + second["marked_text"]).strip()
        updated = store.update_line(project_id, first["id"], {
            "original_text": joined, "marked_text": marked, "markup_source": "manual",
        })
        store.delete_line(project_id, second["id"])
        return updated

    # ----- markup -----

    @app.post("/api/v1/projects/{project_id}/lines/{line_id}/markup/parse", tags=["markup"])
    def parse_line_markup(project_id: str, line_id: str) -> Dict[str, Any]:
        line = store.get_line(project_id, line_id)
        text = line.get("marked_text") or line.get("original_text") or ""
        plan = plan_tts(text, ellipsis_break_ms=int(settings.get("ellipsis_break_ms") or 400))
        return {"line": line, "plan": plan, "ast": plan["ast"]}

    @app.put("/api/v1/projects/{project_id}/lines/{line_id}/markup", tags=["markup"], response_model=LineOut)
    def put_line_markup(project_id: str, line_id: str, body: MarkupPut) -> Dict[str, Any]:
        patch: Dict[str, Any] = {"marked_text": body.marked_text, "markup_source": body.markup_source}
        if body.params is not None:
            patch["params"] = body.params
        line = store.update_line(project_id, line_id, patch)
        store.add_markup_version(project_id, line_id, source=body.markup_source, marked_text=body.marked_text)
        return line

    @app.get("/api/v1/projects/{project_id}/lines/{line_id}/markup/history", tags=["markup"])
    def markup_history(project_id: str, line_id: str) -> List[Dict[str, Any]]:
        store.get_line(project_id, line_id)
        return store.list_markup_versions(project_id, line_id)

    @app.post("/api/v1/projects/{project_id}/markup/auto-stress", tags=["markup"])
    def auto_stress(project_id: str, body: AutoStressRequest) -> Dict[str, Any]:
        lines = store.list_lines(project_id)
        if body.line_ids:
            wanted = set(body.line_ids)
            lines = [ln for ln in lines if ln["id"] in wanted]
        results = []
        for line in lines:
            outcome = ruaccent.process(line.get("original_text") or "", as_acute=body.as_acute)
            if outcome["ok"]:
                store.update_line(project_id, line["id"], {
                    "marked_text": outcome["marked_text"],
                    "markup_source": "local",
                })
                store.add_markup_version(project_id, line["id"], source="local", marked_text=outcome["marked_text"])
            results.append({"line_id": line["id"], **outcome})
        return {"ruaccent": ruaccent.info(), "results": results}

    # ----- tracks / mixes -----

    @app.get("/api/v1/projects/{project_id}/tracks", tags=["tracks"], response_model=List[TrackOut])
    def list_tracks(project_id: str) -> List[Dict[str, Any]]:
        return store.list_tracks(project_id)

    @app.post("/api/v1/projects/{project_id}/tracks", tags=["tracks"], status_code=201, response_model=TrackOut)
    def add_track(project_id: str, body: TrackCreate) -> Dict[str, Any]:
        return store.add_track(project_id, **body.model_dump())

    @app.patch("/api/v1/projects/{project_id}/tracks/{track_id}", tags=["tracks"], response_model=TrackOut)
    def patch_track(project_id: str, track_id: str, body: TrackPatch) -> Dict[str, Any]:
        try:
            return store.update_track(project_id, track_id, body.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.delete("/api/v1/projects/{project_id}/tracks/{track_id}", tags=["tracks"])
    def delete_track(project_id: str, track_id: str) -> Dict[str, Any]:
        store.delete_track(project_id, track_id)
        return {"deleted": True, "id": track_id}

    @app.get("/api/v1/projects/{project_id}/mixes", tags=["mixes"], response_model=List[MixOut])
    def list_mixes(project_id: str) -> List[Dict[str, Any]]:
        return store.list_mixes(project_id)

    @app.patch("/api/v1/projects/{project_id}/mixes", tags=["mixes"], response_model=MixOut)
    def patch_mix(project_id: str, body: MixPatch) -> Dict[str, Any]:
        return store.upsert_mix(project_id, body.model_dump(exclude_unset=True), mix_id=body.id)

    @app.get("/api/v1/projects/{project_id}/clips", tags=["tracks"], response_model=List[TrackClipOut])
    def list_project_clips(project_id: str, track_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return store.list_clips(project_id, track_id=track_id)

    @app.post("/api/v1/projects/{project_id}/tracks/{track_id}/clips", tags=["tracks"], status_code=201, response_model=TrackClipOut)
    def add_track_clip(project_id: str, track_id: str, body: ClipCreate) -> Dict[str, Any]:
        data = body.model_dump(exclude_unset=True)
        data.pop("track_id", None)
        return store.add_clip(project_id, track_id, **data)

    @app.patch("/api/v1/projects/{project_id}/clips/{clip_id}", tags=["tracks"], response_model=TrackClipOut)
    def patch_clip(project_id: str, clip_id: str, body: ClipPatch) -> Dict[str, Any]:
        try:
            return store.update_clip(project_id, clip_id, body.model_dump(exclude_unset=True))
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.delete("/api/v1/projects/{project_id}/clips/{clip_id}", tags=["tracks"])
    def delete_clip(project_id: str, clip_id: str) -> Dict[str, Any]:
        store.delete_clip(project_id, clip_id)
        return {"deleted": True, "id": clip_id}

    @app.post("/api/v1/projects/{project_id}/tracks/relayout", tags=["tracks"])
    def relayout_tracks(project_id: str, body: RelayoutBody = RelayoutBody()) -> List[Dict[str, Any]]:
        store.get_project(project_id)
        return store.relayout_voice_clips(project_id, gap_sec=body.gap_sec)

    @app.post(
        "/api/v1/projects/{project_id}/tracks/{track_id}/clips/upload",
        tags=["tracks"],
        status_code=201,
        response_model=TrackClipOut,
    )
    def upload_track_clip(
        project_id: str,
        track_id: str,
        file: UploadFile = File(...),
        start_time: Optional[float] = Form(default=None),
    ) -> Dict[str, Any]:
        store.get_project(project_id)
        try:
            track = next((t for t in store.list_tracks(project_id) if t["id"] == track_id), None)
            if not track:
                raise KeyError("track not found")
        except KeyError as exc:
            raise _http_keyerror(exc)
        allowed = {"music", "sfx", "atmosphere"}
        if (track.get("type") or "") not in allowed:
            raise HTTPException(status_code=400, detail="загрузка аудио доступна для дорожек Музыка, SFX и Атмосфера")
        filename = file.filename or "clip.wav"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".flac"}:
            raise HTTPException(status_code=400, detail="нужен файл wav, mp3 или flac")
        import tempfile
        raw = file.file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="пустой файл")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("upload" + suffix)
            src.write_bytes(raw)
            try:
                return store.add_uploaded_clip(
                    project_id, track_id, src, filename, start_time=start_time
                )
            except KeyError as exc:
                raise _http_keyerror(exc)
            except RuntimeError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/projects/{project_id}/mixes/render", tags=["mixes"])
    def render_project_mix(project_id: str):
        store.get_project(project_id)
        try:
            dest = render_mix(store, project_id)
        except RenderError:
            dest = export_bundle.concat_mix(store, project_id)
            rel = dest.relative_to(store.layout.project_dir(project_id))
            store.upsert_mix(project_id, {"output_path": str(rel).replace("\\", "/")})
        media = {
            ".wav": "audio/wav",
            ".flac": "audio/flac",
            ".mp3": "audio/mpeg",
        }.get(dest.suffix.lower(), "application/octet-stream")
        return FileResponse(dest, media_type=media, filename=dest.name)

    # ----- generation -----

    @app.post("/api/v1/projects/{project_id}/generate", tags=["tts"])
    def generate(project_id: str, body: GenerateRequest) -> Dict[str, Any]:
        store.get_project(project_id)
        try:
            return queue.enqueue(project_id, scope=body.scope, target_ids=body.target_ids, force=body.force)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except CUDAOOMError as exc:
            raise HTTPException(status_code=507, detail=str(exc) or OOM_HINT)
        except QwenNotAvailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    @app.get("/api/v1/projects/{project_id}/jobs", tags=["tts"])
    def list_jobs(project_id: str) -> List[Dict[str, Any]]:
        return [_enrich_job(project_id, j) for j in store.list_jobs(project_id)]

    @app.get("/api/v1/jobs/{job_id}", tags=["tts"])
    def get_job(job_id: str) -> Dict[str, Any]:
        try:
            project_id, job = store.find_job(job_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        return _enrich_job(project_id, job)

    @app.post("/api/v1/jobs/{job_id}/cancel", tags=["tts"])
    def cancel_job(job_id: str) -> Dict[str, Any]:
        try:
            project_id, _ = store.find_job(job_id)
            return store.request_cancel(project_id, job_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    def _enrich_job(project_id: str, job: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(job)
        out["project_id"] = project_id
        try:
            out["project_name"] = store.get_project(project_id).get("name")
        except Exception:
            out.setdefault("project_name", None)
        targets = out.get("target_ids") or []
        total = len(targets) if isinstance(targets, list) else 0
        progress = float(out.get("progress") or 0)
        if out.get("status") == "done":
            done = total
        else:
            done = int(round(progress * total)) if total else 0
        out["total_count"] = total
        out["done_count"] = done
        return out

    @app.post("/api/v1/jobs/{job_id}/retry", tags=["tts"])
    def retry_job(job_id: str) -> Dict[str, Any]:
        try:
            project_id, job = store.find_job(job_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        scope = job.get("scope") or "line"
        targets = job.get("target_ids") or []
        if not isinstance(targets, list):
            targets = []
        try:
            new_job = queue.enqueue(project_id, scope=scope, target_ids=list(targets), force=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except CUDAOOMError as exc:
            raise HTTPException(status_code=507, detail=str(exc) or OOM_HINT)
        except QwenNotAvailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        queue._log("INFO", "Повтор задачи %s → %s" % (job_id, new_job["id"]))
        return _enrich_job(project_id, new_job)

    @app.get("/api/v1/jobs", tags=["tts"])
    def list_all_jobs() -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for proj in store.list_projects():
            for job in store.list_jobs(proj["id"]):
                rows.append(_enrich_job(proj["id"], job))
        rows.sort(key=lambda j: j.get("created_at") or "", reverse=True)
        return rows

    @app.post("/api/v1/queue/pause", tags=["tts"])
    def queue_pause() -> Dict[str, Any]:
        return queue.pause()

    @app.post("/api/v1/queue/resume", tags=["tts"])
    def queue_resume() -> Dict[str, Any]:
        return queue.resume()

    @app.get("/api/v1/queue/state", tags=["tts"])
    def queue_state() -> Dict[str, Any]:
        state = queue.state()
        state["logs"] = queue.logs()
        return state

    @app.post("/api/v1/tts/preview", tags=["tts"])
    def tts_preview(body: PreviewBody) -> Dict[str, Any]:
        speaker = (body.speaker or "Ryan").strip() or "Ryan"
        phrase = (body.text or "Здравствуйте. Это образец голоса.").strip()
        preview_dir = Path(settings.layout.root) / "previews"
        preview_dir.mkdir(parents=True, exist_ok=True)
        dest = preview_dir / ("%s.wav" % speaker.replace("/", "_"))
        request = __import__("localplaytts.tts.base", fromlist=["TTSRequest"]).TTSRequest(
            text=phrase,
            speaker=speaker,
            voice_profile={"mode": "custom_voice", "qwen_speaker": speaker},
            temperature=body.temperature,
            top_p=body.top_p,
            seed=body.seed,
            language="Russian",
            sample_rate=int(settings.get("sample_rate") or 24000),
        )
        result = backend.generate(request, dest)
        return {
            "ok": True,
            "speaker": speaker,
            "path": str(dest),
            "duration_ms": result.duration_ms,
            "url": "/api/v1/tts/preview/%s" % speaker,
        }

    @app.get("/api/v1/tts/preview/{speaker}", tags=["tts"])
    def tts_preview_file(speaker: str):
        dest = Path(settings.layout.root) / "previews" / ("%s.wav" % speaker.replace("/", "_"))
        if not dest.is_file():
            raise HTTPException(status_code=404, detail="образец ещё не сгенерирован")
        return FileResponse(dest, media_type="audio/wav", filename=dest.name)

    @app.post("/api/v1/demo/cherry-orchard", tags=["projects"])
    def create_cherry_demo() -> Dict[str, Any]:
        for proj in store.list_projects():
            if proj.get("name") == CHERRY_ORCHARD_NAME:
                return proj
        proj = store.create_project(CHERRY_ORCHARD_NAME)
        script = parse_text(CHERRY_ORCHARD_SCRIPT, fmt="txt")
        entities = script.to_entities(proj["id"])
        store.replace_script(
            proj["id"],
            entities["acts"],
            entities["scenes"],
            entities["characters"],
            entities["lines"],
        )
        return store.get_project(proj["id"])

    @app.get("/api/v1/projects/{project_id}/lines/{line_id}/audio", tags=["tts"])
    def get_line_audio(project_id: str, line_id: str):
        line = store.get_line(project_id, line_id)
        rel = line.get("audio_path")
        if not rel:
            raise HTTPException(status_code=404, detail="no audio for this line")
        path = store.layout.project_dir(project_id) / rel
        if not path.is_file():
            raise HTTPException(status_code=404, detail="audio file missing")
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    @app.get("/api/v1/projects/{project_id}/clips/{clip_id}/audio", tags=["tracks"])
    def get_clip_audio(project_id: str, clip_id: str):
        """Serve a clip's WAV. Source: clip.audio_path, then line.audio_path, then track.audio_path.
        Paths must stay inside the project folder."""
        from localplaytts.export.render import resolve_clip_audio_path
        try:
            store.get_project(project_id)
            clip = store.get_clip(project_id, clip_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        path = resolve_clip_audio_path(store, project_id, clip)
        if path is None:
            raise HTTPException(status_code=404, detail="no audio for this clip")
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    # ----- xAI -----

    def _lines_text(project_id: str, line_ids: Optional[List[str]], explicit: Optional[str],
                    mode: Optional[str] = None) -> str:
        if explicit:
            return explicit
        from localplaytts.xai.coverage import missing_features
        lines = store.list_lines(project_id)
        if line_ids:
            wanted = set(line_ids)
            lines = [ln for ln in lines if ln["id"] in wanted]
        chars = {c["id"]: c for c in store.list_characters(project_id)}
        payload_lines = []
        for ln in lines:
            ch = chars.get(ln.get("character_id") or "")
            entry = {
                "id": ln["id"],
                "character_id": ln.get("character_id"),
                "character": (ch or {}).get("name"),
                "original_text": ln.get("original_text") or "",
                "marked_text": ln.get("marked_text") or ln.get("original_text") or "",
            }
            if mode == "expand":
                # pc-run-fixes-2 #5: «Дорасширить» sends each line's to-do (missing
                # stress/ё/emotion/pause + the exact words) so it reaches the thresholds.
                entry.update(missing_features(entry["marked_text"]))
            payload_lines.append(entry)
        return dumps({
            "characters": [{"id": c["id"], "name": c.get("name")} for c in chars.values()],
            "lines": payload_lines,
        })

    def dumps_line(ln: Dict[str, Any]) -> str:
        return "%s\t%s" % (ln["id"], ln.get("original_text") or "")

    @app.post("/api/v1/xai/estimate-preview", tags=["xai"])
    def xai_estimate_preview(body: XAIPreviewEstimateRequest) -> Dict[str, Any]:
        """pc-run-fixes #4: price for the import wizard BEFORE the project exists.

        Builds the same JSON payload the request will carry after import (ids,
        original_text, marked_text, characters) and estimates it with the real
        system prompt and schema. Nothing is sent to xAI.
        """
        from localplaytts.ids import new_id

        try:
            script = parse_text(body.text or "", fmt=body.fmt or "txt")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="не удалось разобрать текст: %s" % exc)
        char_ids = {name: new_id() for name in script.characters}
        payload_lines = []
        for sc in script.scenes:
            for ln in sc.lines:
                payload_lines.append({
                    "id": new_id(),
                    "character_id": char_ids.get(ln.character or ""),
                    "character": ln.character,
                    "original_text": ln.original_text,
                    "marked_text": ln.original_text,
                })
        text = dumps({
            "characters": [{"id": cid, "name": name} for name, cid in char_ids.items()],
            "lines": payload_lines,
        })
        try:
            return xai.estimate(None, body.mode, text, None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/projects/{project_id}/xai/estimate", tags=["xai"])
    def xai_estimate(project_id: str, body: XAIEstimateRequest) -> Dict[str, Any]:
        text = _lines_text(project_id, body.line_ids, body.text, body.mode)
        try:
            return xai.estimate(project_id, body.mode, text, body.line_ids)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/v1/projects/{project_id}/xai/requests", tags=["xai"])
    def xai_create(project_id: str, body: XAIEstimateRequest) -> Any:
        text = _lines_text(project_id, body.line_ids, body.text, body.mode)
        try:
            return xai.create_request(project_id, body.mode, text, body.line_ids, confirm=body.confirm)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ConfirmationRequired as exc:
            return JSONResponse(status_code=409, content={"detail": "confirmation required", "request": exc.log})
        except LimitExceeded as exc:
            raise HTTPException(status_code=402, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    @app.get("/api/v1/xai/requests/{request_id}", tags=["xai"], response_model=XAIRequestLogOut)
    def xai_get(request_id: str) -> Dict[str, Any]:
        try:
            project_id, log = store.find_xai_log(request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        log["project_id"] = project_id
        return log

    @app.post("/api/v1/xai/requests/{request_id}/confirm", tags=["xai"], response_model=XAIRequestLogOut)
    def xai_confirm(request_id: str) -> Dict[str, Any]:
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.confirm(project_id, request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except LimitExceeded as exc:
            raise HTTPException(status_code=402, detail=str(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    @app.post("/api/v1/xai/requests/{request_id}/reject", tags=["xai"], response_model=XAIRequestLogOut)
    def xai_reject(request_id: str) -> Dict[str, Any]:
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.reject(project_id, request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/xai/requests/{request_id}/accept", tags=["xai"], response_model=XAIRequestLogOut)
    def xai_accept(request_id: str, body: XAIAcceptRequest) -> Dict[str, Any]:
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.accept(project_id, request_id, mode=body.mode, line_ids=body.line_ids)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.get("/api/v1/projects/{project_id}/xai/logs", tags=["xai"], response_model=List[XAIRequestLogOut])
    def xai_logs(project_id: str) -> List[Dict[str, Any]]:
        return store.list_xai_logs(project_id)

    @app.get("/api/v1/projects/{project_id}/xai/logs.csv", tags=["xai"])
    def xai_logs_csv(project_id: str):
        content = xai.export_csv(project_id)
        return Response(content, media_type="text/csv")

    @app.get("/api/v1/projects/{project_id}/xai/usage", tags=["xai"])
    def xai_usage(project_id: str) -> Dict[str, Any]:
        return xai.usage_snapshot(project_id)

    @app.get("/api/v1/xai/session", tags=["xai"])
    def xai_session(project_id: Optional[str] = Query(None, description="If set, sum only this project's logs")) -> Dict[str, Any]:
        """Spend for the current local day, from XAIRequestLog.

        Uses actual_cost when present, otherwise estimated_cost.
        Does not call xAI.
        """
        logs = collect_logs(store, project_id)
        payload = session_spend(logs)
        payload["project_id"] = project_id
        return payload

    # ----- export -----

    @app.get("/api/v1/projects/{project_id}/export/marked-text", tags=["export"])
    def export_marked(project_id: str):
        text = export_bundle.marked_text(store, project_id)
        return PlainTextResponse(text)

    @app.get("/api/v1/projects/{project_id}/export/timecodes", tags=["export"])
    def export_timecodes(project_id: str, format: str = Query("csv", alias="format")):
        fmt = format.lower()
        if fmt == "json":
            return PlainTextResponse(export_bundle.timecodes_json(store, project_id), media_type="application/json")
        if fmt == "srt":
            return PlainTextResponse(export_bundle.timecodes_srt(store, project_id), media_type="application/x-subrip")
        return PlainTextResponse(export_bundle.timecodes_csv(store, project_id), media_type="text/csv")

    @app.post("/api/v1/projects/{project_id}/export/audio", tags=["export"])
    def export_audio(project_id: str, mode: str = Query("mix")):
        if mode == "per-line":
            paths = export_bundle.collect_line_wavs(store, project_id)
            return {"files": [str(p.relative_to(store.layout.project_dir(project_id))) for p in paths]}
        try:
            dest = render_mix(store, project_id)
        except RenderError:
            dest = export_bundle.concat_mix(store, project_id)
            rel = dest.relative_to(store.layout.project_dir(project_id))
            store.upsert_mix(project_id, {"output_path": str(rel).replace("\\", "/")})
        media = {
            ".wav": "audio/wav",
            ".flac": "audio/flac",
            ".mp3": "audio/mpeg",
        }.get(dest.suffix.lower(), "application/octet-stream")
        return FileResponse(dest, media_type=media, filename=dest.name)

    return app
