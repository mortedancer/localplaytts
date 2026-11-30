from __future__ import annotations

import hashlib
import json
import re
import logging
import threading

import os
from contextlib import asynccontextmanager
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from localplaytts.compat import utcnow_iso
from localplaytts import APP_NAME, DEFAULT_HOST, DEFAULT_PORT, __version__
from localplaytts.i18n import current_locale, negotiate, reset_current_locale, set_current_locale, t as i18n_t
from localplaytts.api.errors import http_error
from localplaytts.config import Settings
from localplaytts.export import bundle as export_bundle
from localplaytts.markup.ruaccent_adapter import RuAccentAdapter
from localplaytts.markup.syntax import parse_markup, plan_tts
from localplaytts.parse.script import parse_bytes, parse_text
from localplaytts.secret_store import SecretStore, runpod_key_status_payload, xai_key_status_payload
from localplaytts.storage.repo import AppStore
from localplaytts.export.render import RenderError, render_mix, tempo_timing
from localplaytts.audio import tempo as tempo_mod
from localplaytts.gpu import gpu_status, vram_snapshot
from localplaytts.tts.qwen import CUDAOOMError, QwenNotAvailable, VOICE_MODES, normalize_voice_mode, OOM_HINT
from localplaytts.tts.generation_queue import GenerationQueue, build_backend
from localplaytts.tts.presets import CHERRY_ORCHARD_NAME, CHERRY_ORCHARD_SCRIPT, CUSTOMVOICE_PRESETS
from localplaytts.tts.vram import recommend_model
from localplaytts.xai.service import ConfirmationRequired, InFlight, LimitExceeded, XAIService
from localplaytts.paid.journal import ACTIVE as ACTIVE_XAI
from fastapi.encoders import jsonable_encoder as jsonable
from localplaytts.xai.mock import transport_from_env
from localplaytts.jsonutil import dumps
from localplaytts.xai.session import collect_logs, session_spend
from localplaytts.api.schemas import (
    TrackClipOut,
    CharacterOut, LineOut, MixOut, ProjectOut, SceneOut, TrackOut, XAIRequestLogOut,
)

# ---------------------------------------------------------------------------
# Pydantic models use official spec §5 field names.
# Extra fields are documented in the description as additions.
# ---------------------------------------------------------------------------


# pc-run-fixes-6: one sample phrase and seed for every voice preview, so voices compare fairly.
PREVIEW_PHRASE = "\u0417\u0434\u0440\u0430\u0432\u0441\u0442\u0432\u0443\u0439\u0442\u0435. \u0422\u0430\u043A \u0437\u0432\u0443\u0447\u0438\u0442 \u043C\u043E\u0439 \u0433\u043E\u043B\u043E\u0441: \u0441\u043F\u043E\u043A\u043E\u0439\u043D\u043E, \u044F\u0441\u043D\u043E \u0438 \u0447\u0443\u0442\u044C-\u0447\u0443\u0442\u044C \u0432\u0437\u0432\u043E\u043B\u043D\u043E\u0432\u0430\u043D\u043D\u043E."
PREVIEW_SEED = 4242


class CopyReferenceBody(BaseModel):
    """pc-run-fixes-6: source character whose clone reference is copied."""
    project_id: str
    character_id: str


class RunpodSettleBody(BaseModel):
    """“Checked in the RunPod console”: what an unknown-outcome request really cost (0 = not billed)."""
    charged_usd: float = 0.0


class PreviewBody(BaseModel):
    """POST /tts/preview. pc-run-fixes-5 #7: must live at module level — defined inside
    create_app() with ``from __future__ import annotations`` FastAPI could not resolve it:
    the endpoint answered 422 (body read as a query parameter) and app.openapi() crashed."""

    speaker: Optional[str] = None
    text: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    seed: Optional[int] = None
    # pc-run-fixes-6 (blocker 1): preview any of the 3 modes before generating lines.
    # With project_id + character_id the saved profile is the base (clone: its reference);
    # mode / speaker / voice_description given here override it (unsaved form edits).
    mode: Optional[str] = None
    voice_description: Optional[str] = None
    instruct: Optional[str] = None
    project_id: Optional[str] = None
    character_id: Optional[str] = None
    # voices library B: Drama 3 (runpod_fish) by description + seed, or a library voice by id
    backend: Optional[str] = None
    fish_voice_id: Optional[str] = None


class FishImportBody(BaseModel):
    folder: Optional[str] = None


class FishAssignBody(BaseModel):
    voice_id: str


#: voice fields that change with a replaced reference (library voice / pinned take) and come back on restore
_VOICE_ROUTING_KEYS = ("mode", "backend", "seed", "fish_voice_id", "voice_name", "voice_description",
                       "temperature", "top_p", "pinned_from")


class RecheckBody(BaseModel):
    """Yuzi #2: re-run the quality check (garble ASR + heuristics) on lines that are already voiced."""
    scene_id: Optional[str] = None
    line_ids: Optional[List[str]] = None


class PinTakeBody(BaseModel):
    """“Pin take as a voice”: a preview (by name) or a line's take."""
    preview: Optional[str] = None
    line_id: Optional[str] = None
    audio_path: Optional[str] = None
    text: Optional[str] = None


class WarmupBody(BaseModel):
    mode: Optional[str] = None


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
    muted: Optional[bool] = None
    meta: Optional[Dict[str, Any]] = None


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
    require_voice: bool = Field(
        False, description="pc-run-fixes-6: refuse (409) when a character in scope has no voice "
                           "(no speaker / no reference / no description) instead of a default voice")
    confirm_token: Optional[str] = Field(
        None, description="pc-run-fixes-7: a paid batch (2+ lines on runpod_fish) needs the token from "
                          "POST /generate/estimate; without it → 428 with the estimate")


class TakeLabelBody(BaseModel):
    audio_path: str
    label: Optional[str] = None


class SelectTakeBody(BaseModel):
    audio_path: str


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
    scope: Optional[str] = Field(None, description="scene | selection | project; empty line_ids requires scope=project")
    confirm: bool = False


class XAIRetryRequest(BaseModel):
    confirm: bool = False


class XAISettleRequest(BaseModel):
    charged_usd: float = Field(0.0, ge=0, description="0 = not charged; otherwise the amount charged from console.x.ai")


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



def _build_id() -> str:
    """pc-run-fixes-8: the build this API runs (git HEAD of the checkout, short) — the web
    bundle embeds the same id at build time; a mismatch shows “The app was updated”."""
    env = (os.environ.get("LOCALPLAYTTS_BUILD_ID") or "").strip()
    if env:
        return env[:40]
    try:
        import subprocess

        root = Path(__file__).resolve().parents[3]
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(root), capture_output=True,
                             text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return "unknown"

def create_app(
    data_dir: Optional[Path] = None,
    settings_override: Optional[Dict[str, Any]] = None,
    xai_transport: Any = None,
    tts_backend: Any = None,
    runpod_transport: Any = None,
    xai_worker_autostart: bool = True,
    runpod_poller_autostart: bool = True,
) -> FastAPI:
    from localplaytts.tts import runpod_guard

    if runpod_guard.offline() or runpod_guard.xai_offline():  # tests / e2e: block *.runpod.ai / *.x.ai
        runpod_guard.install_socket_guard()
    settings = Settings(data_dir=data_dir, initial=settings_override)
    store = AppStore(settings.layout)
    secrets = SecretStore(settings.layout)
    try:
        # pc-run-fixes #1: canonical, cwd-independent reference paths (idempotent).
        from localplaytts.storage.migrate_paths import migrate_media_paths

        migrate_media_paths(store)
    except Exception:
        pass
    # pc-run-fixes-10: ONE ticket store per process for every RunPod call (queue, previews,
    # poller) — data/runpod_requests.sqlite + data/runpod_results/
    from localplaytts.paid.runpod_tickets import RunpodTickets

    if tts_backend is not None and getattr(tts_backend, "name", "") == "runpod_fish" \
            and getattr(tts_backend, "tickets", None) is not None:
        rp_tickets = tts_backend.tickets
    else:
        rp_tickets = RunpodTickets(settings.layout.runpod_requests_db, settings.layout.runpod_results_dir)
    backend = tts_backend or build_backend(settings.as_dict(), layout=settings.layout,
                                           key_provider=secrets.get_runpod_key, runpod_tickets=rp_tickets)
    queue = GenerationQueue(store, backend, settings.as_dict())
    queue.journal_path = settings.layout.queue_journal_path

    # ----- voices library B: Fish (runpod_fish) voices for single characters -----
    from localplaytts.tts.fish_voices import FishVoiceLibrary

    _shared_ledger: Dict[str, Any] = {}

    def _runpod_ledger():
        led = getattr(backend, "ledger", None)
        if led is None:
            led = _shared_ledger.get("led")
            if led is None:
                from localplaytts.tts.runpod_fish import SpendLedger
                led = _shared_ledger["led"] = SpendLedger(settings.layout.runpod_spend_path)
        return led

    _fish_backends: Dict[str, Any] = {}

    def _fish_backend(kind: str):
        """A configured RunpodFishTTS: ``queue`` (Fish-voiced lines in jobs) or ``preview``.
        Separate instances (a preview must not clobber a running job's spend), one ledger."""
        if kind in ("queue", "poller") and getattr(backend, "name", "") == "runpod_fish":
            return backend
        be = _fish_backends.get(kind)
        if be is None:
            from localplaytts.tts.runpod_fish import RunpodFishTTS

            be = RunpodFishTTS(settings.as_dict(), key_provider=secrets.get_runpod_key,
                               transport=_rp_transport(), ledger=_runpod_ledger(), tickets=rp_tickets,
                               endpoint_info_path=settings.layout.runpod_endpoint_path)
            be.attach_log(queue._log)
            _fish_backends[kind] = be
        be.apply_settings(settings.as_dict())
        return be

    _rp_shared: Dict[str, Any] = {}

    def _rp_transport():
        """pc-run-fixes-10: one RunPod transport for the queue, previews and the poller (the
        poller asks /status of jobs any of them sent)."""
        tr = _rp_shared.get("tr")
        if tr is None:
            if runpod_transport is not None:
                tr = runpod_transport
            elif getattr(backend, "name", "") == "runpod_fish":
                tr = backend.transport
            else:
                from localplaytts.tts.runpod_fish import transport_from_env as rp_transport
                tr = rp_transport()
            _rp_shared["tr"] = tr
        return tr

    def _paid_backends() -> List[Any]:
        out = [backend] if getattr(backend, "name", "") == "runpod_fish" else []
        for be in _fish_backends.values():
            if be not in out:
                out.append(be)
        return out

    queue.fish_backend_provider = lambda: _fish_backend("queue")
    fish_lib = FishVoiceLibrary(Path(settings.layout.root) / "voices_fish.json",
                                Path(settings.layout.root) / "voice_library")
    from localplaytts.voices.editor import VoiceEditorError, VoiceEditorStore
    from localplaytts.voices.avatar import AVATAR_FILENAME, MAX_BYTES as AVATAR_MAX_BYTES, AvatarError, assigned_voice_id, character_avatar_rel, prepare_avatar

    voice_editor = VoiceEditorStore(Path(settings.layout.root), fish_lib, CUSTOMVOICE_PRESETS)

    def _decorate_character(ch):
        if not ch:
            return ch
        out = dict(ch)
        pid = out.get("project_id")
        cid = out.get("id")
        rel = out.get("avatar_path")
        if pid and cid and rel:
            path = store.layout.project_dir(pid) / rel
            if path.is_file():
                out["has_avatar"] = True
                out["avatar_source"] = "character"
                out["avatar_url"] = "/api/v1/projects/%s/characters/%s/avatar?v=%d" % (pid, cid, int(path.stat().st_mtime))
                return out
        vid = assigned_voice_id(out.get("voice_profile"))
        av = voice_editor.avatar_path(vid) if vid else None
        if av is not None:
            out["has_avatar"] = True
            out["avatar_source"] = "voice"
            out["avatar_url"] = "/api/v1/voice-editor/voices/%s/avatar?v=%d" % (vid, int(av.stat().st_mtime))
            return out
        out["has_avatar"] = False
        out["avatar_source"] = None
        out["avatar_url"] = None
        return out

    store.decorate_character = _decorate_character
    from localplaytts.voices.workshop import DraftStore, PaidConfirm

    paid_confirm = PaidConfirm()
    voice_drafts = DraftStore(Path(settings.layout.root) / "voice_editor_drafts.json",
                              Path(settings.layout.root) / "voice_editor" / "drafts")
    from localplaytts.tts.preview_cache import PreviewCache, safe_name, sig_name

    previews = PreviewCache(Path(settings.layout.root) / "previews",
                            settings.get("preview_cache_max_mb") or 200, settings.get("preview_cache_max_files") or 400)

    def _fish_dirs() -> List[Path]:
        """Voice folders: setting voices_fish_dirs (';'-separated) or <data>/voices_fish +
        <data>/voice_candidates (the maintainer's Set B / Set A layouts)."""
        raw = str(settings.get("voices_fish_dirs") or settings.get("voices_fish_dir") or "")
        dirs = [Path(x.strip()).expanduser() for x in raw.replace("\n", ";").split(";") if x.strip()]
        root = Path(settings.layout.root)
        return dirs or [root / "voices_fish", root / "voice_candidates"]

    for _d in _fish_dirs():
        try:  # idempotent: unchanged voices are not rewritten
            if _d.is_dir():
                fish_lib.import_dir(_d)
        except Exception:  # noqa: BLE001 - a bad folder must not stop the API
            pass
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
    # pc-run-fixes-9: every xAI call is a persisted ticket run by a background worker (one call at
    # a time per project); unfinished tickets resume on startup — polling only, never a resend.
    from localplaytts.paid.journal import TicketWorker

    xai_worker = TicketWorker(xai.process_ticket, name="xai")
    xai.worker = xai_worker
    if xai_worker_autostart:
        try:
            xai.resume()
        except Exception:  # noqa: BLE001
            logging.getLogger("localplaytts").exception("xAI tickets: resume failed")

    # ----- pc-run-fixes-10 A3/A5/E: RunPod tickets survive a restart ----------------------------
    from localplaytts.tts.runpod_fish import RunpodPoller

    def _rp_apply(ticket: Dict[str, Any]) -> Optional[str]:
        """A saved RunPod answer nobody in this process waits for (after a restart, a line that
        gave up, a preview whose HTTP call dropped): applied or kept — never thrown away."""
        kind = ticket.get("kind") or "line"
        if kind == "preview":
            meta = ticket.get("meta") or {}
            name = meta.get("preview_name")
            raw = Path(ticket.get("raw_path") or "")
            if name and raw.is_file():
                from localplaytts.tts.runpod_fish import RunpodFishTTS
                dest = previews.path(name)
                RunpodFishTTS._write_resampled(raw.read_bytes(), dest, int(ticket.get("sample_rate") or 24000))
                if meta.get("preview_sig") is not None:
                    previews.store_meta(name, meta["preview_sig"], **dict(meta.get("preview_meta") or {},
                                                                         usd=ticket.get("usd"), ticket_id=ticket["id"]))
                rp_tickets.claim(ticket["id"], ("raw_saved",), "applied", take_path=str(dest))
                return "applied"
            rp_tickets.claim(ticket["id"], ("raw_saved",), "orphaned_applied")
            return "orphaned_applied"
        if kind == "line":
            return queue.apply_recovered_ticket(ticket, rp_tickets)
        rp_tickets.claim(ticket["id"], ("raw_saved",), "orphaned_applied")
        return "orphaned_applied"

    rp_poller = RunpodPoller(lambda: _fish_backend("poller"), rp_tickets, apply_hook=_rp_apply,
                             tick_s=float(settings.get("runpod_poller_tick_s") or 0.5),
                             initial_s=float(settings.get("runpod_fish_poll_s") or 2.0),
                             max_s=float(settings.get("runpod_fish_poll_max_s") or 15.0))
    try:
        rp_recovered = queue.recover_after_restart(rp_tickets, _runpod_ledger())
    except Exception:  # noqa: BLE001
        logging.getLogger("localplaytts").exception("restart recovery failed")
        rp_recovered = {}
    # E: voice-editor batches left «queued»/«running» by the previous process → «interrupted»
    # (finished drafts stay; the rest is started again with a fresh price confirmation)
    try:
        for b_ in voice_drafts.batches():
            if b_.get("status") in ("queued", "running"):
                voice_drafts.update_batch(b_["id"], status="interrupted",
                                          error="API restarted — the batch was interrupted; finished takes were kept; start the rest again (with a new price confirmation)")
                queue._log("WARN", "batch %s interrupted by an API restart" % b_["id"])
    except Exception:  # noqa: BLE001
        logging.getLogger("localplaytts").exception("batch recovery failed")
    if runpod_poller_autostart:
        rp_poller.start()

    def _rp_endpoint_refresh_loop() -> None:
        """D1: the endpoint's idleTimeout from RunPod at start and once an hour (free read)."""
        while not rp_poller.stop_event.is_set():
            try:
                be = _fish_backend("poller")
                if be.endpoint_id() and be.key_provider():
                    info = be.refresh_endpoint_info()
                    if info.get("error"):
                        queue._log("WARN", "RunPod: could not read endpoint settings (%s) — worker idle timeout from settings: %g s" % (info["error"], be.idle_timeout_s()))
            except Exception:  # noqa: BLE001
                pass
            rp_poller.stop_event.wait(3600)

    if runpod_poller_autostart and not settings.get("runpod_endpoint_refresh_disabled"):
        threading.Thread(target=_rp_endpoint_refresh_loop, name="runpod-endpoint-info", daemon=True).start()

    _billing_state: Dict[str, Any] = {"last": 0.0}

    def _reconcile(force: bool = False) -> Dict[str, Any]:
        """D3: RunPod billing by hour (free GET) → data/runpod_billing.json."""
        import time as _t
        if not force and _t.time() - _billing_state["last"] < 600:
            return {"skipped": i18n_t("status.skip_10min")}
        _billing_state["last"] = _t.time()
        be = _fish_backend("poller")
        from datetime import datetime as _dt, timedelta, timezone as _tz
        end = _dt.now(_tz.utc)
        start = end - timedelta(hours=48)
        res = be.fetch_billing(start.strftime("%Y-%m-%dT%H:00:00Z"), end.strftime("%Y-%m-%dT%H:%M:%SZ"))
        payload = {"fetched_at": utcnow_iso(), "endpoint_id": be.endpoint_id(), "error": res.get("error"),
                   "hours": res.get("hours") or []}
        prev = {}
        path = settings.layout.runpod_billing_path
        if path.is_file():
            try:
                prev = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prev = {}
        if res.get("error") and prev.get("hours"):
            payload["hours"] = prev["hours"]          # keep the last good data, show the error
        from localplaytts.paid.journal import atomic_write_json
        atomic_write_json(path, payload)
        return payload

    def _after_paid_job(be: Any, job_id: str) -> None:
        def run() -> None:
            try:
                be.check_health()
            except Exception:  # noqa: BLE001
                pass
            try:
                _reconcile(force=False)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=run, name="runpod-after-job", daemon=True).start()

    queue.after_paid_job = _after_paid_job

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
                        res = {"warning": i18n_t("garble.asr_check_failed", exc=exc)}
                    if res.get("warning"):
                        logging.getLogger("localplaytts").warning(res["warning"])
                        queue._log("WARN", res["warning"])
                    else:
                        queue._log("INFO", "Garble detector: ASR worker probe transcription succeeded")

                threading.Thread(target=_probe, daemon=True, name="garble-asr-startup-probe").start()
        except Exception:  # noqa: BLE001
            pass
        try:
            yield
        finally:
            await queue.stop()
            xai_worker.stop(timeout=2.0)
            # C/A5: stopping the API does NOT cancel RunPod tickets — the next start picks them up
            rp_poller.stop(timeout=2.0)
            store.close()

    app = FastAPI(
        title=APP_NAME,
        version=__version__,
        description=(
            "Local backend for voicing Russian plays. Official spec §5 field names "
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
            content={"detail": {"code": "cuda_oom", "message": str(exc) or i18n_t("error.cuda_oom"), "hint": i18n_t("error.free_gpu")}, "code": "cuda_oom", "hint": i18n_t("error.free_gpu")},
        )

    @app.exception_handler(QwenNotAvailable)
    async def _qwen_unavailable_handler(request, exc):  # type: ignore[no-untyped-def]
        return JSONResponse(status_code=503, content={"detail": str(exc), "code": "qwen_unavailable"})

    app.state.settings = settings
    app.state.store = store
    app.state.queue = queue
    app.state.xai = xai
    app.state.xai_worker = xai_worker
    app.state.secrets = secrets
    app.state.ruaccent = ruaccent
    app.state.rp_tickets = rp_tickets
    app.state.rp_poller = rp_poller
    app.state.rp_fish_backend = _fish_backend

    def get_store() -> AppStore:
        return store

    # ----- system -----

    build_id = _build_id()

    @app.middleware("http")
    async def _build_header(request, call_next):  # pc8: the open tab can tell it is outdated
        response = await call_next(request)
        response.headers["X-App-Build"] = build_id
        return response

    @app.middleware("http")
    async def _ui_locale(request, call_next):
        loc = negotiate(
            request.headers.get("X-UI-Locale") or request.headers.get("x-ui-locale"),
            request.query_params.get("locale"),
            request.headers.get("Accept-Language"),
            settings.get("ui_locale"),
        )
        token = set_current_locale(loc)
        try:
            response = await call_next(request)
            response.headers["X-UI-Locale"] = loc
            return response
        finally:
            reset_current_locale(token)

    @app.get("/api/v1/health", tags=["system"])
    def health() -> Dict[str, Any]:
        return {"ok": True, "name": APP_NAME, "title": i18n_t("app.title"), "version": __version__,
                "port": settings.get("port"), "build": build_id, "locale": current_locale()}

    def _garble_asr_status() -> Dict[str, Any]:
        from localplaytts.tts.garble import asr_status

        try:
            # pc-run-fixes-4: never block the status call on the worker probe (model load can
            # take ~20 s): mode=checking until the background probe has a result.
            return asr_status(settings.as_dict(), wait=False)
        except Exception as exc:  # noqa: BLE001
            return {"mode": "unavailable", "warning": i18n_t("garble.asr_unavailable", exc=exc)}

    @app.get("/api/v1/system/status", tags=["system"])
    def system_status() -> Dict[str, Any]:
        """Live TTS backend / device / GPU snapshot. Never invents demo figures."""
        try:
            gpu = gpu_status()
        except Exception:
            gpu = {"available": False, "label": i18n_t("gpu.no_data"), "gpu_name": None}
        loaded = getattr(backend, "_loaded_key", None)
        voice_mode = None
        if loaded and isinstance(loaded, (tuple, list)) and loaded:
            voice_mode = str(loaded[0])
        backend_name = settings.get("tts_backend") or getattr(backend, "name", None) or "mock"
        size = settings.get("qwen_model_size")
        gpu_available = bool(gpu.get("available"))
        gpu_label = gpu.get("label") or i18n_t("gpu.no_data")
        return {
            "ok": True,
            "version": __version__,
            "backend": backend_name,
            "qwen_model_size": size,
            "voice_mode": voice_mode,
            "gpu_available": gpu_available,
            "gpu_label": gpu_label if gpu_available else i18n_t("gpu.no_data"),
            "gpu_name": gpu.get("gpu_name") if gpu_available else None,
            "device": (gpu.get("gpu_name") or "GPU") if gpu_available else None,
            "available": gpu_available,
            "label": gpu_label if gpu_available else i18n_t("gpu.no_data"),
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
        # live job-limit / prefetch: already-created fish backends must see the patch now
        for be in list(_fish_backends.values()):
            if hasattr(be, "apply_settings"):
                try:
                    be.apply_settings(settings.as_dict())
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

    @app.get("/api/v1/runpod/status", tags=["system"])
    def runpod_status(project_id: Optional[str] = None) -> Dict[str, Any]:
        """Endpoint/key/limit/price + money spent (ledger). Never contacts Runpod."""
        led = _runpod_ledger()
        summary = led.summary(project_id)
        # R20: the CURRENT Fish job's spend — the queue's Fish backend when the main one is Qwen
        active = {}
        for be in _paid_backends():
            js = be.job_spend() if hasattr(be, "job_spend") else {}
            if js and not str(js.get("job_id") or "").startswith("preview-"):
                active = js
                break
        problem = (backend.config_problem() if hasattr(backend, "config_problem")
                   else _fish_backend("preview").config_problem())
        rp_be = _fish_backend("poller")
        billing = {}
        bpath = settings.layout.runpod_billing_path
        if bpath.is_file():
            try:
                billing = json.loads(bpath.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                billing = {}
        from datetime import datetime as _dt, timedelta as _td, timezone as _tz
        since = (_dt.now(_tz.utc) - _td(hours=24)).strftime("%Y-%m-%dT%H")
        provider_24h = round(sum(float(h.get("usd") or 0) for h in billing.get("hours") or []
                                 if str(h.get("time") or "")[:13] >= since), 6) if billing.get("hours") else None
        app_24h = round(sum(float(t.get("usd") or 0) for t in rp_tickets.list(limit=100000)
                            if str(t.get("completed_at") or "")[:13] >= since), 6)
        warn = None
        if provider_24h is not None and max(provider_24h, app_24h) > 0:
            diff = abs(provider_24h - app_24h) / max(provider_24h, app_24h)
            if diff > 0.30:
                warn = i18n_t("billing.mismatch", app=app_24h, runpod=provider_24h, pct=round(diff * 100))
        raw_dir = settings.layout.runpod_results_dir
        raw_files = len(list(raw_dir.glob("*"))) if raw_dir.is_dir() else 0
        out = {
            "backend_active": getattr(backend, "name", None) == "runpod_fish",
            # voices library B: tests/e2e refuse to run unless the Runpod transport is the offline mock
            "transport": type(_fish_backend("preview").transport).__name__,
            "offline": runpod_guard.offline(),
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
        # pc-run-fixes-10: unknown outcomes, idle tail source, billing reconcile (D1/D3/D4)
        from zoneinfo import ZoneInfo as _ZI
        day = _dt.now(_ZI("Europe/Moscow")).strftime("%Y-%m-%d")
        out.update({
            "possibly_spent_usd": rp_tickets.possibly_spent(),
            "tickets_active": len(rp_tickets.list(("submitting", "submitted", "in_queue", "in_progress",
                                                   "cancelling", "cancel_failed", "raw_saved"))),
            "tickets_unknown": [{"id": t["id"], "status": t["status"], "est_usd": t.get("est_usd"),
                                 "line_id": t.get("line_id"), "project_id": t.get("project_id"),
                                 "created_at": t.get("created_at")}
                                for t in rp_tickets.list(("submit_unknown", "expired"))
                                if (t.get("spend_state") or "possible") == "possible"][:50],
            "idle_timeout_s": rp_be.idle_timeout_s(), "idle_source": rp_be.idle_source(),
            "app_usd_24h": app_24h, "provider_usd_24h": provider_24h,
            "provider_error": billing.get("error"), "provider_fetched_at": billing.get("fetched_at"),
            "billing_warning": warn, "raw_files": raw_files, "ledger_corrupt_backup": (
                str(led.corrupt_path.name) if getattr(led, "corrupt_path", None) else None),
            "day": day,
        })
        return out

    @app.get("/api/v1/runpod/tickets", tags=["system"])
    def runpod_tickets(job_id: Optional[str] = None, line_id: Optional[str] = None, project_id: Optional[str] = None,
                       active: int = 0, limit: int = 200) -> List[Dict[str, Any]]:
        """pc-run-fixes-10: RunPod paid-call tickets (no key, no audio)."""
        statuses = ("submitting", "submitted", "in_queue", "in_progress", "cancelling", "cancel_failed",
                    "raw_saved") if active else None
        return rp_tickets.list(statuses, gen_job_id=job_id, project_id=project_id, line_id=line_id, limit=limit)

    @app.get("/api/v1/runpod/tickets/{ticket_id}", tags=["system"])
    def runpod_ticket(ticket_id: str) -> Dict[str, Any]:
        try:
            return rp_tickets.get(ticket_id)
        except KeyError:
            raise http_error(404, "error.ticket_not_found")

    @app.post("/api/v1/runpod/tickets/{ticket_id}/reprocess", tags=["system"])
    def runpod_reprocess(ticket_id: str) -> Dict[str, Any]:
        """A4: “Reprocess” — decode/apply the SAVED raw answer again; no network, no money."""
        try:
            t = rp_tickets.get(ticket_id)
        except KeyError:
            raise http_error(404, "error.ticket_not_found")
        if t["status"] not in ("raw_saved", "applied", "orphaned_applied") or not t.get("raw_path"):
            raise http_error(409, "error.ticket_no_response", status=t["status"])
        rp_tickets.update(ticket_id, status="raw_saved", error=None)
        try:
            result = _rp_apply(rp_tickets.get(ticket_id))
        except Exception as exc:  # noqa: BLE001
            rp_tickets.update(ticket_id, error="processing error: %s" % exc)
            raise http_error(422, "error.ticket_parse_failed", exc=exc)
        return dict(rp_tickets.get(ticket_id), result=result)

    @app.post("/api/v1/runpod/tickets/{ticket_id}/settle", tags=["system"])
    def runpod_settle(ticket_id: str, body: RunpodSettleBody) -> Dict[str, Any]:
        """An unknown outcome checked by the user in the RunPod console: “not billed” / “billed $Z”."""
        try:
            t = rp_tickets.get(ticket_id)
        except KeyError:
            raise http_error(404, "error.ticket_not_found")
        if t["status"] not in ("submit_unknown", "expired"):
            raise http_error(409, "error.ticket_outcome_known")
        usd = max(0.0, float(body.charged_usd or 0.0))
        rp_tickets.update(ticket_id, spend_state="settled", usd=usd, usd_source="billing")
        led = _runpod_ledger()
        job = t.get("gen_job_id") or "adhoc"
        led.update(job, add_usd=usd, possibly_spent_usd=rp_tickets.possibly_spent(gen_job_id=job))
        return rp_tickets.get(ticket_id)

    @app.post("/api/v1/runpod/reconcile", tags=["system"])
    def runpod_reconcile() -> Dict[str, Any]:
        """D3: RunPod billing by hour (free GET rest.runpod.io) → data/runpod_billing.json."""
        return _reconcile(force=True)


    def _drain_status() -> Dict[str, Any]:
        job_n = 0
        for proj in store.list_projects():
            for job in store.list_jobs(proj["id"]):
                if job.get("status") in ("queued", "running", "cancelling"):
                    job_n += 1
        batch_n = 0
        try:
            for b in voice_drafts.batches():
                if b.get("status") in ("queued", "running", "cancelling", "starting"):
                    batch_n += 1
        except Exception:
            batch_n = 0
        xai_n = 0
        for proj in store.list_projects():
            for row in store.list_xai_tickets(proj["id"]):
                if row.get("status") in ACTIVE_XAI:
                    xai_n += 1
        rp_n = 0
        try:
            rp_n = len(rp_tickets.list(("submitting", "submitted", "in_queue",
                                       "in_progress", "cancelling", "cancel_failed")))
        except Exception:
            rp_n = 0
        active = job_n + batch_n + xai_n + rp_n
        return {
            "draining": bool(getattr(app.state, "draining", False)),
            "since": getattr(app.state, "drain_since", None),
            "active_jobs": job_n,
            "active_batches": batch_n,
            "active_xai": xai_n,
            "active_runpod": rp_n,
            "active": active,
            "safe_to_restart": active == 0,
        }

    def _refuse_if_draining() -> None:
        if getattr(app.state, "draining", False):
            raise http_error(409, "error.api_draining")

    @app.get("/api/v1/admin/drain", tags=["system"])
    def admin_drain_status() -> Dict[str, Any]:
        return _drain_status()

    @app.post("/api/v1/admin/drain", tags=["system"])
    def admin_drain_start() -> Dict[str, Any]:
        from localplaytts.compat import utcnow_iso
        app.state.draining = True
        if not getattr(app.state, "drain_since", None):
            app.state.drain_since = utcnow_iso()
        return _drain_status()

    @app.post("/api/v1/admin/drain/resume", tags=["system"])
    def admin_drain_resume() -> Dict[str, Any]:
        app.state.draining = False
        app.state.drain_since = None
        return _drain_status()

    @app.delete("/api/v1/runpod/results", tags=["system"])
    def runpod_clear_results(
        older_than_days: float = 30.0,
        confirm: Optional[str] = Query(None, description="Pass confirm=all to delete everything when older_than_days < 1"),
    ) -> Dict[str, Any]:
        """A4: raw RunPod answers are kept ≥ 30 days and removed only by hand.
        older_than_days < 1 requires confirm=all, otherwise every raw file would be deleted."""
        import time as _t
        days = float(older_than_days)
        if days < 1.0 and str(confirm or "").lower() != "all":
            raise http_error(400, "error.results_purge_needs_confirm")
        raw_dir = settings.layout.runpod_results_dir
        n = 0
        cutoff = _t.time() - max(0.0, days) * 86400
        live = {t["id"] for t in rp_tickets.list(("raw_saved",) + ("submitting", "submitted", "in_queue",
                                                                  "in_progress", "cancelling", "cancel_failed"))}
        for f in raw_dir.glob("*") if raw_dir.is_dir() else []:
            if f.stem in live:
                continue
            try:
                if f.stat().st_mtime <= cutoff:
                    f.unlink()
                    n += 1
            except OSError:
                pass
        return {"removed": n, "left": len(list(raw_dir.glob("*"))) if raw_dir.is_dir() else 0}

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
        """GPU / VRAM snapshot. Never fails — returns “no data” when unknown."""
        try:
            status = gpu_status()
            snap = vram_snapshot()
            return {"ok": True, **status, "vram": snap}
        except Exception:
            return {"ok": True, "available": False, "label": i18n_t("gpu.no_data"), "vram": {"label": i18n_t("gpu.no_data"), "available": False}}

    @app.post("/api/v1/system/gpu/unload", tags=["system"])
    def unload_gpu() -> Dict[str, Any]:
        """Unload the TTS model, run gc, call torch.cuda.empty_cache, return free VRAM before and after.

        The UI button “Free GPU memory” calls this endpoint. Missing torch/CUDA
        yields “no data” and a 200 — the server never crashes.
        """
        try:
            result = backend.free_vram()
            if not result.get("available"):
                result["label"] = result.get("label") or i18n_t("gpu.no_data")
            return result
        except Exception:
            snap = {"label": i18n_t("gpu.no_data"), "available": False, "free_mib": None, "total_mib": None}
            return {
                "available": False,
                "label": i18n_t("gpu.no_data"),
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
                            "name": ch.get("name") or "Clone",
                            "kind": "cloned",
                            "gender": vp.get("gender") or "other",
                            "style_tags": vp.get("style_tags") or ["clone"],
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
            "note": i18n_t("qwen.mode_note"),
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
            extra_files: Dict[str, Path] = {}
            extra_text: Dict[str, str] = {}
            tmp_dir = None
            tempos = tempo_mod.TempoMap(store, project_id)
            manifest_extra = {"tempo": tempos.summary()}
            from localplaytts.sfx.cues import credits as _sfx_credits
            sfx_rows = _sfx_credits(store, project_id)
            if sfx_rows:  # pc7: CC BY credits travel with the archive
                manifest_extra["sfx_credits"] = sfx_rows
                extra_text["SFX_CREDITS.txt"] = "\n".join(
                    "%s: %s" % (r["cue_id"], r.get("credits") or " — ".join(x for x in (r.get("label"), r.get("author"), r.get("source_url"), r.get("license")) if x))
                    for r in sfx_rows) + "\n"
            if not tempos.all_identity:
                # D3: the archive carries what the export tempo produces: tempo timecodes and,
                # with audio, the mix rendered at that tempo (pitch kept).
                extra_text["exports/tempo/timecodes.csv"] = export_bundle.timecodes_csv(store, project_id)
                extra_text["exports/tempo/timecodes.srt"] = export_bundle.timecodes_srt(store, project_id)
                if include_audio:
                    import tempfile as _tf
                    tmp_dir = Path(_tf.mkdtemp(prefix="localplaytts-zipmix-"))
                    try:
                        mix_row = (store.list_mixes(project_id) or [{}])[0]
                        fmt = str(mix_row.get("format") or "wav").lower()
                        mixed = render_mix(store, project_id, dest=tmp_dir / ("mix.%s" % fmt),
                                           engine=settings.get("tempo_engine"))
                        extra_files["exports/tempo/mix_x%s.%s" % (("%g" % tempos.project).replace(".", "_"), fmt)] = mixed
                    except (RenderError, tempo_mod.TempoError) as exc:
                        manifest_extra["tempo"]["mix_error"] = str(exc)[:300]
            try:
                path = store.export_zip(
                    project_id,
                    include_audio=include_audio,
                    include_xai_log=include_xai_log,
                    xai_csv=csv,
                    extra_files=extra_files,
                    extra_text=extra_text,
                    manifest_extra=manifest_extra,
                )
            finally:
                if tmp_dir is not None:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
        except KeyError as exc:
            raise _http_keyerror(exc)
        return FileResponse(path, filename=path.name, media_type="application/zip")

    # ----- D3: export tempo (project / scene / line; the most specific wins) -----

    def _tempo_state(project_id: str) -> Dict[str, Any]:
        tempos = tempo_mod.TempoMap(store, project_id)
        out = tempos.summary()
        out["project_set"] = (store.get_project(project_id).get("settings") or {}).get("export_tempo")
        out["presets"] = list(tempo_mod.PRESETS)
        out["min"], out["max"] = tempo_mod.TEMPO_MIN, tempo_mod.TEMPO_MAX
        out["engine"] = tempo_mod.pick_engine(settings.get("tempo_engine"))
        out["effective"] = {lid: tempos.line_tempo(lid) for lid in tempos.line_scene}
        # the timeline's “at export tempo” view: every clip through the same warp as the render
        items: List[Dict[str, Any]] = []
        for tr in store.list_tracks(project_id):
            for c in tr.get("clips") or store.list_clips(project_id, track_id=tr["id"]):
                items.append({"id": c["id"], "start_time": float(c.get("start_time") or 0),
                              "duration": float(c.get("duration") or 0), "line_id": c.get("line_id"),
                              "kind": tr.get("type") or "voice"})
        warp = tempo_mod.build_warp(items, tempos)
        layout = {}
        for c in items:
            ns, ne = warp(c["start_time"]), warp(c["start_time"] + c["duration"])
            t = tempos.line_tempo(c["line_id"]) if c.get("line_id") else (
                c["duration"] / (ne - ns) if ne > ns else 1.0)
            layout[c["id"]] = {"start": round(ns, 4), "duration": round(c["duration"] / t if t else c["duration"], 4),
                               "tempo": round(t, 4)}
        out["layout"] = layout
        try:
            out["timing"] = tempo_timing(store, project_id)
        except Exception:  # noqa: BLE001 — estimate only
            out["timing"] = None
        return out

    @app.get("/api/v1/projects/{project_id}/tempo", tags=["export"])
    def get_tempo(project_id: str) -> Dict[str, Any]:
        try:
            return _tempo_state(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.put("/api/v1/projects/{project_id}/tempo", tags=["export"])
    def put_tempo(project_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        level = str(body.get("level") or "project")
        try:
            value = tempo_mod.clean_tempo(body.get("tempo"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        try:
            if level == "project":
                project = store.get_project(project_id)
                st = dict(project.get("settings") or {})
                if value is None or tempo_mod.is_identity(value):
                    st.pop("export_tempo", None)
                else:
                    st["export_tempo"] = value
                store.update_project(project_id, {"settings": st})
            elif level == "scene":
                store.set_scene_tempo(project_id, str(body.get("id") or ""), value)
            elif level == "line":
                ids = body.get("ids") or ([body.get("id")] if body.get("id") else [])
                if not ids:
                    raise http_error(422, "error.line_required")
                for lid in ids:
                    store.set_line_tempo(project_id, str(lid), value)
            else:
                raise HTTPException(status_code=422, detail="level: project | scene | line")
        except KeyError as exc:
            raise _http_keyerror(exc)
        return _tempo_state(project_id)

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
        mode: str = Form("replace"),
        after_scene_id: Optional[str] = Form(None),
        confirm_replace: Optional[str] = Form(None),
    ) -> Dict[str, Any]:
        """Import a script. ``mode=replace`` (default) replaces the whole structure; when voiced
        takes would be lost it needs ``confirm_replace=1`` (409 with what is there otherwise).
        ``mode=append`` (pc7 D8) adds the scenes at the end or after ``after_scene_id`` and maps
        speakers to existing characters; nothing that exists is touched."""
        store.get_project(project_id)
        mode = (mode or "replace").strip().lower()
        if mode not in ("replace", "append"):
            raise http_error(422, "error.mode_replace_or_append")
        if mode == "replace" and str(confirm_replace or "").lower() not in ("1", "true", "yes"):
            existing = store.list_lines(project_id)
            voiced = sum(1 for ln in existing if ln.get("audio_path"))
            if voiced:
                raise HTTPException(status_code=409, detail={
                    "code": "replace_needs_confirm",
                    "message": i18n_t("error.replace_needs_confirm"),
                    "scenes": len(store.list_scenes(project_id)), "lines": len(existing), "voiced": voiced})
        if mode == "append" and after_scene_id:
            try:
                store.get_scene(project_id, after_scene_id)
            except KeyError as exc:
                raise _http_keyerror(exc)
        payload = await file.read() if file is not None else None
        name = file.filename if file is not None else "script.txt"
        if payload:
            orig = settings.layout.project_originals(project_id)
            orig.mkdir(parents=True, exist_ok=True)
            (orig / Path(name).name).write_bytes(payload)
        script = _parse_incoming(text, fmt, payload, name)
        entities = script.to_entities(project_id)
        appended: Optional[Dict[str, Any]] = None
        if mode == "append":
            if not entities["scenes"]:
                raise http_error(422, "error.no_scenes_in_text")
            appended = store.append_script(project_id, entities["acts"], entities["scenes"], entities["characters"],
                                           entities["lines"], after_scene_id=after_scene_id or None)
        else:
            store.replace_script(project_id, entities["acts"], entities["scenes"], entities["characters"], entities["lines"])
        return {
            "mode": mode,
            "appended": appended,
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

    @app.delete("/api/v1/projects/{project_id}/characters/{character_id}", tags=["characters"], status_code=204)
    def delete_character(project_id: str, character_id: str) -> Response:
        """pc-run-fixes-6: remove a character WITHOUT lines (voice setup “Remove”); 409 otherwise."""
        try:
            store.delete_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ValueError as exc:
            raise http_error(409, "error.cannot_remove", exc=exc)
        return Response(status_code=204)

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference", tags=["characters"])
    async def upload_character_reference(
        project_id: str,
        character_id: str,
        file: UploadFile = File(...),
        transcript: Optional[str] = Form(None),
        normalize: Optional[bool] = Form(False),
        trim_start: Optional[float] = Form(None),
        trim_end: Optional[float] = Form(None),
        trim_auto: Optional[bool] = Form(False),
    ) -> Dict[str, Any]:
        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        filename = file.filename or "reference.wav"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".m4a", ".aac"}:
            raise http_error(422, "error.audio_types_wav_mp3_m4a")
        raw = await file.read()
        if not raw:
            raise http_error(422, "error.empty_file")
        if len(raw) > 10 * 1024 * 1024:
            raise http_error(422, "error.file_over_10mb")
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
            from localplaytts.audio import refcheck
            from localplaytts.audio.wavutil import read_pcm16_mono, write_pcm16_mono

            wants_trim = bool(trim_auto) or trim_start is not None or trim_end is not None
            if duration < 3 or (duration > 15 and not wants_trim) or duration > refcheck.MAX_UPLOAD_SEC:
                if duration > 15 and duration <= refcheck.MAX_UPLOAD_SEC:
                    pass  # handled below with a trim suggestion (pc-run-fixes-6, do_utra #4)
                else:
                    raise http_error(422, "error.reference_duration", duration=duration)
            conv = subprocess.run(
                ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "24000", str(converted)],
                capture_output=True, text=True,
            )
            if conv.returncode != 0 or not converted.is_file():
                raise http_error(422, "error.ffmpeg_convert_failed")
            # pc-run-fixes-5 #4: loudness/length check (a −36.5 dBFS reference made every
            # KIRA line 0.16 s of silence); optional normalization on request.
            ref_samples, ref_rate = read_pcm16_mono(converted)
            source_rel = None
            trim_info = None
            if duration > 15 and not wants_trim:
                # pc-run-fixes-6 (do_utra #4): no flat 422 any more — say how long it is and
                # propose the best 12 s (most speech, least noise) plus a waveform to pick from.
                a, b = refcheck.best_window(ref_samples, ref_rate)
                raise HTTPException(status_code=422, detail={
                    "code": "error.recording_too_long",
                    "message": i18n_t("error.recording_too_long", duration=duration),
                    "too_long": True,
                    "duration_sec": round(len(ref_samples) / ref_rate, 2),
                    "suggested": {"start": a, "end": b},
                    "peaks": refcheck.peaks(ref_samples),
                })
            if wants_trim:
                full_dur = len(ref_samples) / ref_rate
                if trim_auto and trim_start is None and trim_end is None:
                    a, b = refcheck.best_window(ref_samples, ref_rate)
                else:
                    a = max(0.0, float(trim_start or 0.0))
                    b = min(full_dur, float(trim_end if trim_end is not None else full_dur))
                if b - a < refcheck.MIN_SEC - 0.01 or b - a > refcheck.MAX_SEC + 0.01:
                    raise http_error(422, "error.segment_duration", a=a, b=b)
                if full_dur > 15 or a > 0 or b < full_dur:
                    # keep the whole upload next to the reference (the trim can be redone)
                    full_bytes = converted.read_bytes()
                    src_file = dest.with_name("%s.src.%s.wav" % (dest.stem, refcheck.bytes_digest(full_bytes)))
                    if not src_file.exists():
                        src_file.write_bytes(full_bytes)
                    source_rel = "audio/reference/%s" % src_file.name
                    ref_samples = list(ref_samples[int(a * ref_rate):int(b * ref_rate)])
                    write_pcm16_mono(converted, ref_samples, ref_rate)
                    trim_info = {"start": round(a, 2), "end": round(b, 2), "source_duration_sec": round(full_dur, 2)}
                    duration = len(ref_samples) / ref_rate
            ref_check = refcheck.check(ref_samples, ref_rate)
            original_rel = None
            if normalize and ref_check["quiet"]:
                # pc-run-fixes-6 #1: keep THIS upload (before the gain) as <id>.orig.<sha12>.wav
                upload_bytes = converted.read_bytes()
                backup = refcheck.original_backup_path(dest, refcheck.bytes_digest(upload_bytes))
                if not backup.exists():
                    backup.write_bytes(upload_bytes)
                original_rel = "audio/reference/%s" % backup.name
                before = ref_check["rms_dbfs"]
                ref_samples, gain = refcheck.normalize(ref_samples)
                write_pcm16_mono(converted, ref_samples, ref_rate)
                ref_check = refcheck.check(ref_samples, ref_rate)
                ref_check.update(normalized=True, gain_db=gain, rms_dbfs_before=before,
                                 original_file=backup.name)
            dest.write_bytes(converted.read_bytes())
        vp = dict(character.get("voice_profile") or {})
        vp["reference_audio_path"] = dest_rel
        vp["reference_filename"] = Path(filename).name  # pc-run-fixes-6: show the user's file name
        if source_rel:
            vp["reference_source_path"] = source_rel
            vp["reference_trim"] = trim_info
        else:
            vp.pop("reference_source_path", None)
            vp.pop("reference_trim", None)
        # the original belongs to this upload only; an upload without normalization IS the original
        if original_rel:
            vp["reference_original_path"] = original_rel
        else:
            vp.pop("reference_original_path", None)
        # content revision: a new/normalized reference must not reuse cached takes
        vp["reference_sha"] = refcheck.file_digest(dest)
        vp.setdefault("mode", "clone")
        if transcript:
            vp["reference_transcript"] = transcript
        updated = store.update_character(project_id, character_id, {"voice_profile": vp})
        updated["reference_duration_sec"] = round(duration, 2)
        if trim_info:
            updated["reference_trim"] = trim_info
        updated["reference_check"] = ref_check
        if ref_check["warnings"]:
            logging.getLogger("localplaytts").warning(
                "character %s reference: %s", character.get("name") or character_id, "; ".join(ref_check["warnings"]))
        return updated

    def _reference_file(project_id: str, character_id: str):
        from localplaytts.paths import resolve_voice_reference

        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        path = resolve_voice_reference(store.layout, project_id, character.get("voice_profile") or {})
        if path is None or not Path(path).is_file():
            raise http_error(404, "error.character_no_reference")
        return character, Path(path)

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}/reference/check", tags=["characters"])
    def check_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-5 #4: duration / RMS / peak / voiced share of the current reference."""
        from localplaytts.audio import refcheck

        _character, path = _reference_file(project_id, character_id)
        try:
            return refcheck.check_file(path)
        except (ValueError, OSError) as exc:
            raise http_error(422, "error.reference_read_failed", exc=exc)

    def _process_reference(project_id: str, character_id: str, op: str) -> Dict[str, Any]:
        """Normalize / denoise the reference in place, keeping the file as uploaded.

        pc-run-fixes-6 #1: the current upload is kept as <id>.orig.<sha12>.wav (named by its
        content, so a later upload gets its own backup); voice_profile.reference_original_path
        points at it and POST .../reference/restore-original puts it back. If the current file
        is already a processed copy of a kept original (normalize then denoise), the backup stays
        that original upload."""
        from localplaytts.audio import refcheck

        character, path = _reference_file(project_id, character_id)
        project_dir = store.layout.project_dir(project_id).resolve()
        if project_dir not in path.resolve().parents:
            raise http_error(422, "error.reference_outside_project")
        vp = dict(character.get("voice_profile") or {})
        before = refcheck.check_file(path)
        backup = None
        prev_orig = vp.get("reference_original_path")
        if prev_orig and vp.get("reference_sha") == refcheck.file_digest(path):
            cand = project_dir / prev_orig
            if cand.is_file():
                backup = cand
        if op == "denoise":
            res = refcheck.denoise_file(path, backup)
        else:
            res = refcheck.normalize_file(path, backup)
            res["rms_dbfs_before"] = before["rms_dbfs"]
        vp["reference_original_path"] = (
            (path.parent / res["original_file"]).resolve().relative_to(project_dir).as_posix())
        vp["reference_sha"] = refcheck.file_digest(path)
        store.update_character(project_id, character_id, {"voice_profile": vp})
        return res

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference/normalize", tags=["characters"])
    def normalize_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-5 #4: raise a quiet reference to ≈ −20 dBFS RMS (peak ≤ −1 dBFS)."""
        return _process_reference(project_id, character_id, "normalize")

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference/denoise", tags=["characters"])
    def denoise_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-6 (do_utra #2): “Denoise” — highpass 80 Hz + afftdn (ffmpeg,
        already required for uploads; pure-Python noise gate if it fails) + normalization.
        The upload is kept as .orig (restore-original puts it back)."""
        return _process_reference(project_id, character_id, "denoise")

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference/restore-original",
              tags=["characters"])
    def restore_character_reference(project_id: str, character_id: str) -> Dict[str, Any]:
        """pc-run-fixes-6 #1: put back the original kept by the last normalization (the backup
        file stays). Returns the check of the restored reference."""
        from localplaytts.audio import refcheck

        character, path = _reference_file(project_id, character_id)
        vp = dict(character.get("voice_profile") or {})
        project_dir = store.layout.project_dir(project_id).resolve()
        rel = vp.get("reference_original_path")
        orig = (project_dir / rel) if rel else None
        if orig is None or not orig.is_file() or project_dir not in orig.resolve().parents:
            raise http_error(404, "error.reference_original_missing")
        path.write_bytes(orig.read_bytes())
        vp.pop("reference_original_path", None)
        if vp.pop("reference_backup_reason", None) == "replaced":
            # a replaced reference (copy-from / library voice / pinned take) comes back with its text
            vp["reference_transcript"] = vp.pop("reference_original_transcript", None) or ""
            fn = vp.pop("reference_original_filename", None)
            if fn:
                vp["reference_filename"] = fn
            prev_voice = vp.pop("reference_original_voice", None)
            if isinstance(prev_voice, dict):
                for k in _VOICE_ROUTING_KEYS:
                    if prev_voice.get(k) is None:
                        vp.pop(k, None)
                    else:
                        vp[k] = prev_voice[k]
        vp["reference_sha"] = refcheck.file_digest(path)
        store.update_character(project_id, character_id, {"voice_profile": vp})
        res = refcheck.check_file(path)
        res["restored_from"] = orig.name
        return res

    def _install_reference(project_id: str, character_id: str, data: bytes, *, filename: str,
                           transcript: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Put a new reference WAV in place for a character (copy-from, library voice, pinned take).

        §13.6 #6: the reference it replaces is never lost — it is kept as
        ``<id>.orig.<sha12>.wav`` (same scheme as normalization) together with its transcript and
        file name, and “Restore the previous sample” (restore-original) puts both back."""
        from localplaytts.audio import refcheck

        try:
            target = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        project_dir = store.layout.project_dir(project_id)
        dest_rel = "audio/reference/%s.wav" % character_id
        dest = project_dir / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        vp = dict(target.get("voice_profile") or {})
        new_digest = refcheck.bytes_digest(data)
        if dest.is_file():
            old = dest.read_bytes()
            old_digest = refcheck.bytes_digest(old)
            if old_digest != new_digest:
                backup = refcheck.original_backup_path(dest, old_digest)
                if not backup.exists():
                    backup.write_bytes(old)
                vp["reference_original_path"] = "audio/reference/%s" % backup.name
                vp["reference_backup_reason"] = "replaced"
                vp["reference_original_transcript"] = vp.get("reference_transcript")
                vp["reference_original_filename"] = vp.get("reference_filename")
                vp["reference_original_voice"] = {k: vp.get(k) for k in _VOICE_ROUTING_KEYS}
        dest.write_bytes(data)
        for k in ("reference_source_path", "reference_trim"):
            vp.pop(k, None)
        vp.update({
            "reference_audio_path": dest_rel,
            "reference_sha": refcheck.file_digest(dest),
            "reference_filename": filename,
            "reference_transcript": transcript or "",
        })
        for k, v in (extra or {}).items():
            if v is None:
                vp.pop(k, None)
            else:
                vp[k] = v
        return store.update_character(project_id, character_id, {"voice_profile": vp})

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/reference/copy-from",
              tags=["characters"])
    def copy_character_reference(project_id: str, character_id: str, body: CopyReferenceBody) -> Dict[str, Any]:
        """pc-run-fixes-6 (manual §11 #8): “Assign” a cloned voice to another character copies
        the reference file and its transcript into the target project. §13.6 #6: the target's
        previous reference is backed up (restore-original)."""
        src_char, src_path = _reference_file(body.project_id, body.character_id)
        src_vp = src_char.get("voice_profile") or {}
        try:
            store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        extra = {"mode": "clone", "name": src_char.get("name"),
                 "backend": src_vp.get("backend") if src_vp.get("backend") == "runpod_fish" else None}
        return _install_reference(project_id, character_id, src_path.read_bytes(),
                                  filename=src_vp.get("reference_filename") or src_path.name,
                                  transcript=str(src_vp.get("reference_transcript") or ""), extra=extra)

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}/avatar", tags=["characters"])
    def get_character_avatar(project_id: str, character_id: str):
        try:
            ch = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        rel = ch.get("avatar_path")
        if rel:
            path = store.layout.project_dir(project_id) / rel
            if path.is_file():
                return FileResponse(path, media_type="image/webp", filename=path.name)
        vid = assigned_voice_id(ch.get("voice_profile"))
        av = voice_editor.avatar_path(vid) if vid else None
        if av is not None:
            return FileResponse(av, media_type="image/webp", filename=av.name)
        raise http_error(404, "error.character_no_avatar")

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/avatar", tags=["characters"])
    async def set_character_avatar(project_id: str, character_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
        try:
            store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        raw = await file.read(AVATAR_MAX_BYTES + 1)
        try:
            prepared = prepare_avatar(raw)
        except AvatarError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        rel = character_avatar_rel(character_id)
        dest = store.layout.project_dir(project_id) / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_bytes(prepared)
        tmp.replace(dest)
        return store.set_character_avatar_path(project_id, character_id, rel)

    @app.delete("/api/v1/projects/{project_id}/characters/{character_id}/avatar", tags=["characters"])
    def delete_character_avatar(project_id: str, character_id: str) -> Dict[str, Any]:
        try:
            ch = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        rel = ch.get("avatar_path")
        if rel:
            path = store.layout.project_dir(project_id) / rel
            if path.is_file():
                path.unlink()
        return store.set_character_avatar_path(project_id, character_id, None)

    @app.get("/api/v1/projects/{project_id}/characters/{character_id}/reference", tags=["characters"])
    def get_character_reference(project_id: str, character_id: str):
        try:
            character = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        rel = (character.get("voice_profile") or {}).get("reference_audio_path")
        if not rel:
            raise http_error(404, "error.no_reference_audio")
        from localplaytts.paths import resolve_media_path

        path = resolve_media_path(store.layout, project_id, rel)
        if path is None or not path.is_file():
            raise http_error(404, "error.reference_file_missing")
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
        patch = body.model_dump(exclude_unset=True)
        try:
            before = store.get_clip(project_id, clip_id)
            from localplaytts.sfx import cues as sfx_cues
            # pc7: a cue clip dragged by hand keeps its anchor line with a new offset
            if "start_time" in patch and "meta" not in patch and (before.get("meta") or {}).get("anchor"):
                meta = sfx_cues.offset_after_move(store, project_id, before, float(patch["start_time"]))
                if meta is not None:
                    patch["meta"] = meta
            out = store.update_clip(project_id, clip_id, patch)
            # a moved / re-timed line clip drags its cues along
            if before.get("line_id") and ("start_time" in patch or "duration" in patch):
                if sfx_cues.reanchor(store, project_id):
                    out = store.get_clip(project_id, clip_id)
            return out
        except KeyError as exc:
            raise _http_keyerror(exc)

    # ---- pc-run-fixes-7: SFX cue sheet import (“Import SFX markup”) ----
    @app.post("/api/v1/projects/{project_id}/sfx/import", tags=["tracks"])
    def import_sfx_cues(
        project_id: str,
        file: UploadFile = File(...),
        scene_id: Optional[str] = Form(default=None),
        files_dir: Optional[str] = Form(default=None),
    ) -> Dict[str, Any]:
        store.get_project(project_id)
        from localplaytts.sfx import cues as sfx_cues
        try:
            sheet = json.loads(file.file.read().decode("utf-8"))
        except Exception:
            raise http_error(400, "error.sfx_json_required")
        if not isinstance(sheet, dict):
            raise http_error(400, "error.sfx_json_required")
        try:
            return sfx_cues.import_sheet(store, project_id, sheet, scene_id=scene_id or None,
                                         files_dir=Path(files_dir) if files_dir else None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/projects/{project_id}/clips/{clip_id}/cue-file", tags=["tracks"], response_model=TrackClipOut)
    def replace_cue_file(project_id: str, clip_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
        from localplaytts.sfx import cues as sfx_cues
        filename = file.filename or "cue.wav"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".flac", ".aiff", ".aif", ".ogg"}:
            raise http_error(400, "error.audio_types_sfx")
        raw = file.file.read()
        if not raw:
            raise http_error(400, "error.empty_file")
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / ("cue" + suffix)
            src.write_bytes(raw)
            try:
                return sfx_cues.replace_cue_file(store, project_id, clip_id, src, filename)
            except KeyError as exc:
                raise _http_keyerror(exc)
            except RuntimeError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/v1/projects/{project_id}/sfx/credits", tags=["tracks"])
    def sfx_credits(project_id: str) -> List[Dict[str, Any]]:
        store.get_project(project_id)
        from localplaytts.sfx import cues as sfx_cues
        return sfx_cues.credits(store, project_id)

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
            raise http_error(400, "error.upload_track_types")
        filename = file.filename or "clip.wav"
        suffix = Path(filename).suffix.lower()
        if suffix not in {".wav", ".mp3", ".flac"}:
            raise http_error(400, "error.audio_types_wav_mp3_flac")
        import tempfile
        raw = file.file.read()
        if not raw:
            raise http_error(400, "error.empty_file")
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
            dest = render_mix(store, project_id, engine=settings.get("tempo_engine"))
        except tempo_mod.TempoError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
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

    def _generation_estimate(project_id: str, scope: str, target_ids: List[str], force: bool) -> Dict[str, Any]:
        """pc7: how many lines of this run go to the paid runpod_fish backend and the ledger price."""
        from localplaytts.tts.fish_voices import fish_description, routes_to_fish, with_voice_tag
        from localplaytts.tts.textprep import is_speakable

        line_ids = queue._resolve_line_ids(project_id, scope, target_ids)
        chars = {c["id"]: c for c in store.list_characters(project_id)}
        paid_ids: List[str] = []
        texts: List[str] = []
        free = 0
        skipped: List[Dict[str, Any]] = []   # pc8: every selected line not voiced is listed
        main_paid = getattr(backend, "name", "") == "runpod_fish"
        cached_pieces = 0
        for lid in line_ids:
            try:
                ln = store.get_line(project_id, lid)
            except KeyError:
                skipped.append({"line_id": lid, "reason": i18n_t("skip.line_not_found")})
                continue
            text = ln.get("marked_text") or ln.get("original_text") or ""
            ch = chars.get(ln.get("character_id") or "")
            if not is_speakable(text, ln.get("line_type"), character_name=(ch or {}).get("name")):
                skipped.append({"line_id": lid, "reason": i18n_t("skip.nothing_to_speak"), "text": text[:80]})
                continue
            will_synth = force or not ln.get("audio_path") or ln.get("status") != "ready"
            if not will_synth:
                skipped.append({"line_id": lid, "reason": i18n_t("skip.already_ready"), "text": text[:80]})
                continue
            if main_paid or (ch and routes_to_fish(ch.get("voice_profile"))):
                paid_ids.append(lid)
                desc = fish_description((ch or {}).get("voice_profile") or {})
                # pc-run-fixes-10 B4: price REQUESTS — a line split into Drama 3 pieces is N
                # requests (pc8: each carries the voice description); pieces already paid for
                # by a broken-off run come from the piece cache
                try:
                    req_texts = queue.fish_request_texts(project_id, ln, ch, desc)
                except Exception:  # noqa: BLE001
                    spoken = _plain_spoken(text)
                    req_texts = [with_voice_tag(spoken, desc) if desc else spoken]
                params = ln.get("params") or {}
                if params.get("fish_resume_seed") is not None:
                    done = set(int(i) for i in (params.get("fish_resume_done") or []))
                    cached_pieces += sum(1 for i in range(len(req_texts)) if i in done)
                    req_texts = [t for i, t in enumerate(req_texts) if i not in done]
                texts.extend(req_texts)
            else:
                free += 1
        sig = hashlib.sha1(("%s|%s|%s" % (project_id, ",".join(sorted(paid_ids)), int(bool(force)))).encode("utf-8")).hexdigest()[:16]
        if paid_ids and texts:
            est = _estimate("fish", texts, 1)
            retry = max(0, int(settings.get("runpod_fish_auto_retry") or 0))
            # B2: automatic repeats of a rejected paid take cost money too — the maximum is
            # what the limit reserves and what the dialog shows
            est["auto_retry"] = retry
            est["usd_max"] = round(est["usd_total"] * (1 + retry), 4)
            est["requests"] = est["jobs"]
            est["text"] = i18n_t(
                "estimate.lines_jobs",
                lines=len(paid_ids),
                jobs=est["jobs"],
                usd=est["usd_total"],
                retry=i18n_t("estimate.retry_suffix", usd=est["usd_max"]) if retry else "",
            )
        elif paid_ids:
            est = {"engine": "fish", "jobs": 0, "usd_each": 0.0, "usd_total": 0.0, "paid": False, "requests": 0,
                   "usd_max": 0.0, "auto_retry": 0, "text": i18n_t("estimate.chunks_cached")}
        else:
            est = {"engine": "free", "jobs": 0, "usd_each": 0.0, "usd_total": 0.0, "paid": False}
        est["cached_pieces"] = cached_pieces
        # pc-run-fixes-8: ANY paid run (even one line) is confirmed with the price first
        est.update({"lines": len(line_ids), "paid_lines": len(paid_ids), "free_lines": free,
                    "skipped": skipped, "line_ids": line_ids,
                    "scope_sig": "gen:%s" % sig, "needs_confirm": len(paid_ids) >= 1})
        return est

    @app.post("/api/v1/projects/{project_id}/generate/estimate", tags=["tts"])
    def generate_estimate(project_id: str, body: GenerateRequest) -> Dict[str, Any]:
        """pc7: price before “The whole scene” / re-voice: paid (runpod_fish) jobs + ledger cost; a paid
        batch gets a single-use confirm_token for POST /generate. Nothing is sent."""
        try:
            store.get_project(project_id)
            est = _generation_estimate(project_id, body.scope, body.target_ids, body.force)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if est["paid"]:
            est["confirm_token"] = paid_confirm.issue("generate", est["jobs"], est["usd_total"], est["scope_sig"])
        return est

    @app.post("/api/v1/projects/{project_id}/generate", tags=["tts"])
    def generate(project_id: str, body: GenerateRequest) -> Dict[str, Any]:
        store.get_project(project_id)
        # pc7/pc8: a paid run (1+ runpod_fish lines) is refused without a confirm token (428)
        try:
            gest = _generation_estimate(project_id, body.scope, body.target_ids, body.force)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if gest.get("paid") or gest.get("needs_confirm"):
            _refuse_if_draining()
        if gest.get("needs_confirm"):
            _need_confirm("generate", gest, body.confirm_token, gest["scope_sig"])
        if body.require_voice:
            try:
                line_ids = queue._resolve_line_ids(project_id, body.scope, body.target_ids)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            used = {store.get_line(project_id, lid).get("character_id") for lid in line_ids}
            missing = [row for row in _voice_check(project_id) if row["character_id"] in used and not row["ok"]]
            if missing:
                raise HTTPException(status_code=409, detail={
                    "code": "error.voices_missing",
                    "message": i18n_t(
                        "error.voices_missing",
                        n=len(missing),
                        suffix=i18n_t("error.character_suffix_one") if len(missing) == 1 else i18n_t("error.character_suffix_many"),
                        names="; ".join("%s — %s" % (m["name"], m["problem"]) for m in missing),
                    ),
                    "characters": missing,
                })
        try:
            return queue.enqueue(project_id, scope=body.scope, target_ids=body.target_ids, force=body.force)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except CUDAOOMError as exc:
            raise HTTPException(status_code=507, detail={"code": "cuda_oom", "message": str(exc) or i18n_t("error.cuda_oom"), "hint": i18n_t("error.free_gpu")})
        except QwenNotAvailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    def _voice_check(project_id: str) -> List[Dict[str, Any]]:
        from localplaytts.tts.voicecheck import voice_mode, voice_problem

        lines = store.list_lines(project_id)
        rows = []
        for ch in store.list_characters(project_id):
            problem = voice_problem(store.layout, project_id, ch)
            rows.append({
                "character_id": ch["id"], "name": ch.get("name"), "ok": problem is None,
                "problem": problem, "mode": voice_mode(ch.get("voice_profile")),
                "lines": sum(1 for ln in lines if ln.get("character_id") == ch["id"]),
            })
        return rows

    @app.get("/api/v1/projects/{project_id}/voice-check", tags=["characters"])
    def voice_check(project_id: str) -> List[Dict[str, Any]]:
        """pc-run-fixes-6: which characters have no usable voice yet (and why)."""
        try:
            store.get_project(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        return _voice_check(project_id)

    @app.post("/api/v1/projects/{project_id}/lines/{line_id}/takes/select", tags=["tts"])
    def select_take(project_id: str, line_id: str, body: SelectTakeBody) -> Dict[str, Any]:
        """pc-run-fixes-6: make one of the line's kept takes (params.takes) the current audio."""
        try:
            line = store.get_line(project_id, line_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        params = dict(line.get("params") or {})
        take = next((t for t in params.get("takes") or [] if t.get("audio_path") == body.audio_path), None)
        if take is None:
            raise http_error(404, "error.take_not_on_line")
        if not (store.layout.project_dir(project_id) / take["audio_path"]).is_file():
            raise http_error(404, "error.take_file_missing")
        if take.get("duration_sec"):
            params["duration_sec"] = take["duration_sec"]
        params.pop("tts_error", None)
        params.pop("tts_check", None)
        updated = store.update_line(project_id, line_id, {
            "audio_path": take["audio_path"], "status": "ready", "params": params})
        try:
            store.upsert_line_clip(project_id, updated, duration_sec=float(params.get("duration_sec") or 0.001))
        except Exception:  # noqa: BLE001
            pass
        return updated

    @app.patch("/api/v1/projects/{project_id}/lines/{line_id}/takes", tags=["tts"])
    def label_take(project_id: str, line_id: str, body: TakeLabelBody) -> Dict[str, Any]:
        """pc7 D6: give a kept take a label (“Fish ×1.5, quieter” …); empty label removes it."""
        try:
            line = store.get_line(project_id, line_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        params = dict(line.get("params") or {})
        takes = [dict(t) for t in params.get("takes") or []]
        take = next((t for t in takes if t.get("audio_path") == body.audio_path), None)
        if take is None:
            raise http_error(404, "error.take_not_on_line")
        label = (body.label or "").strip()[:80]
        if label:
            take["label"] = label
        else:
            take.pop("label", None)
        params["takes"] = takes
        return store.update_line(project_id, line_id, {"params": params})

    @app.get("/api/v1/projects/{project_id}/lines/{line_id}/takes/audio", tags=["tts"])
    def take_audio(project_id: str, line_id: str, path: str = Query(...)):
        """pc-run-fixes-6: play one kept take (only paths listed in the line's params.takes)."""
        try:
            line = store.get_line(project_id, line_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        if not any(t.get("audio_path") == path for t in (line.get("params") or {}).get("takes") or []):
            raise http_error(404, "error.take_not_on_line")
        f = store.layout.project_dir(project_id) / path
        if not f.is_file():
            raise http_error(404, "error.take_file_missing")
        return FileResponse(f, media_type="audio/wav", filename=f.name)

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
            out = store.request_cancel(project_id, job_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        if out.get("status") == "cancelling":
            # C (R4): requests of this job still WAITING in RunPod's queue are taken back at once
            # (/cancel); in-progress ones finish and are saved. Off the HTTP thread.
            def _rp_cancel() -> None:
                for be in _paid_backends():
                    try:
                        be.cancel_tickets(job_id)
                    except Exception:  # noqa: BLE001
                        pass
            threading.Thread(target=_rp_cancel, name="runpod-cancel-%s" % job_id[:8], daemon=True).start()
        return out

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
            raise HTTPException(status_code=507, detail={"code": "cuda_oom", "message": str(exc) or i18n_t("error.cuda_oom"), "hint": i18n_t("error.free_gpu")})
        except QwenNotAvailable as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        queue._log("INFO", "Retrying job %s → %s" % (job_id, new_job["id"]))
        return _enrich_job(project_id, new_job)

    @app.get("/api/v1/jobs", tags=["tts"])
    def list_all_jobs(active: int = 0, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """``active=1`` (G): only jobs still queued/running/cancelling — the editor and the
        timeline re-attach to them after a page reload."""
        rows: List[Dict[str, Any]] = []
        for proj in store.list_projects():
            if project_id and proj["id"] != project_id:
                continue
            for job in store.list_jobs(proj["id"]):
                if active and job.get("status") not in ("queued", "running", "cancelling"):
                    continue
                rows.append(_enrich_job(proj["id"], job))
        rows.sort(key=lambda j: j.get("created_at") or "", reverse=True)
        return rows

    @app.get("/api/v1/queue/journal", tags=["tts"])
    def queue_journal(since: Optional[str] = None, limit: int = 2000) -> List[Dict[str, Any]]:
        """E: the queue journal from var/queue_journal.jsonl (survives restarts; rotated 10 MB × 5)."""
        return queue.journal(since=since, limit=max(1, min(20000, int(limit))))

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
        """A short phrase in a voice, before any line is generated.

        Without project/character/mode: a ready-made speaker (legacy, file named by speaker).
        pc-run-fixes-6: any mode — custom_voice + speaker, voice_design + description, clone with
        the character's reference — and Fish voices (``backend=runpod_fish`` / ``fish_voice_id`` /
        a character pinned to runpod_fish). §13.6 #4: cached by a hash of what is synthesized
        (backend, model, mode, voice, text, seed, sampling) with an LRU cap; ``cached: true`` when
        served from disk."""
        from localplaytts.tts.base import TTSRequest
        from localplaytts.tts.fish_voices import routes_to_fish
        from localplaytts.tts.voicecheck import voice_mode

        phrase = (body.text or PREVIEW_PHRASE).strip()[:600]
        vp: Dict[str, Any] = {}
        if body.project_id and body.character_id:
            try:
                vp = dict(store.get_character(body.project_id, body.character_id).get("voice_profile") or {})
            except KeyError as exc:
                raise _http_keyerror(exc)
        wants_fish = bool(body.fish_voice_id) or (body.backend or "").strip().lower() == "runpod_fish" \
            or (body.mode or "").strip().lower() in ("fish_design", "fish")
        if not wants_fish and not body.mode and routes_to_fish(vp):
            wants_fish = True  # the character speaks through runpod_fish: preview it there too
        if wants_fish:
            return _fish_preview(body, vp)
        if body.mode:
            vp["mode"] = body.mode
        if body.speaker is not None:
            vp["qwen_speaker"] = body.speaker
        if body.voice_description is not None:
            vp["voice_description"] = body.voice_description
        legacy = not body.mode and not body.character_id
        mode = "custom_voice" if legacy else voice_mode(vp)
        ref_path = None
        if mode == "custom_voice":
            speaker = (str(vp.get("qwen_speaker") or "") or "Ryan").strip() or "Ryan"
            vp = dict(vp, mode="custom_voice", qwen_speaker=speaker)
        elif mode == "voice_design":
            if not str(vp.get("voice_description") or "").strip():
                raise http_error(422, "error.describe_voice_preview")
            speaker = None
        elif mode == "fish_design":
            return _fish_preview(body, vp)
        else:
            from localplaytts.tts.generation_queue import _ref_audio, _voice_with_resolved_ref

            ref_path = _ref_audio(vp, store.layout, body.project_id) if body.project_id else None
            if ref_path is None or not Path(ref_path).is_file():
                raise http_error(422, "error.upload_voice_sample_first")
            vp = _voice_with_resolved_ref(vp, ref_path)
            speaker = None
        seed = body.seed if body.seed is not None else PREVIEW_SEED
        resolver = getattr(backend, "resolved_model_id", None)
        try:
            model_id = resolver(mode) if callable(resolver) else ""
        except Exception:  # noqa: BLE001
            model_id = ""
        sig = {"b": getattr(backend, "name", "?"), "model": model_id, "m": mode, "s": speaker,
               "d": vp.get("voice_description") if mode == "voice_design" else None,
               "r": (vp.get("reference_sha") or (str(ref_path) if ref_path else None)) if mode == "clone" else None,
               "rt": vp.get("reference_transcript") if mode == "clone" else None,
               "t": phrase, "seed": seed, "i": body.instruct, "temp": body.temperature, "top_p": body.top_p,
               "sr": int(settings.get("sample_rate") or 24000)}
        # legacy: the file keeps the speaker's (sanitized) name for GET /tts/preview/{speaker}
        name = safe_name(speaker or "Ryan") if legacy else sig_name("p", sig)
        dest = previews.path(name)
        out = {"ok": True, "speaker": speaker, "mode": mode, "text": phrase, "seed": seed, "backend": sig["b"],
               "path": str(dest), "url": "/api/v1/tts/preview/%s" % name, "name": name}
        hit = previews.lookup(name, sig)
        if hit is not None:
            from localplaytts.audio.wavutil import duration_ms
            return dict(out, duration_ms=duration_ms(hit), cached=True)
        request = TTSRequest(
            text=phrase, instruct=body.instruct, speaker=speaker, voice_profile=vp,
            temperature=body.temperature, top_p=body.top_p, seed=seed, language="Russian",
            sample_rate=int(settings.get("sample_rate") or 24000),
            reference_audio=Path(ref_path) if ref_path else None,
            reference_transcript=vp.get("reference_transcript"),
            voice_description=vp.get("voice_description"),
        )
        tmp = dest.with_name(dest.stem + ".part.wav")
        try:
            result = backend.generate(request, tmp)
        except (QwenNotAvailable, CUDAOOMError) as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        Path(result.path).replace(dest)
        previews.store_meta(name, sig, text=phrase, spoken_plain=_plain_spoken(phrase), seed=seed, mode=mode,
                            speaker=speaker, backend=sig["b"])
        return dict(out, duration_ms=result.duration_ms, cached=False)

    def _plain_spoken(text: str) -> str:
        """What is actually heard: no [directions], <tags>, stress marks (reference_text of a pin)."""
        import re as _re

        s = _re.sub(r"\[[^\]]*\]|<[^>]*>", " ", text or "")
        s = s.replace("+", "").replace("\u0301", "")
        return _re.sub(r"\s+", " ", s).strip()

    _preview_lock = threading.Lock()

    def _fish_preview(body: PreviewBody, vp: Dict[str, Any],
                      ref: Optional[Tuple[Path, str]] = None) -> Dict[str, Any]:
        """Drama 3 preview on runpod_fish. Paid: cached by params, counted in the ledger under
        ``preview-YYYYMMDD`` (Moscow day) and capped by runpod_fish_job_limit_usd.

        * an *anchored* library voice / a character pinned to runpod_fish: its reference take +
          transcript (clone of the self-generated voice, no description tag);
        * a *design* voice: ``[description]`` tag + seed."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from localplaytts.audio.refcheck import file_digest
        from localplaytts.tts.base import TTSRequest
        from localplaytts.tts.fish_markup import to_drama3
        from localplaytts.tts.fish_voices import fish_description, profile_for, routes_to_fish, with_voice_tag
        from localplaytts.tts.generation_queue import _ref_audio
        from localplaytts.tts.runpod_fish import RunpodFatalError, RunpodFishError, RunpodSpendLimitError

        sample_text = None
        ref_path: Optional[Path] = None
        transcript = ""
        fish_voice_id = None
        if body.fish_voice_id:
            fv = fish_lib.get(body.fish_voice_id)
            if fv is None:
                raise http_error(404, "error.fish_voice_not_found", id=body.fish_voice_id)
            fish_voice_id = fv["id"]
            vp = {k: v for k, v in vp.items() if k not in ("temperature", "top_p")}
            vp.update(profile_for(fv))
            sample_text = fv.get("sample_text")
            lib_ref = fish_lib.file(fv["id"], "ref")
            if lib_ref is not None and fv.get("reference_transcript"):
                ref_path, transcript = lib_ref, str(fv["reference_transcript"])
        elif routes_to_fish(vp) and str(vp.get("mode") or "").lower() in ("clone", "base", "base_clone"):
            rp = _ref_audio(vp, store.layout, body.project_id) if body.project_id else None
            if rp is None or not Path(rp).is_file():
                raise http_error(422, "error.character_no_runpod_sample")
            ref_path, transcript = Path(rp), str(vp.get("reference_transcript") or "")
            if not transcript.strip():
                raise http_error(422, "error.drama3_sample_text")
            fish_voice_id = vp.get("fish_voice_id")
        if ref is not None:  # pc7 voice editor: the voice's anchor (or a candidate take) as the reference
            ref_path, transcript = Path(ref[0]), str(ref[1] or "")
            if not transcript.strip():
                raise http_error(422, "error.anchor_no_text")
        if body.voice_description is not None:
            vp["voice_description"] = body.voice_description
        desc = "" if ref_path else fish_description(vp)
        if not ref_path and not desc:
            raise http_error(422, "error.drama3_need_description")
        phrase = (body.text or sample_text or PREVIEW_PHRASE).strip()[:600]
        seed = body.seed if body.seed is not None else vp.get("seed")
        seed = int(seed if seed is not None else PREVIEW_SEED) & 0x7FFFFFFF
        temp = body.temperature if body.temperature is not None else vp.get("temperature")
        top_p = body.top_p if body.top_p is not None else vp.get("top_p")
        pieces = to_drama3(phrase, default_instruct=body.instruct or None,
                           break_mode=str(settings.get("runpod_fish_break_mode") or "tag"),
                           stress_mode=str(settings.get("runpod_fish_stress_mode") or "strip"),
                           split_ms=100000)
        spoken = " ".join(p["text"] for p in pieces if p.get("spoken")).strip()
        if not spoken:
            raise http_error(422, "error.nothing_to_speak")
        text = with_voice_tag(spoken, desc) if desc else spoken
        sig = {"b": "runpod_fish", "t": text, "seed": seed, "temp": temp, "top_p": top_p,
               "ref": file_digest(ref_path) if ref_path else None, "rt": transcript or None,
               "sr": int(settings.get("sample_rate") or 24000)}
        name = sig_name("f", sig)
        dest = previews.path(name)
        out = {"ok": True, "backend": "runpod_fish", "mode": "clone" if ref_path else "fish_design", "speaker": None,
               "text": phrase, "seed": seed, "voice_description": desc or None, "fish_voice_id": fish_voice_id,
               "anchored": bool(ref_path), "path": str(dest), "url": "/api/v1/tts/preview/%s" % name, "name": name}
        hit = previews.lookup(name, sig)
        if hit is not None:
            from localplaytts.audio.wavutil import duration_ms
            return dict(out, duration_ms=duration_ms(hit), cached=True, usd=0.0)
        fish = _fish_backend("preview")
        problem = fish.config_problem()
        if problem:
            raise HTTPException(status_code=409, detail=problem)
        job_id = "preview-" + datetime.now(ZoneInfo("Europe/Moscow")).strftime("%Y%m%d")
        tmp = dest.with_name(dest.stem + ".part.wav")
        with _preview_lock:
            led = _runpod_ledger()
            before = led.job(job_id)
            fish.begin_job(body.project_id or "", job_id)
            if fish._job is not None:  # previews of the day share one hard limit
                fish._job["usd"] = float(before.get("usd") or 0.0)
            status = "preview"
            try:
                req = TTSRequest(text=text, seed=seed, temperature=temp, top_p=top_p,
                                 sample_rate=int(settings.get("sample_rate") or 24000),
                                 reference_audio=ref_path, reference_transcript=transcript or None,
                                 voice_description=desc or None, seed_locked=True)
                # F: through tickets; an answer that arrives after the HTTP call dropped is put in
                # the cache, and the same preview again never pays twice (dedupe by signature)
                req.dedupe_key = "preview:" + name
                pmeta = dict(text=phrase, spoken_plain=_plain_spoken(spoken), seed=seed, backend="runpod_fish",
                             fish_voice_id=fish_voice_id, voice_description=desc or None, temperature=temp,
                             top_p=top_p, anchored=bool(ref_path))
                req.ticket_ctx = {"kind": "preview", "project_id": body.project_id or None, "preview_name": name,
                                  "preview_sig": sig, "preview_meta": pmeta}
                result = fish.generate(req, tmp)
            except RunpodSpendLimitError as exc:
                status = "limit"
                raise HTTPException(status_code=402, detail=str(exc))
            except RunpodFatalError as exc:
                status = "error"
                raise HTTPException(status_code=409, detail=str(exc))
            except RunpodFishError as exc:
                status = "error"
                raise HTTPException(status_code=502, detail=str(exc))
            finally:
                fish.end_job(job_id, status=status)
        Path(result.path).replace(dest)
        previews.store_meta(name, sig, text=phrase, spoken_plain=_plain_spoken(spoken), seed=seed,
                            backend="runpod_fish", fish_voice_id=fish_voice_id, voice_description=desc or None,
                            temperature=temp, top_p=top_p, anchored=bool(ref_path),
                            usd=float(result.meta.get("usd") or 0.0), ticket_id=result.meta.get("ticket_id"))
        return dict(out, duration_ms=result.duration_ms, cached=False, usd=float(result.meta.get("usd") or 0.0),
                    spent_today_usd=float(_runpod_ledger().job(job_id).get("usd") or 0.0),
                    limit_usd=fish.limit)

    @app.get("/api/v1/tts/preview/{name}", tags=["tts"])
    def tts_preview_file(name: str):
        """§13.6 #5: only plain names (``[A-Za-z0-9_-]``) inside data/previews — no traversal."""
        try:
            dest = previews.path(name)
        except ValueError:
            raise http_error(404, "error.sample_not_generated")
        if not dest.is_file():
            raise http_error(404, "error.sample_not_generated")
        return FileResponse(dest, media_type="audio/wav", filename=dest.name)

    @app.get("/api/v1/tts/previews/stats", tags=["tts"])
    def preview_stats() -> Dict[str, Any]:
        previews.configure(settings.get("preview_cache_max_mb"), settings.get("preview_cache_max_files"))
        return previews.stats()

    @app.delete("/api/v1/tts/previews", tags=["tts"])
    def clear_previews(include_paid: int = 0) -> Dict[str, Any]:
        """“Clear preview cache”: free previews (re-made on demand); paid Fish previews only
        with ``include_paid=1`` (“and paid (N files, ≈$X)”) — pc-run-fixes-10 F."""
        return previews.clear(include_paid=bool(include_paid))

    # ----- §13.6 #3: model warm-up and load status ---------------------------------------
    def _engine_state() -> Dict[str, Any]:
        st = dict(getattr(backend, "load_state", None) or {"state": "ready", "mode": None, "since": None})
        if st.get("since"):
            import time as _time
            st["elapsed_s"] = round(_time.time() - float(st["since"]), 1)
        st["backend"] = getattr(backend, "name", "?")
        st["warmup_supported"] = hasattr(backend, "warmup")
        return st

    def _start_warmup(mode: str) -> bool:
        if not hasattr(backend, "warmup"):
            return False
        st = getattr(backend, "load_state", {}) or {}
        if st.get("state") == "loading" or (st.get("state") == "ready" and st.get("mode") == mode):
            return False
        threading.Thread(target=backend.warmup, args=(mode,), name="tts-warmup", daemon=True).start()
        return True

    @app.get("/api/v1/tts/engine", tags=["tts"])
    def tts_engine() -> Dict[str, Any]:
        """state idle|loading|ready|error, the mode being loaded and elapsed seconds."""
        return _engine_state()

    @app.post("/api/v1/tts/warmup", tags=["tts"])
    def tts_warmup(body: Optional[WarmupBody] = None) -> Dict[str, Any]:
        """Load the model for a mode in the background (the voices library calls it on open)."""
        from localplaytts.tts.qwen import normalize_voice_mode

        mode = normalize_voice_mode((body.mode if body else None) or "custom_voice")
        started = _start_warmup(mode)
        return dict(_engine_state(), started=started)

    if bool(settings.get("qwen_warmup_on_start", False)) and getattr(backend, "name", "") == "qwen":
        _start_warmup("custom_voice")

    def _library_dirs() -> List[Path]:
        return _fish_dirs()

    # ----- voice editor (pc-run-fixes-7) -----

    def _assigned(project_id: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        """voice id → characters using it (fish_voice_id / editor_voice_id / qwen-<speaker>)."""
        out: Dict[str, List[Dict[str, Any]]] = {}
        projects = [store.get_project(project_id)] if project_id else store.list_projects()
        for pr in projects:
            try:
                chars = store.list_characters(pr["id"])
            except KeyError:
                continue
            for ch in chars:
                vp = ch.get("voice_profile") or {}
                keys = {vp.get("editor_voice_id"), vp.get("fish_voice_id")}
                if vp.get("mode") == "custom_voice" and vp.get("qwen_speaker") and not vp.get("editor_voice_id"):
                    keys.add("qwen-%s" % vp["qwen_speaker"])
                for k in keys:
                    if k:
                        out.setdefault(k, []).append({
                            "project_id": pr["id"], "project_name": pr.get("name"), "character_id": ch["id"],
                            "character_name": ch.get("name"), "voice_version": vp.get("editor_voice_version")})
        return out

    def _ve_error(exc: Exception):
        if isinstance(exc, KeyError):
            return HTTPException(status_code=404, detail=str(exc.args[0] if exc.args else exc))
        return HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/v1/voice-editor/voices", tags=["voice-editor"])
    def ve_list(project_id: Optional[str] = None) -> Dict[str, Any]:
        try:
            assigned = _assigned(project_id) if project_id else {}
        except KeyError as exc:
            raise _http_keyerror(exc)
        out = voice_editor.list(project_id, set(assigned))
        for group in ("shared", "project"):
            for card in out[group]:
                card["assigned"] = assigned.get(card["id"], [])
        return out

    @app.get("/api/v1/voice-editor/voices/{voice_id}", tags=["voice-editor"])
    def ve_get(voice_id: str) -> Dict[str, Any]:
        try:
            card = voice_editor.get(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        card["assigned"] = _assigned().get(voice_id, [])
        return card

    def _anchor_source(a: Any) -> Any:
        """None → “clear the anchor”; {"preview": name} (compare take) or {"draft": id} (batch variant)."""
        if a is None:
            return None
        if isinstance(a, dict) and a.get("draft"):
            try:
                d = voice_drafts.draft(str(a["draft"]))
                src = voice_drafts.draft_path(d["id"])
            except KeyError:
                raise http_error(404, "error.variant_not_found")
            if not src.is_file():
                raise http_error(404, "error.variant_file_missing")
            return {"path": src, "text": a.get("text") or d.get("spoken") or d.get("text") or "",
                    "seed": d.get("seed"), "from": i18n_t("label.variant_seed", label=d.get("batch_label") or i18n_t("label.batch"), seed=d.get("seed")),
                    "duration_s": (d.get("duration_ms") or 0) / 1000.0 or None}
        if isinstance(a, dict) and a.get("preview"):
            try:
                src = previews.path(str(a["preview"]))
            except ValueError:
                raise http_error(404, "error.take_not_found")
            if not src.is_file():
                raise http_error(404, "error.take_not_found_retry")
            meta = previews.meta(str(a["preview"]))
            return {"path": src, "text": a.get("text") or meta.get("spoken_plain") or "",
                    "seed": meta.get("seed"), "from": i18n_t("label.variant", **{"id": a["preview"]}),
                    "duration_s": meta.get("duration_s")}
        return "keep"

    def _mark_draft_picked(a: Any, how: str, voice_id: str) -> None:
        if isinstance(a, dict) and a.get("draft"):
            try:
                voice_drafts.mark_picked(str(a["draft"]), how, voice_id)
            except KeyError:
                pass

    @app.post("/api/v1/voice-editor/voices", tags=["voice-editor"], status_code=201)
    def ve_create(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """New voice; with ``anchor`` {draft|preview} a picked variant becomes its anchor right away
        (“Save as a voice”); the variant's seed becomes the voice's seed."""
        anchor = _anchor_source(body.get("anchor")) if body.get("anchor") else None
        params = dict(body.get("params") or {})
        if isinstance(anchor, dict) and anchor.get("seed") is not None:
            params["seed"] = int(anchor["seed"])
        try:
            out = voice_editor.create(params, scope=str(body.get("scope") or "shared"),
                                      project_id=body.get("project_id"),
                                      anchor=anchor if isinstance(anchor, dict) else None)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        _mark_draft_picked(body.get("anchor"), "voice", out["id"])
        if body.get("adopt_batches"):
            voice_drafts.adopt([str(b) for b in body["adopt_batches"]], out["id"], out["name"])
        return out

    @app.put("/api/v1/voice-editor/voices/{voice_id}", tags=["voice-editor"])
    def ve_save(voice_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """Save = a new version (v1, v2, …). ``anchor``: omitted → keep; null → “clear the anchor”;
        {"preview": name, "text": …} → a compare-strip take becomes the anchor."""
        anchor: Any = "keep"
        if "anchor" in body:
            anchor = _anchor_source(body.get("anchor"))
        params = dict(body.get("params") or {})
        if isinstance(anchor, dict) and anchor.get("seed") is not None and "seed" not in params:
            params["seed"] = int(anchor["seed"])  # D5: the seed confirmed with the reference
        try:
            out = voice_editor.save(voice_id, params, anchor=anchor, note=str(body.get("note") or ""))
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        _mark_draft_picked(body.get("anchor"), "anchor", voice_id)
        return out

    @app.post("/api/v1/voice-editor/voices/{voice_id}/rollback", tags=["voice-editor"])
    def ve_rollback(voice_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        try:
            return voice_editor.rollback(voice_id, int(body.get("version") or 0))
        except (KeyError, VoiceEditorError, TypeError, ValueError) as exc:
            raise _ve_error(exc)

    @app.post("/api/v1/voice-editor/voices/{voice_id}/duplicate", tags=["voice-editor"], status_code=201)
    def ve_duplicate(voice_id: str, body: Optional[Dict[str, Any]] = Body(None)) -> Dict[str, Any]:
        body = body or {}
        try:
            return voice_editor.duplicate(voice_id, name=body.get("name"), scope=str(body.get("scope") or "shared"),
                                          project_id=body.get("project_id"))
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)

    @app.delete("/api/v1/voice-editor/voices/{voice_id}", tags=["voice-editor"])
    def ve_delete(voice_id: str) -> Dict[str, Any]:
        try:
            voice_editor.delete(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        return {"deleted": voice_id}

    def _estimate(engine: str, texts: List[str], n: int = 1) -> Dict[str, Any]:
        """Jobs + price from the ledger price for N takes of each text; no request is sent."""
        texts = [t for t in texts if str(t).strip()] or ["Voice check."]
        n = max(1, int(n or 1))
        if engine != "fish":
            return {"engine": engine, "jobs": n * len(texts), "usd_each": 0.0, "usd_total": 0.0, "paid": False}
        be = _fish_backend("preview")
        # pc-run-fixes-8: the SAME function the queue's job limit uses (first request cold when
        # the shared worker state is cold, the rest warm — they are sent together)
        batch = be.estimate_batch(list(texts) * n)
        warm = [float(be.warm_usd(t)) for t in texts] * n
        total = round(float(batch["usd_total"]), 4)
        return {"engine": "fish", "jobs": len(warm), "usd_each": round(max(warm), 4), "usd_total": total, "paid": True,
                "cold_start": bool(batch["cold_start"]),
                "limit_usd": settings.get("runpod_fish_job_limit_usd"),
                "price_usd_per_s": settings.get("runpod_fish_gpu_price_usd_per_s"),
                "idle_timeout_s": batch.get("idle_timeout_s"), "idle_source": batch.get("idle_source")}

    def _need_confirm(kind: str, est: Dict[str, Any], token: Optional[str], scope: str = "") -> None:
        """Paid batch without a valid confirm token → 428 with the estimate (nothing is sent)."""
        if not est.get("paid"):
            return
        if not paid_confirm.consume(token, kind, int(est["jobs"]), scope):
            raise HTTPException(status_code=428, detail={
                "need_confirm": True, "kind": kind, "estimate": est,
                "code": "error.paid_confirm",
                "message": i18n_t(
                    "error.paid_confirm",
                    jobs=est["jobs"],
                    jobs_word=i18n_t("error.job_word_one") if est["jobs"] == 1 else i18n_t("error.job_word_many"),
                    usd=est["usd_total"],
                )})

    @app.post("/api/v1/voice-editor/estimate", tags=["voice-editor"])
    def ve_estimate(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """Price before a paid action: N Fish jobs for a phrase (no request is sent).
        ``kind`` variants|stability → a single-use confirm_token for that batch."""
        engine = str(body.get("engine") or "fish")
        texts = [str(t) for t in (body.get("texts") or [body.get("text") or ""])]
        n = max(1, min(4, int(body.get("n") or 1)))
        est = _estimate(engine, texts, n)
        if est["paid"]:
            est["confirm_token"] = paid_confirm.issue(str(body.get("kind") or "variants"), est["jobs"], est["usd_total"])
        return est

    # ----- pc7: batch variant generation (“Batch generation”) -------------------------
    # One batch = voices × phrases × seeds. Paid (Fish) batches need ONE confirm token for the
    # whole batch (POST /batches/estimate → confirm_token); jobs run in the background one by one;
    # every take is kept as a draft tied to the voice and the batch (never auto-deleted).
    import queue as _queue_mod
    import random as _random

    from localplaytts.voices.workshop import (DRIFT_WARN, MAX_BATCH_JOBS, MAX_BATCH_TEXTS as MAX_TEXTS,
                                              STABILITY_PHRASES)

    _batch_q: "_queue_mod.Queue[str]" = _queue_mod.Queue()
    _batch_cancel: set = set()
    _batch_worker: Dict[str, Any] = {"thread": None}

    def _draft_anchor(did: str) -> Tuple[Dict[str, Any], Optional[int]]:
        try:
            d = voice_drafts.draft(did)
            path = voice_drafts.draft_path(d["id"])
        except KeyError:
            raise http_error(404, "error.anchor_variant_not_found")
        return ({"path": str(path), "text": d.get("spoken") or d.get("text") or ""},
                int(d["seed"]) if d.get("seed") is not None else None)

    def _voice_for_batch(item: Dict[str, Any]) -> Dict[str, Any]:
        vid = item.get("voice_id")
        if vid:
            try:
                full = voice_editor.get(str(vid))
            except (KeyError, VoiceEditorError) as exc:
                raise _ve_error(exc)
            params = dict(full["params"], **{k: v for k, v in (item.get("params") or {}).items() if v is not None})
            apath = voice_editor.anchor_path(full["id"]) if full.get("has_anchor") else None
            anchor = {"path": str(apath), "text": (full.get("anchor") or {}).get("text") or ""} if apath else None
            if item.get("anchor_draft"):  # “Set as anchor” not saved yet: check the pending anchor
                anchor, seed = _draft_anchor(str(item["anchor_draft"]))
                if seed is not None:
                    params["seed"] = seed
            return {"voice_id": full["id"], "name": params.get("name") or full["name"], "params": params,
                    "version": full.get("version"), "anchor": anchor}
        params = dict(item.get("params") or {})
        anchor = None
        if item.get("anchor_draft"):  # an unsaved voice whose anchor is a picked draft
            anchor, seed = _draft_anchor(str(item["anchor_draft"]))
            if seed is not None:
                params["seed"] = seed
        return {"voice_id": None, "name": params.get("name") or i18n_t("label.new_voice"), "params": params, "version": None,
                "anchor": anchor}

    def _plan_batch(body: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(body.get("kind") or "variants")
        voices = [_voice_for_batch(v) for v in (body.get("voices") or [])][:8]
        if not voices:
            raise http_error(422, "error.select_at_least_one_voice")
        texts = [str(t).strip()[:600] for t in (body.get("texts") or []) if str(t).strip()][:MAX_TEXTS]
        if kind == "stability" and not texts:
            texts = list(STABILITY_PHRASES)
        if not texts:
            texts = ["\u0414\u043E\u0431\u0440\u044B\u0439 \u0432\u0435\u0447\u0435\u0440. \u0421\u0435\u0433\u043E\u0434\u043D\u044F \u0442\u0438\u0445\u0430\u044F \u043D\u043E\u0447\u044C, \u0438 \u043C\u043D\u0435 \u0435\u0441\u0442\u044C \u0447\u0442\u043E \u0440\u0430\u0441\u0441\u043A\u0430\u0437\u0430\u0442\u044C."]
        use_anchor = bool(body.get("use_anchor", kind == "stability"))
        rng = _random.Random(body.get("rng_seed"))
        jobs: List[Dict[str, Any]] = []
        for vi, v in enumerate(voices):
            p = v["params"]
            engine = str(p.get("engine") or "fish")
            if engine == "fish" and not (use_anchor and v["anchor"]) and not str(p.get("description") or "").strip():
                raise http_error(422, "error.voice_need_description", name=v["name"])
            if use_anchor and kind == "stability" and not v["anchor"]:
                raise http_error(422, "error.voice_need_anchor", name=v["name"])
            if engine == "qwen" and not p.get("qwen_speaker"):
                raise http_error(422, "error.voice_need_qwen_preset", name=v["name"])
            if body.get("seeds"):
                seeds = [int(x) & 0x7FFFFFFF for x in body["seeds"]][:16]
            elif body.get("seed_from") is not None and body.get("seed_to") is not None:
                a, b = int(body["seed_from"]), int(body["seed_to"])
                if b < a:
                    a, b = b, a
                seeds = list(range(a, min(b, a + 15) + 1))
            elif kind == "stability":
                seeds = [int(p.get("seed") or PREVIEW_SEED)]
            else:
                n = max(1, min(8, int(body.get("n") or 4)))
                first = int(p["seed"]) if p.get("seed") is not None else rng.randint(1, 2 ** 31 - 2)
                seeds = [first] + [rng.randint(1, 2 ** 31 - 2) for _ in range(n - 1)]
            for ti, t in enumerate(texts):
                for si, sd in enumerate(seeds):
                    jobs.append({"v": vi, "text": t, "seed": sd, "order": len(jobs)})
        if len(jobs) > MAX_BATCH_JOBS:
            raise http_error(422, "error.batch_too_large", n=len(jobs), max=MAX_BATCH_JOBS)
        engines = {str(v["params"].get("engine") or "fish") for v in voices}
        fish_texts = [j["text"] for j in jobs if str(voices[j["v"]]["params"].get("engine") or "fish") == "fish"]
        est = _estimate("fish", fish_texts, 1) if fish_texts else _estimate("qwen", [j["text"] for j in jobs], 1)
        est["jobs_total"] = len(jobs)
        import hashlib as _hl

        sig = _hl.sha1(json.dumps([[v["voice_id"], v["params"]] for v in voices] + [jobs, use_anchor, kind],
                                  ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
        return {"kind": kind, "voices": voices, "texts": texts, "jobs": jobs, "use_anchor": use_anchor,
                "estimate": est, "engines": sorted(engines), "sig": sig}

    def _plan_public(plan: Dict[str, Any]) -> Dict[str, Any]:
        return {"kind": plan["kind"], "jobs": len(plan["jobs"]), "texts": plan["texts"], "use_anchor": plan["use_anchor"],
                "voices": [{"voice_id": v["voice_id"], "name": v["name"],
                            "seeds": sorted({j["seed"] for j in plan["jobs"] if j["v"] == i})}
                           for i, v in enumerate(plan["voices"])],
                "estimate": plan["estimate"]}

    @app.post("/api/v1/voice-editor/batches/estimate", tags=["voice-editor"])
    def ve_batch_estimate(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """One total (jobs + price) for the whole batch and ONE confirm token for it. The random
        seeds are fixed by ``rng_seed`` (returned) — send it back with the start so the confirmed
        batch is exactly the one that runs."""
        body = dict(body)
        if body.get("rng_seed") is None:
            body["rng_seed"] = _random.randint(1, 2 ** 31 - 2)
        plan = _plan_batch(body)
        out = _plan_public(plan)
        out["rng_seed"] = body["rng_seed"]
        if plan["estimate"]["paid"]:
            out["confirm_token"] = paid_confirm.issue("batch", plan["estimate"]["jobs"],
                                                      plan["estimate"]["usd_total"], plan["sig"])
        if body.get("with_stability") and plan["kind"] == "variants":
            # the follow-up “Check stability” of the picked anchor, priced and confirmed in the
            # same dialog (one confirm for the session); its token covers len(STABILITY_PHRASES) jobs
            st = _estimate("fish" if "fish" in plan["engines"] else "qwen", list(STABILITY_PHRASES), 1)
            st["usd_total"] = round(sum((2.0 + float(settings.get("runpod_fish_est_gpu_s_per_char") or 0.1) * len(t))
                                        * float(settings.get("runpod_fish_gpu_price_usd_per_s") or 0)
                                        for t in STABILITY_PHRASES), 4) if st["paid"] else 0.0
            out["stability"] = st
            if st["paid"]:
                out["stability_token"] = paid_confirm.issue("batch", st["jobs"], st["usd_total"], "")
            out["total_jobs"] = out["estimate"]["jobs"] + st["jobs"]
            out["total_usd"] = round(out["estimate"]["usd_total"] + st["usd_total"], 4)
        return out

    def _synth_draft(plan_voice: Dict[str, Any], job: Dict[str, Any], use_anchor: bool,
                     project_id: Optional[str]) -> Dict[str, Any]:
        p = plan_voice["params"]
        engine = str(p.get("engine") or "fish")
        if engine == "qwen":
            return tts_preview(PreviewBody(mode="custom_voice", speaker=p.get("qwen_speaker"), text=job["text"],
                                           seed=job["seed"], temperature=p.get("temperature"), top_p=p.get("top_p")))
        ref = None
        if use_anchor and plan_voice.get("anchor"):
            ref = (Path(plan_voice["anchor"]["path"]), plan_voice["anchor"]["text"])
        return _fish_preview(PreviewBody(text=job["text"], seed=job["seed"], temperature=p.get("temperature"),
                                         top_p=p.get("top_p"), backend="runpod_fish", project_id=project_id,
                                         voice_description=None if ref else p.get("description")),
                             {"voice_description": p.get("description")}, ref=ref)

    def _run_batch(bid: str) -> None:
        from localplaytts.voices.workshop import analyze, drift

        b = voice_drafts.batch(bid)
        plan = b["plan"]
        voice_drafts.update_batch(bid, status="running")
        ref_pitch: Dict[int, Optional[float]] = {}
        if plan["kind"] == "stability":
            for i, v in enumerate(plan["voices"]):
                if v.get("anchor"):
                    try:
                        ref_pitch[i] = analyze(Path(v["anchor"]["path"]))["pitch_hz"]
                    except Exception:  # noqa: BLE001
                        ref_pitch[i] = None
            voice_drafts.update_batch(bid, ref_pitch={str(k): v for k, v in ref_pitch.items()})
        status = "done"
        for job in plan["jobs"]:
            if bid in _batch_cancel:
                status = "cancelled"
                break
            v = plan["voices"][job["v"]]
            try:
                r = _synth_draft(v, job, plan["use_anchor"], b.get("project_id"))
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail, ensure_ascii=False)
                voice_drafts.update_batch(bid, inc={"failed": 1}, error="seed %s: %s" % (job["seed"], detail))
                if exc.status_code in (402, 409, 503):  # spend limit / not configured / engine down: stop
                    status = "error"
                    break
                continue
            except Exception as exc:  # noqa: BLE001
                voice_drafts.update_batch(bid, inc={"failed": 1}, error="seed %s: %s" % (job["seed"], str(exc)[:200]))
                continue
            spoken = _plain_spoken(job["text"])
            a = analyze(Path(r["path"]), spoken, settings.as_dict())
            meta = {"voice_id": v["voice_id"], "voice_name": v["name"], "voice_version": v.get("version"),
                    "kind": plan["kind"], "batch_label": b.get("label"), "order": job["order"],
                    "engine": str(v["params"].get("engine") or "fish"), "text": job["text"], "spoken": spoken,
                    "seed": job["seed"], "anchored": bool(r.get("anchored")),
                    "params": {k: v["params"].get(k) for k in ("engine", "description", "qwen_speaker", "temperature",
                                                                "top_p", "max_new_tokens", "tempo", "gender")},
                    "duration_ms": a["duration_ms"], "pitch_hz": a["pitch_hz"], "asr": a["asr"],
                    "usd": float(r.get("usd") or 0.0), "cached": bool(r.get("cached"))}
            if plan["kind"] == "stability":
                meta["ref_pitch_hz"] = ref_pitch.get(job["v"])
                meta["drift"] = drift(a["pitch_hz"], ref_pitch.get(job["v"]))
            voice_drafts.add_draft(bid, Path(r["path"]), meta)
            voice_drafts.update_batch(bid, inc={"done": 1, "usd_spent": meta["usd"]})
        b = voice_drafts.batch(bid)
        if status == "done" and b.get("failed"):
            status = "partial" if b.get("done") else "error"
        summary = None
        if plan["kind"] == "stability":
            ds = [abs(d["drift"]) for d in voice_drafts.drafts(batch_id=bid) if d.get("drift") is not None]
            summary = {"max_drift": max(ds) if ds else None, "stable": (max(ds) <= DRIFT_WARN) if ds else None}
        voice_drafts.update_batch(bid, status=status, stability=summary)
        _batch_cancel.discard(bid)

    def _batch_loop() -> None:
        while True:
            bid = _batch_q.get()
            try:
                _run_batch(bid)
            except Exception as exc:  # noqa: BLE001
                try:
                    voice_drafts.update_batch(bid, status="error", error=str(exc)[:300])
                except KeyError:
                    pass

    @app.post("/api/v1/voice-editor/batches", tags=["voice-editor"], status_code=202)
    def ve_batch_start(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """Start a batch. Paid → needs the confirm_token from /batches/estimate (else 428 + estimate).
        ``sync`` (tests) runs it inline."""
        plan = _plan_batch(body)
        est = plan["estimate"]
        if est.get("paid"):
            _refuse_if_draining()
        if est["paid"] and not paid_confirm.consume(body.get("confirm_token"), "batch", int(est["jobs"]), plan["sig"]):
            raise HTTPException(status_code=428, detail={
                "need_confirm": True, "kind": "batch", "estimate": est,
                "code": "error.paid_batch_confirm",
                "message": i18n_t("error.paid_batch_confirm", jobs=est["jobs"], usd=est["usd_total"])})
        rec = voice_drafts.create_batch({"kind": plan["kind"], "plan": plan, "jobs": len(plan["jobs"]),
                                         "project_id": body.get("project_id"), "label": body.get("label"),
                                         "voices": _plan_public(plan)["voices"], "texts": plan["texts"],
                                         "estimate": est})
        if body.get("sync"):
            _run_batch(rec["id"])
        else:
            if _batch_worker["thread"] is None or not _batch_worker["thread"].is_alive():
                _batch_worker["thread"] = threading.Thread(target=_batch_loop, name="voice-batches", daemon=True)
                _batch_worker["thread"].start()
            _batch_q.put(rec["id"])
        out = {k: v for k, v in voice_drafts.batch(rec["id"]).items() if k != "plan"}
        return out

    @app.get("/api/v1/voice-editor/batches", tags=["voice-editor"])
    def ve_batches(voice_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return voice_drafts.batches(voice_id)

    @app.get("/api/v1/voice-editor/batches/{batch_id}", tags=["voice-editor"])
    def ve_batch(batch_id: str) -> Dict[str, Any]:
        try:
            b = {k: v for k, v in voice_drafts.batch(batch_id).items() if k != "plan"}
        except KeyError as exc:
            raise _http_keyerror(exc)
        b["drafts"] = voice_drafts.drafts(batch_id=batch_id)
        return b

    @app.post("/api/v1/voice-editor/batches/{batch_id}/cancel", tags=["voice-editor"])
    def ve_batch_cancel(batch_id: str) -> Dict[str, Any]:
        try:
            voice_drafts.batch(batch_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        _batch_cancel.add(batch_id)
        return {"cancelling": batch_id}

    @app.get("/api/v1/voice-editor/drafts", tags=["voice-editor"])
    def ve_drafts(batch_id: Optional[str] = None, voice_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return voice_drafts.drafts(batch_id=batch_id, voice_id=voice_id)

    @app.get("/api/v1/voice-editor/drafts/{draft_id}/audio", tags=["voice-editor"])
    def ve_draft_audio(draft_id: str):
        try:
            p = voice_drafts.draft_path(draft_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        if not p.is_file():
            raise http_error(404, "error.variant_file_missing")
        return FileResponse(p, media_type="audio/wav", filename=p.name)

    @app.post("/api/v1/voice-editor/drafts/delete", tags=["voice-editor"])
    def ve_drafts_delete(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """Manual delete only (selected drafts, or the unpicked drafts of one batch)."""
        ids = [str(x) for x in body.get("ids") or []]
        if body.get("batch_id") and body.get("unpicked"):
            ids += [d["id"] for d in voice_drafts.drafts(batch_id=str(body["batch_id"])) if not d.get("picked")]
        if not ids:
            raise http_error(422, "error.nothing_to_delete")
        return {"deleted": voice_drafts.delete_drafts(ids)}

    @app.post("/api/v1/voice-editor/voices/{voice_id}/assign", tags=["voice-editor"])
    def ve_assign(voice_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
        """“Assign…”: the voice (current version) to several characters. Already voiced takes are
        NOT touched — they show “made with an older voice version” (voice_ref differs)."""
        from localplaytts.tts.fish_voices import profile_for

        project_id = str(body.get("project_id") or "")
        ids = [str(x) for x in body.get("character_ids") or []]
        if not project_id or not ids:
            raise http_error(422, "error.select_project_and_characters")
        try:
            full = voice_editor.get(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        p = full["params"]
        ref = "%s@v%s" % (full["id"], full.get("version") or 1)
        out = {"voice_ref": ref, "assigned": [], "kept_takes": {}}
        for cid in ids:
            try:
                ch = store.get_character(project_id, cid)
                lines = [ln for ln in store.list_lines(project_id) if ln.get("character_id") == cid]
            except KeyError as exc:
                raise _http_keyerror(exc)
            out["kept_takes"][cid] = sum(1 for ln in lines if ln.get("audio_path") and
                                         (ln.get("params") or {}).get("voice_ref") != ref)
            tag = {"editor_voice_id": full["id"], "editor_voice_version": full.get("version") or 1, "voice_ref": ref,
                   "voice_name": p.get("name") or full["name"]}
            if str(p.get("engine") or "fish") == "qwen":
                vp = dict(ch.get("voice_profile") or {})
                for k in ("backend", "fish_voice_id", "seed"):
                    vp.pop(k, None)
                vp.update(tag, mode="custom_voice", qwen_speaker=p.get("qwen_speaker"),
                          temperature=p.get("temperature"), top_p=p.get("top_p"))
                store.update_character(project_id, cid, {"voice_profile": vp})
            else:
                fv = {"id": full["id"], "seed": int(p.get("seed") or PREVIEW_SEED), "name": p.get("name"),
                      "voice_tag": p.get("description"),
                      "sampling": {"temperature": p.get("temperature"), "top_p": p.get("top_p")},
                      "reference_transcript": (full.get("anchor") or {}).get("text") or ""}
                apath = voice_editor.anchor_path(full["id"]) if full.get("has_anchor") else None
                if apath is not None and fv["reference_transcript"]:
                    extra = profile_for(fv, "audio/reference/%s.wav" % cid)
                    for k in ("reference_audio_path", "reference_transcript"):
                        extra.pop(k, None)
                    extra.update(tag)
                    _install_reference(project_id, cid, apath.read_bytes(), filename="%s.wav" % (p.get("name") or full["id"]),
                                       transcript=fv["reference_transcript"], extra=extra)
                else:
                    vp = dict(ch.get("voice_profile") or {})
                    for key in ("temperature", "top_p"):
                        vp.pop(key, None)
                    vp.update(profile_for(fv), **tag)
                    store.update_character(project_id, cid, {"voice_profile": vp})
            out["assigned"].append({"character_id": cid, "character_name": ch.get("name")})
        return out

    @app.get("/api/v1/voice-editor/voices/{voice_id}/anchor", tags=["voice-editor"])
    def ve_anchor(voice_id: str, version: Optional[int] = None):
        p = voice_editor.anchor_path(voice_id, version)
        if p is None:
            raise http_error(404, "error.voice_no_anchor")
        return FileResponse(p, media_type="audio/mpeg" if p.suffix == ".mp3" else "audio/wav", filename=p.name)

    @app.get("/api/v1/voice-editor/voices/{voice_id}/avatar", tags=["voice-editor"])
    def ve_get_avatar(voice_id: str):
        try:
            p = voice_editor.avatar_path(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        if p is None:
            raise http_error(404, "error.voice_no_avatar")
        return FileResponse(p, media_type="image/webp", filename=p.name)

    @app.post("/api/v1/voice-editor/voices/{voice_id}/avatar", tags=["voice-editor"])
    async def ve_set_avatar(voice_id: str, file: UploadFile = File(...)) -> Dict[str, Any]:
        raw = await file.read(AVATAR_MAX_BYTES + 1)
        try:
            return voice_editor.set_avatar(voice_id, raw)
        except AvatarError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)

    @app.delete("/api/v1/voice-editor/voices/{voice_id}/avatar", tags=["voice-editor"])
    def ve_delete_avatar(voice_id: str) -> Dict[str, Any]:
        try:
            return voice_editor.delete_avatar(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)

    @app.get("/api/v1/voice-editor/voices/{voice_id}/export", tags=["voice-editor"])
    def ve_export(voice_id: str):
        try:
            payload = voice_editor.export_voice(voice_id)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", voice_id) + ".voice.json"
        return Response(json.dumps(payload, ensure_ascii=False), media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="%s"' % name})

    @app.post("/api/v1/voice-editor/import", tags=["voice-editor"], status_code=201)
    def ve_import(file: UploadFile = File(...)) -> Dict[str, Any]:
        raw = file.file.read(30 * 1024 * 1024 + 1)
        if len(raw) > 30 * 1024 * 1024:
            raise http_error(413, "error.voice_file_over_30mb")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise http_error(422, "error.voice_file_unreadable")
        import tempfile as _tf
        tmp = Path(_tf.mkdtemp(prefix="voice-import-"))
        try:
            return voice_editor.import_voice(payload, tmp)
        except (KeyError, VoiceEditorError) as exc:
            raise _ve_error(exc)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @app.get("/api/v1/voices/fish", tags=["voices"])
    def list_fish_voices() -> Dict[str, Any]:
        """Ready-made Fish Drama 3 voices (docs/voices_fish.md): anchored (tag + seed + pinned take)
        and design (tag + seed)."""
        dirs = _library_dirs()
        return {"voices": fish_lib.list(), "folder": "; ".join(str(d) for d in dirs),
                "folders": [{"path": str(d), "exists": d.is_dir()} for d in dirs],
                "folder_exists": any(d.is_dir() for d in dirs)}

    @app.get("/api/v1/voices/fish/{voice_id}/sample", tags=["voices"])
    def fish_voice_sample(voice_id: str):
        """The free listening sample shipped with the voice (no synthesis, no Runpod)."""
        p = fish_lib.file(voice_id, "sample") if re.match(r"^[A-Za-z0-9_.-]{1,80}$", voice_id) else None
        if p is None:
            raise http_error(404, "error.voice_no_sample")
        media = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
                 ".flac": "audio/flac"}.get(p.suffix.lower(), "application/octet-stream")
        return FileResponse(p, media_type=media, filename="%s%s" % (voice_id, p.suffix.lower()))

    @app.post("/api/v1/voices/fish/import", tags=["voices"])
    def import_fish_voices(body: Optional[FishImportBody] = None) -> Dict[str, Any]:
        """Import voices from a folder (Set A candidates.json, Set B voices.json, or generic
        files); without ``folder`` — all configured folders. Idempotent."""
        if body and body.folder:
            folders = [Path(body.folder).expanduser()]
            if not folders[0].is_dir():
                raise http_error(404, "error.voice_folder_not_found", path=folders[0])
        else:
            folders = [d for d in _library_dirs() if d.is_dir()]
            if not folders:
                raise http_error(404, "error.voice_folders_not_found", path="; ".join(str(d) for d in _library_dirs()))
        total: Dict[str, Any] = {"added": [], "updated": [], "unchanged": [], "errors": [], "folders": []}
        for f in folders:
            r = fish_lib.import_dir(f)
            for k in ("added", "updated", "unchanged", "errors"):
                total[k] += r[k]
            total["folders"].append(str(f))
        total["total"] = len(fish_lib.list())
        total["folder"] = str(folders[0])
        total["found"] = True
        return total

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/fish-voice", tags=["characters"],
              response_model=CharacterOut)
    def assign_fish_voice(project_id: str, character_id: str, body: FishAssignBody) -> Dict[str, Any]:
        """One click: the character speaks with this library voice through runpod_fish.
        Anchored voice → its pinned take is copied in as the reference (the previous one is
        backed up) and the character becomes a clone on runpod_fish; design voice → tag + seed.
        Other voice fields (ready speaker, …) are kept for switching back."""
        from localplaytts.tts.fish_voices import profile_for

        fv = fish_lib.get(body.voice_id)
        if fv is None:
            raise http_error(404, "error.fish_voice_not_found", id=body.voice_id)
        try:
            ch = store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        ref = fish_lib.file(fv["id"], "ref")
        if ref is not None and fv.get("reference_transcript"):
            extra = profile_for(fv, "audio/reference/%s.wav" % character_id)
            for k in ("reference_audio_path", "reference_transcript"):
                extra.pop(k, None)
            extra.setdefault("temperature", None)
            extra.setdefault("top_p", None)
            return _install_reference(project_id, character_id, ref.read_bytes(),
                                      filename="%s.wav" % (fv.get("name") or fv["id"]),
                                      transcript=str(fv["reference_transcript"]), extra=extra)
        vp = dict(ch.get("voice_profile") or {})
        for key in ("temperature", "top_p"):
            vp.pop(key, None)
        vp.update(profile_for(fv))
        try:
            return store.update_character(project_id, character_id, {"voice_profile": vp})
        except KeyError as exc:
            raise _http_keyerror(exc)

    _recheck_state: Dict[str, Dict[str, Any]] = {}
    _recheck_lock = threading.Lock()

    def _recheck_run(project_id: str, line_ids: List[str]) -> None:
        from localplaytts.audio.wavutil import read_pcm16_mono
        from localplaytts.tts.textprep import strip_spoken_remarks
        from localplaytts.tts.validate import validate_utterance

        st = _recheck_state[project_id]
        cfg = dict(queue.settings or {})
        project_dir = store.layout.project_dir(project_id).resolve()
        for lid in line_ids:
            if st.get("cancel"):
                break
            try:
                line = store.get_line(project_id, lid)
                rel = line.get("audio_path")
                src = (project_dir / rel).resolve() if rel else None
                if not src or project_dir not in src.parents or not src.is_file():
                    st["skipped"] += 1
                    continue
                names: List[str] = []
                if line.get("character_id"):
                    try:
                        ch = store.get_character(project_id, line["character_id"])
                        names = [ch.get("name")] + [str(a) for a in (ch.get("aliases") or [])]
                    except KeyError:
                        pass
                text = _plain_spoken(strip_spoken_remarks(line.get("marked_text") or line.get("original_text") or "", names))
                samples, rate = read_pcm16_mono(src)
                verdict = validate_utterance(text, samples, rate, cfg)
                params = dict(line.get("params") or {})
                if verdict.ok:
                    params.pop("garble_suspect", None)
                else:
                    params["garble_suspect"] = {"reason": verdict.reason[:300], "checked_at": utcnow_iso(),
                                                "audio_path": rel}
                    st["suspects"].append({"line_id": lid, "reason": verdict.reason[:300]})
                params["quality_checked_at"] = utcnow_iso()
                # a quality mark is not an edit: keep the status (update_line would make it stale)
                store.update_line(project_id, lid, {"params": params, "status": line.get("status")})
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the pass
                st["errors"].append({"line_id": lid, "error": str(exc)[:200]})
            finally:
                st["done"] += 1
        st["state"] = "done"
        st["finished_at"] = utcnow_iso()

    @app.post("/api/v1/projects/{project_id}/recheck", tags=["generation"])
    def recheck_quality(project_id: str, body: RecheckBody) -> Dict[str, Any]:
        """“Recheck” a voiced scene: the same check as during generation, on the audio as it is.
        A failing line keeps its audio and status; it gets params.garble_suspect (shown as “reject?”)."""
        try:
            store.get_project(project_id)
            all_lines = store.list_lines(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        lines = [l for l in all_lines if l.get("audio_path")
                 and (not body.scene_id or l.get("scene_id") == body.scene_id)
                 and (not body.line_ids or l.get("id") in set(body.line_ids))]
        with _recheck_lock:
            cur = _recheck_state.get(project_id)
            if cur and cur.get("state") == "running":
                return dict(cur)
            st = {"state": "running", "total": len(lines), "done": 0, "skipped": 0, "suspects": [], "errors": [],
                  "asr": bool((queue.settings or {}).get("tts_garble_check_enabled")),
                  "started_at": utcnow_iso()}
            _recheck_state[project_id] = st
        threading.Thread(target=_recheck_run, args=(project_id, [l["id"] for l in lines]),
                         name="recheck-%s" % project_id[:8], daemon=True).start()
        return dict(st)

    @app.get("/api/v1/projects/{project_id}/recheck", tags=["generation"])
    def recheck_status(project_id: str) -> Dict[str, Any]:
        st = _recheck_state.get(project_id)
        return dict(st) if st else {"state": "idle", "total": 0, "done": 0, "suspects": [], "errors": []}

    @app.post("/api/v1/projects/{project_id}/characters/{character_id}/pin-take", tags=["characters"],
              response_model=CharacterOut)
    def pin_take(project_id: str, character_id: str, body: PinTakeBody) -> Dict[str, Any]:
        """“Pin take as a voice” (the maintainer's recipe: [description] + seed → take A → take A is
        the reference of every other line). Pins a previewed (``preview``) or generated
        (``line_id`` [+ ``audio_path``]) take as reference_audio + reference_text, backs up the
        previous reference (restore-original), and switches the character to a clone on runpod_fish."""
        from localplaytts.audio import refcheck
        from localplaytts.audio.wavutil import read_pcm16_mono

        try:
            store.get_character(project_id, character_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        extra: Dict[str, Any] = {"mode": "clone", "backend": "runpod_fish"}
        if body.preview:
            try:
                src = previews.path(body.preview)
            except ValueError:
                raise http_error(404, "error.take_not_found")
            if not src.is_file():
                raise http_error(404, "error.take_not_found_retry")
            meta = previews.meta(body.preview)
            transcript = (body.text or meta.get("spoken_plain") or "").strip()
            if meta.get("seed") is not None:
                extra["seed"] = int(meta["seed"])
            for k in ("temperature", "top_p"):
                if meta.get(k) is not None:
                    extra[k] = meta[k]
            if meta.get("fish_voice_id"):
                extra["fish_voice_id"] = meta["fish_voice_id"]
            extra["pinned_from"] = {"preview": body.preview, "backend": meta.get("backend")}
            filename = i18n_t("download.take_wav", **{"id": body.preview})
        elif body.line_id:
            try:
                line = store.get_line(project_id, body.line_id)
            except KeyError as exc:
                raise _http_keyerror(exc)
            project_dir = store.layout.project_dir(project_id).resolve()
            rel = body.audio_path or line.get("audio_path")
            if not rel:
                raise http_error(422, "error.line_has_no_voiced_take")
            src = (project_dir / rel).resolve()
            if project_dir not in src.parents or not src.is_file():
                raise http_error(404, "error.take_file_missing")
            takes = (line.get("params") or {}).get("takes") or []
            take = next((t for t in takes if t.get("audio_path") == rel), {})
            transcript = (body.text or _plain_spoken(line.get("marked_text") or line.get("original_text") or "")).strip()
            seed = take.get("seed", line.get("seed"))
            if seed is not None:
                extra["seed"] = int(seed)
            extra["pinned_from"] = {"line_id": body.line_id, "audio_path": rel}
            filename = i18n_t("download.line_take_wav")
        else:
            raise http_error(422, "error.preview_or_line_required")
        if not transcript:
            raise http_error(422, "error.take_text_required")
        try:
            samples, rate = read_pcm16_mono(src)
        except Exception:  # noqa: BLE001
            raise http_error(422, "error.take_not_wav")
        dur = len(samples) / float(rate or 1)
        if dur < refcheck.MIN_SEC - 0.05:
            raise http_error(422, "error.take_too_short_for_sample", dur=dur)
        if dur > refcheck.MAX_SEC + 0.05:
            raise http_error(422, "error.take_too_long_for_sample", dur=dur)
        return _install_reference(project_id, character_id, src.read_bytes(), filename=filename,
                                  transcript=transcript, extra=extra)

    @app.post("/api/v1/demo/cherry-orchard", tags=["projects"])
    def create_cherry_demo() -> Dict[str, Any]:
        for proj in store.list_projects():
            if proj.get("name") == CHERRY_ORCHARD_NAME:
                return proj
        proj = store.create_project(CHERRY_ORCHARD_NAME)
        script = parse_text(CHERRY_ORCHARD_SCRIPT, fmt="txt")
        entities = script.to_entities(proj["id"])
        # pc-run-fixes-6: generation no longer falls back silently to a default voice, so the demo
        # gives each character a ready-made voice (round-robin over the presets) to stay playable.
        for i, ch in enumerate(entities["characters"]):
            vp = dict(ch.get("voice_profile") or {})
            if not vp.get("qwen_speaker") and CUSTOMVOICE_PRESETS:
                vp.setdefault("mode", "custom_voice")
                vp["qwen_speaker"] = CUSTOMVOICE_PRESETS[i % len(CUSTOMVOICE_PRESETS)]["id"]
                ch["voice_profile"] = vp
        store.replace_script(
            proj["id"],
            entities["acts"],
            entities["scenes"],
            entities["characters"],
            entities["lines"],
        )
        return store.get_project(proj["id"])

    @app.get("/api/v1/projects/{project_id}/lines/{line_id}/audio", tags=["tts"])
    def get_line_audio(project_id: str, line_id: str, tempo: Optional[float] = None):
        line = store.get_line(project_id, line_id)
        rel = line.get("audio_path")
        if not rel:
            raise HTTPException(status_code=404, detail="no audio for this line")
        path = store.layout.project_dir(project_id) / rel
        if not path.is_file():
            raise HTTPException(status_code=404, detail="audio file missing")
        path = _tempo_copy(project_id, path, tempo)
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    def _tempo_copy(project_id: str, path: Path, tempo: Optional[float]) -> Path:
        """D3: ``?tempo=1.5`` → a pitch-preserved stretched copy (cached in <project>/cache/tempo)."""
        if tempo is None or abs(float(tempo) - 1.0) < 1e-6:
            return path
        from localplaytts.audio.tempo import TempoError, playback_copy

        try:
            return playback_copy(path, float(tempo), store.layout.project_dir(project_id) / "cache" / "tempo",
                                 settings.get("tempo_engine") or "auto")
        except (TempoError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/v1/projects/{project_id}/clips/{clip_id}/audio", tags=["tracks"])
    def get_clip_audio(project_id: str, clip_id: str, tempo: Optional[float] = None):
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
        path = _tempo_copy(project_id, Path(path), tempo)
        return FileResponse(path, media_type="audio/wav", filename=path.name)

    # ----- xAI -----

    def _xai_select_lines(project_id: str, line_ids: Optional[List[str]], scope: Optional[str],
                          explicit: Optional[str]) -> tuple:
        """Resolve the lines of an xAI request. Empty ids without scope=project (and
        without an explicit text payload) is a 400 — it must not mean «the whole play»."""
        from localplaytts.xai.protect import classify_scope, line_scope_stats
        if explicit:
            return None, explicit, {"scope": classify_scope(scope, line_ids, 0) or "selection",
                                    "line_count": 0, "scene_count": 0, "scene_titles": [],
                                    "breakdown": {}}
        all_lines = store.list_lines(project_id)
        ids = [i for i in (line_ids or []) if i]
        kind = classify_scope(scope, ids, len(all_lines))
        if not ids and kind != "project":
            raise http_error(400, "error.empty_line_ids")
        if kind == "project" and not ids:
            chosen = all_lines
        else:
            wanted = set(ids)
            chosen = [ln for ln in all_lines if ln["id"] in wanted]
        scenes = store.list_scenes(project_id)
        stats = line_scope_stats(chosen, scenes)
        stats["scope"] = kind or "selection"
        stats["line_ids"] = [ln["id"] for ln in chosen]
        return chosen, None, stats

    def _lines_text(project_id: str, line_ids: Optional[List[str]], explicit: Optional[str],
                    mode: Optional[str] = None, scope: Optional[str] = None) -> str:
        if explicit:
            return explicit
        from localplaytts.xai.coverage import missing_features
        from localplaytts.xai.protect import protect_payload_line
        chosen, explicit_text, _stats = _xai_select_lines(project_id, line_ids, scope, explicit)
        if explicit_text:
            return explicit_text
        lines = chosen or []
        chars = {c["id"]: c for c in store.list_characters(project_id)}
        payload_lines = []
        for ln in lines:
            ch = chars.get(ln.get("character_id") or "")
            entry = {
                "id": ln["id"],
                "character_id": ln.get("character_id"),
                "character": (ch or {}).get("name"),
                "original_text": ln.get("original_text") or "",
            }
            marked = ln.get("marked_text") or ln.get("original_text") or ""
            if marked != entry["original_text"] or mode == "expand":
                # §2.6: unmarked lines are sent once (original_text only) — about half the input
                entry["marked_text"] = marked
            if mode == "expand":
                # pc-run-fixes-2 #5: “Expand the rest” sends each line's to-do (missing
                # stress/yo/emotion/pause + the exact words) so it reaches the thresholds.
                entry.update(missing_features(entry["marked_text"]))
            payload_lines.append(protect_payload_line(entry))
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
            raise http_error(422, "error.parse_failed", exc=exc)
        char_ids = {name: new_id() for name in script.characters}
        payload_lines = []
        for sc in script.scenes:
            for ln in sc.lines:
                payload_lines.append({
                    "id": new_id(),
                    "character_id": char_ids.get(ln.character or ""),
                    "character": ln.character,
                    "original_text": ln.original_text,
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
        _chosen, _explicit, stats = _xai_select_lines(project_id, body.line_ids, body.scope, body.text)
        text = _lines_text(project_id, stats.get("line_ids") or body.line_ids, body.text, body.mode, body.scope)
        try:
            est = xai.estimate(project_id, body.mode, text, stats.get("line_ids") or body.line_ids)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        est.update({k: stats[k] for k in ("scope", "line_count", "scene_count", "scene_titles", "breakdown") if k in stats})
        return est

    def _xai_reply(project_id: str, ticket: Dict[str, Any]) -> Any:
        """pc-run-fixes-9: the handler never waits for xAI. A ticket that finishes within
        ``xai_inline_wait_s`` (0.8 s: cache, fast mock) comes back 200; otherwise 202 + ticket."""
        import time as _time

        tid = ticket["id"]
        deadline = _time.monotonic() + float(settings.get("xai_inline_wait_s") if settings.get("xai_inline_wait_s") is not None else 0.8)
        view = ticket
        while view.get("status") in ACTIVE_XAI and _time.monotonic() < deadline:
            _time.sleep(0.02)
            view = xai.ticket_view(project_id, store.get_xai_log(project_id, tid))
        if view.get("status") in ACTIVE_XAI:
            return JSONResponse(status_code=202, content=jsonable(view))
        return view

    @app.post("/api/v1/projects/{project_id}/xai/requests", tags=["xai"])
    def xai_create(project_id: str, body: XAIEstimateRequest) -> Any:
        if body.confirm:
            _refuse_if_draining()
        _chosen, _explicit, stats = _xai_select_lines(project_id, body.line_ids, body.scope, body.text)
        ids = stats.get("line_ids") or body.line_ids
        text = _lines_text(project_id, ids, body.text, body.mode, body.scope)
        try:
            ticket = xai.create_request(project_id, body.mode, text, ids, confirm=body.confirm)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ConfirmationRequired as exc:
            return JSONResponse(status_code=409, content={"detail": "confirmation required", "request": jsonable(exc.log)})
        except InFlight as exc:
            return JSONResponse(status_code=409, content={"detail": "identical request in flight", "in_flight": jsonable(exc.ticket)})
        except LimitExceeded as exc:
            raise HTTPException(status_code=402, detail=_limit_text(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return _xai_reply(project_id, xai.ticket_view(project_id, ticket))

    def _limit_text(exc: LimitExceeded) -> str:
        kind_word = i18n_t("error.xai_limit_daily") if exc.kind == "daily" else i18n_t("error.xai_limit_project")
        return i18n_t("error.xai_limit", kind=exc.kind, kind_word=kind_word)

    @app.get("/api/v1/xai/requests/{request_id}", tags=["xai"], response_model=XAIRequestLogOut)
    def xai_get(request_id: str) -> Dict[str, Any]:
        try:
            project_id, log = store.find_xai_log(request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        return xai.ticket_view(project_id, log)

    @app.get("/api/v1/projects/{project_id}/xai/tickets", tags=["xai"])
    def xai_tickets(project_id: str, active: int = Query(0, description="1 = only unfinished tickets (top level)")) -> List[Dict[str, Any]]:
        """pc-run-fixes-9: the project's tickets, newest first; ``active=1`` → unfinished ones and
        those with an unknown outcome the user has not settled yet. Children of a chunked
        ticket are listed inside their parent."""
        try:
            store.get_project(project_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        rows = store.list_xai_tickets(project_id)
        rows = [r for r in rows if not r.get("parent_ticket_id")]
        if active:
            rows = [r for r in rows if r["status"] in ACTIVE_XAI or r["status"] in ("parse_error", "failed_parse")
                    or (r.get("spend_state") == "possible" and r["status"] in ("transport_error_unknown", "expired"))]
            # a failed_parse ticket that was resent automatically is shown through its retry ticket
            rows = [r for r in rows if not (r["status"] == "failed_parse" and store.xai_auto_retry_of(project_id, r["id"]))]
        return [xai.ticket_view(project_id, r) for r in reversed(rows)]

    @app.post("/api/v1/xai/requests/{request_id}/confirm", tags=["xai"])
    def xai_confirm(request_id: str) -> Any:
        _refuse_if_draining()
        try:
            project_id, _ = store.find_xai_log(request_id)
            ticket = xai.confirm(project_id, request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except LimitExceeded as exc:
            raise HTTPException(status_code=402, detail=_limit_text(exc))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        return _xai_reply(project_id, ticket)

    @app.post("/api/v1/xai/requests/{request_id}/reparse", tags=["xai"])
    def xai_reparse(request_id: str) -> Dict[str, Any]:
        """Re-run parsing / diff / coverage from the saved raw.json — zero network calls, free."""
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.reparse(project_id, request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.post("/api/v1/xai/requests/{request_id}/check", tags=["xai"])
    def xai_check(request_id: str) -> Dict[str, Any]:
        """“Check the reply”: poll again (free) if xAI gave a request id; else console.x.ai."""
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.check(project_id, request_id)
        except KeyError as exc:
            raise _http_keyerror(exc)

    @app.post("/api/v1/xai/requests/{request_id}/retry", tags=["xai"])
    def xai_retry(request_id: str, body: XAIRetryRequest) -> Any:
        """“Retry (≈$X)”: a NEW ticket (attempt+1). Without ``confirm`` → 409 + the estimate."""
        if body.confirm:
            _refuse_if_draining()
        try:
            project_id, _ = store.find_xai_log(request_id)
            ticket = xai.retry(project_id, request_id, confirm=body.confirm)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ConfirmationRequired as exc:
            return JSONResponse(status_code=409, content={"detail": "confirmation required", "request": jsonable(exc.log)})
        except InFlight as exc:
            return JSONResponse(status_code=409, content={"detail": "identical request in flight", "in_flight": jsonable(exc.ticket)})
        except LimitExceeded as exc:
            raise HTTPException(status_code=402, detail=_limit_text(exc))
        return _xai_reply(project_id, ticket)

    @app.post("/api/v1/xai/requests/{request_id}/settle", tags=["xai"])
    def xai_settle(request_id: str, body: XAISettleRequest) -> Dict[str, Any]:
        """fixes-10 J1: “checked in console.x.ai: billed $Z” (0 = not billed)."""
        try:
            project_id, _ = store.find_xai_log(request_id)
            return xai.settle(project_id, request_id, body.charged_usd)
        except KeyError as exc:
            raise _http_keyerror(exc)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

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
            try:
                paths = export_bundle.collect_line_wavs(store, project_id, settings.get("tempo_engine"))
            except tempo_mod.TempoError as exc:
                raise HTTPException(status_code=422, detail=str(exc))
            return {"files": [str(p.relative_to(store.layout.project_dir(project_id))) for p in paths]}
        try:
            dest = render_mix(store, project_id, engine=settings.get("tempo_engine"))
        except tempo_mod.TempoError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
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
