from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

from localplaytts.paths import DataLayout, default_data_dir
from localplaytts.xai.pricing import default_price_table
from localplaytts.i18n import t

# Default pause inserted when the markup contains a bare ellipsis «...».
DEFAULT_ELLIPSIS_BREAK_MS = 400
DEFAULT_CONFIRM_THRESHOLD_USD = 0.05
DEFAULT_NEAR_LIMIT_RATIO = 0.8
DEFAULT_CHARS_PER_TOKEN = 3.0  # rough RU/multilingual approximation, not official
DEFAULT_SAMPLE_RATE = 24000
DEFAULT_LANGUAGE = "Russian"

# Local model dirs on the maintainer's Windows PC (already downloaded). Override via env
# on Linux / the box; a missing path is a clear error, never a crash or a download.
DEFAULT_QWEN_CUSTOMVOICE_PATH = os.environ.get(
    "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
    r"D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-CustomVoice",
)
DEFAULT_QWEN_BASE_PATH = os.environ.get(
    "LOCALPLAYTTS_QWEN_BASE",
    r"D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-Base",
)
DEFAULT_QWEN_VOICEDESIGN_PATH = os.environ.get(
    "LOCALPLAYTTS_QWEN_VOICEDESIGN",
    r"D:\models\Qwen3-TTS\Qwen3-TTS-12Hz-1.7B-VoiceDesign",
)
DEFAULT_STRESS_LORA_PATH = os.environ.get(
    "LOCALPLAYTTS_STRESS_LORA",
    r"D:\models\lora\qwen3-tts-12hz-1.7b-ru-stress-cf\lora",
)
DEFAULT_RUACCENT_WORKDIR = os.environ.get(
    "LOCALPLAYTTS_RUACCENT_WORKDIR",
    r"D:\models\ruaccent",
)


def _default_settings() -> Dict[str, Any]:
    return {
        "host": os.environ.get("LOCALPLAYTTS_HOST", "127.0.0.1"),
        "port": int(os.environ.get("LOCALPLAYTTS_PORT", "4120")),
        # pc-run-fixes #6: env LOCALPLAYTTS_TTS_BACKEND > settings.json > "mock";
        # resolved in Settings.__init__ (see TTS_BACKEND_ENV).
        "tts_backend": "mock",
        "qwen_model_size": os.environ.get("LOCALPLAYTTS_QWEN_MODEL", "1.7B"),
        "qwen_model_id": os.environ.get("LOCALPLAYTTS_QWEN_MODEL_ID", ""),
        # auto = flash_attention_2 if flash_attn imports, else sdpa
        "qwen_attn_implementation": os.environ.get("LOCALPLAYTTS_QWEN_ATTN", "auto"),
        # pc-run-fixes #3a: CUDA-graph accelerations are OFF by default (the PC run saw the
        # same seed give clean speech and mush); env "1" or the Qwen settings tab turns them on.
        "qwen_fast_code_predictor": os.environ.get("LOCALPLAYTTS_QWEN_FAST_CP", "0") in {"1", "true", "yes"},
        "qwen_talker_graph": os.environ.get("LOCALPLAYTTS_QWEN_TALKER_GRAPH", "0") in {"1", "true", "yes"},
        "qwen_stress_lora_enabled": os.environ.get("LOCALPLAYTTS_STRESS_LORA_ENABLED", "1") not in {"0", "false", "no"},
        # torch.use_deterministic_algorithms(True, warn_only=True) + cuDNN deterministic, per
        # call. pc-run-fixes-2 #1: OFF by default — on torch 2.11 it breaks the clone
        # reference encoder, and the same seed already gives identical WAVs without it.
        "qwen_deterministic": os.environ.get("LOCALPLAYTTS_QWEN_DETERMINISTIC", "0") in {"1", "true", "yes"},
        "qwen_stress_lora_path": DEFAULT_STRESS_LORA_PATH,
        "qwen_stress_lora_id": "siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf",
        "qwen_customvoice_path": DEFAULT_QWEN_CUSTOMVOICE_PATH,
        "qwen_base_path": DEFAULT_QWEN_BASE_PATH,
        "qwen_voicedesign_path": DEFAULT_QWEN_VOICEDESIGN_PATH,
        "sample_rate": DEFAULT_SAMPLE_RATE,
        "language": DEFAULT_LANGUAGE,
        # UI locale is independent of TTS ``language``. Missing key => English.
        "ui_locale": "en",
        "ellipsis_break_ms": DEFAULT_ELLIPSIS_BREAK_MS,
        "tts_concurrency": 1,
        "xai_enabled": False,
        "xai_model": os.environ.get("LOCALPLAYTTS_XAI_MODEL", "grok-4.3-latest"),
        "xai_reasoning_effort": os.environ.get("LOCALPLAYTTS_XAI_REASONING_EFFORT", "low"),
        "xai_batch": False,
        "xai_base_url": os.environ.get("LOCALPLAYTTS_XAI_BASE_URL", "https://api.x.ai/v1"),
        "xai_confirm_threshold_usd": DEFAULT_CONFIRM_THRESHOLD_USD,
        # pc-run-fixes-9: xAI tickets (deferred completions; stream = SSE fallback)
        "xai_transport_mode": "deferred",
        "xai_chunk_max_lines": 80,
        "xai_chunk_max_est_out_tokens": 12000,
        "xai_poll_first_s": 0.0,
        "xai_poll_initial_s": 2.0,
        "xai_poll_max_s": 30.0,
        "xai_deferred_ttl_h": 24,
        "xai_auto_retry_failed_parse": True,  # one automatic resend of an unusable answer (xai-degen-fix)
        "xai_est_tokens_per_s": 60,
        "xai_inline_wait_s": 0.8,
        "xai_mock_delay_s": None,
        "xai_mock_fail_submit": False,  # e2e only, mock transport only
        "xai_confirm_threshold_tokens": 8000,
        "xai_project_limit_usd": None,
        "xai_daily_limit_usd": None,
        "xai_near_limit_ratio": DEFAULT_NEAR_LIMIT_RATIO,
        "xai_chars_per_token": DEFAULT_CHARS_PER_TOKEN,
        "xai_max_chunk_chars": 12000,
        "xai_price_table": default_price_table(),
        "xai_system_prompt_style": "balanced",
        "xai_skip_confirm_below_tokens": 0,
        # Expand-mode long-line splitting is opt-in and OFF by default.
        "xai_expand_split_long_lines": False,
        "xai_expand_split_max_chars": 400,
        # pc-run-fixes #4: tokenizer approximation for the price dialog (calibrated 27.11).
        "xai_cyr_chars_per_token": 2.4,
        "xai_other_chars_per_token": 3.2,
        # pc-run-fixes #5: “Full” coverage thresholds (share of dialogue lines) and the
        # optional automatic second “expand” pass (a second paid call; OFF by default).
        "xai_full_min_stress_pct": 0.8,
        "xai_full_min_emotion_pct": 0.5,
        # pc-run-fixes-2 #5: share of lines with a pause point that got <break>, and of
        # lines that need yo and have it.
        "xai_full_min_pause_pct": 0.6,
        "xai_full_min_yo_pct": 0.9,
        "xai_full_auto_expand": False,
        # Daily xAI limits use this timezone (not UTC). Default Europe/Moscow.
        "xai_timezone": os.environ.get("LOCALPLAYTTS_TZ", "Europe/Moscow"),
        "ruaccent_enabled": False,
        "ruaccent_model_size": "turbo3.1",
        "ruaccent_workdir": DEFAULT_RUACCENT_WORKDIR,
        "chunk_line_chars": 400,
        # pc-run-fixes #3b: result validator + retries (see tts/validate.py).
        "tts_validate_enabled": True,
        "tts_retry_attempts": 2,
        # pc7 D9: short lines (≤2 words) — empty/cut check; optional «together with the neighbouring phrase»
        "tts_short_line_check": True,
        "tts_short_line_context": False,
        "tts_min_ms_per_syllable": 90.0,
        "tts_min_duration_ms": 250,
        "tts_max_ms_per_syllable": 700.0,
        "tts_max_extra_ms": 3000,
        "tts_min_rms_dbfs": -45.0,
        "tts_voiced_threshold_dbfs": -40.0,
        "tts_min_voiced_ratio": 0.3,
        # pc-run-fixes-2 #8: optional garbled-speech detector (see tts/garble.py), OFF.
        "tts_garble_check_enabled": False,
        "tts_garble_min_periodic_ratio": 0.2,
        "tts_garble_max_pitch_jump_ratio": 0.35,
        "tts_garble_asr_model": "",
        "tts_garble_asr_device": "cpu",
        "tts_garble_asr_min_similarity": 0.45,
        # pc-run-fixes-3 #3: external python that has faster_whisper (subprocess worker).
        "tts_garble_asr_python": "",
        "tts_garble_asr_timeout_s": 300,
        "tts_garble_asr_clip_timeout_s": 30,
        "tts_garble_asr_no_speech_threshold": 0.6,
        "tts_garble_asr_max_tokens_per_s": 12,
        "tts_garble_asr_min_similarity_long": 0.55,
        # runpod-fish: Fish Audio Drama 3 on a Runpod Serverless endpoint (tts/runpod_fish.py).
        # The API key is NOT a setting: data/secrets/runpod_key (or env RUNPOD_API_KEY).
        "runpod_fish_endpoint_id": os.environ.get("LOCALPLAYTTS_RUNPOD_ENDPOINT_ID", ""),
        "runpod_fish_api_base": "https://api.runpod.ai/v2",
        # Serverless flex price, L40/L40S/6000 Ada (ADA_48_PRO) = $1.89/h = $0.000525/s (runpod.io/pricing,
        # 27.11.2026). Drama 3 FP8 was verified live on L40S; A6000/A40 = $0.00034/s (FP8 on Ampere unverified).
        "runpod_fish_gpu_price_usd_per_s": 0.000525,
        # Hard spending limit per generation job, USD. Nothing is sent once it would be crossed.
        "runpod_fish_job_limit_usd": 1.0,
        # pc-run-fixes-6: voices library / previews
        "voices_fish_dirs": os.environ.get("LOCALPLAYTTS_VOICES_FISH_DIR", ""),  # ';'-separated folders
        "preview_cache_max_mb": 200,
        "preview_cache_max_files": 400,
        # pc7 D7: opt-in. Warming Qwen at start took VRAM right away even when the scene runs on
        # Fish / Runpod; the model now loads lazily on the first Qwen line unless this is on.
        "qwen_warmup_on_start": False,
        # pc-run-fixes-7 (D3): export tempo stretcher — auto (= atempo, exact pitch) | atempo | rubberband (if ffmpeg has it)
        "tempo_engine": "auto",
        # Billed extras the response does not report: worker idle wait after the last request
        # of a job, and container boot on a cold worker.
        # pc-run-fixes-10 D1: fallback only — the real idleTimeout is read from the endpoint
        # (GraphQL, cached in data/runpod_endpoint.json); RunPod's default is 60 s.
        "runpod_fish_idle_timeout_s": 60,
        # Measured 27.11.2026 on L40S/6000 Ada with a cached model: a cold worker bills ~44-46 s
        # (container start + Drama 3 load) before the first job's executionTime (worker v0.1.1).
        "runpod_fish_boot_overhead_s": 45,
        # Pre-send estimate only, added on top of boot_overhead (slack for slower hosts).
        "runpod_fish_cold_start_s": 60,
        "runpod_fish_est_gpu_s_per_char": 0.1,
        "runpod_fish_request_timeout_s": 600,
        "runpod_fish_max_wait_s": 1500,
        "runpod_fish_poll_s": 2.0,
        # pc-run-fixes-8: how many requests of a job wait in Runpod's queue at once (0 = all lines of
        # the job; the job limit still reserves money before each one) and /status retries on a
        # network error (free: no new /run).
        "runpod_fish_window": 0,
        # How many /run jobs to keep in-flight per RunPod worker (2–8). 0-window used to mean
        # “send everything (capped at 64)”; that burst left the worker idle while ASR held the slots.
        "runpod_fish_prefetch": 4,
        "runpod_fish_poll_retries": 3,
        # pc-run-fixes-10 (SPEC_fixes10): the /run answer timeout (no answer → «may have been billed»,
        # never re-sent), extra wait past ttl+executionTimeout before a ticket expires, the
        # background poller of tickets nobody waits for (backoff 2 → 15 s), and paid auto-retries
        # of a take rejected by the check (0 = the rejected take is kept, “Retry rejected” by hand).
        "runpod_fish_run_timeout_s": 60,
        "runpod_fish_expire_extra_s": 1800,
        "runpod_fish_poll_max_s": 15.0,
        "runpod_poller_tick_s": 0.5,
        "runpod_fish_auto_retry": 0,
        "runpod_fish_break_mode": "tag",      # tag | split (see tts/fish_markup.py)
        "runpod_fish_split_ms": 700,
        "runpod_fish_stress_mode": "strip",   # strip | keep
        "runpod_fish_temperature": None,      # None -> model default 0.7
        "runpod_fish_top_p": None,
        "runpod_fish_max_new_tokens": None,
    }


TTS_BACKEND_ENV = "LOCALPLAYTTS_TTS_BACKEND"
TTS_BACKENDS = ("mock", "qwen", "runpod_fish")

# pc-run-fixes-2 #7: settings.json schema.
#   v1 (no "settings_schema_version"): save() dumped EVERY value, defaults included, so a
#       later default change never reached an existing install (qwen_deterministic=true
#       stayed on the PC after the default flipped, breaking clone).
#   v2: the file stores only keys the user set (UI / PATCH / manage) + the version; every
#       other key follows the current default.
SETTINGS_SCHEMA_VERSION = 2
SCHEMA_KEY = "settings_schema_version"
# Old defaults known to be harmful, reset when a v1 file carries exactly that value
# (it was dumped automatically, not chosen). Everything else from a v1 file that differs
# from the current default is KEPT as a deliberate choice — e.g. fcp/tg/LoRA = on, the
# best A/B combination on the PC.
V1_RESET_STALE_DEFAULTS: Dict[str, Any] = {
    "qwen_deterministic": True,   # default until pc-run-fixes-2 #1; breaks clone on torch 2.11
}
# Runtime-only keys, never written to settings.json.
_RUNTIME_KEYS = frozenset({"tts_backend_source", "tts_backend_saved", "settings_migrated_from",
                           "settings_user_keys", SCHEMA_KEY})


class Settings:
    def __init__(self, data_dir: Optional[Path] = None, initial: Optional[Dict[str, Any]] = None,
                 migrate_on_disk: bool = True):
        self._migrate_on_disk = migrate_on_disk
        self.layout = DataLayout(Path(data_dir) if data_dir else default_data_dir())
        self.layout.ensure_root()
        self._values = _default_settings()
        # The backend chosen in the UI / manage --backend; what settings.json stores.
        self._saved_backend: Optional[str] = None
        self._override_backend: Optional[str] = None
        # pc-run-fixes-2 #7: keys the user set explicitly — the only ones persisted.
        self._user_keys: set = set()
        self._migrated_from: Optional[int] = None
        if self.layout.settings_path.is_file():
            try:
                loaded = json.loads(self.layout.settings_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if loaded.get("tts_backend"):
                        self._saved_backend = str(loaded["tts_backend"]).lower()
                    self._load_file(loaded)
            except (OSError, ValueError):
                pass
        if initial:
            self._merge(initial)
            if initial.get("tts_backend"):
                self._override_backend = str(initial["tts_backend"]).lower()
        self._resolve_backend()

    def _load_file(self, loaded: Dict[str, Any]) -> None:
        """Apply settings.json, migrating a v1 dump to v2 (pc-run-fixes-2 #7)."""
        try:
            version = int(loaded.get(SCHEMA_KEY) or 1)
        except (TypeError, ValueError):
            version = 1
        body = {k: v for k, v in loaded.items() if k not in _RUNTIME_KEYS and k != "tts_backend"}
        if version >= 2:
            self._merge(body)
            self._user_keys = set(body)
            return
        defaults = _default_settings()
        kept: Dict[str, Any] = {}
        for key, value in body.items():
            if key in V1_RESET_STALE_DEFAULTS and value == V1_RESET_STALE_DEFAULTS[key] \
                    and defaults.get(key) != value:
                continue  # a dumped old default: the new default applies
            if key in defaults and value == defaults[key]:
                continue  # same as today's default: follow future defaults
            kept[key] = value
        self._merge(kept)
        self._user_keys = set(kept)
        self._migrated_from = version
        # Persist the migration once (keep a copy of the v1 file next to it).
        if not self._migrate_on_disk:
            return
        try:
            backup = self.layout.settings_path.with_name("settings.v1.json")
            if not backup.exists():
                backup.write_text(json.dumps(loaded, ensure_ascii=False, indent=2), encoding="utf-8")
            self.save()
        except OSError:
            pass

    def _resolve_backend(self) -> None:
        """pc-run-fixes #6: create_app override > env > settings.json > mock."""
        env = (os.environ.get(TTS_BACKEND_ENV) or "").strip().lower()
        if self._override_backend:
            value, source = self._override_backend, "override"
        elif env:
            value, source = env, "env"
        elif self._saved_backend:
            value, source = self._saved_backend, "settings"
        else:
            value, source = "mock", "default"
        self._values["tts_backend"] = value
        self._values["tts_backend_source"] = source
        self._values["tts_backend_saved"] = self._saved_backend or ""

    def _merge(self, incoming: Dict[str, Any]) -> None:
        for key, value in incoming.items():
            if key == "xai_price_table" and isinstance(value, dict):
                table = self._values.get("xai_price_table") or default_price_table()
                table = deepcopy(table)
                table.update(value)
                self._values[key] = table
            else:
                self._values[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def as_dict(self) -> Dict[str, Any]:
        return deepcopy(self._values)

    def public_dict(self) -> Dict[str, Any]:
        """Settings safe to return over the API (no secrets)."""
        data = self.as_dict()
        data["data_dir"] = str(self.layout.root)
        data[SCHEMA_KEY] = SETTINGS_SCHEMA_VERSION
        data["settings_user_keys"] = sorted(self._user_keys)
        if self._migrated_from is not None:
            data["settings_migrated_from"] = self._migrated_from
        saved = data.get("tts_backend_saved") or ""
        # The saved choice differs from the running backend and env does not pin it.
        data["tts_backend_restart_required"] = bool(
            saved and saved != data.get("tts_backend") and data.get("tts_backend_source") in {"settings", "default"}
        )
        return data

    def update(self, patch: Dict[str, Any], persist: bool = True) -> Dict[str, Any]:
        forbidden = {"xai_api_key", "api_key", "key", "runpod_api_key", "runpod_key",
                     "tts_backend_source", "tts_backend_saved"}
        clean = {k: v for k, v in patch.items() if k not in forbidden and k not in _RUNTIME_KEYS}
        if "ui_locale" in clean:
            loc = str(clean["ui_locale"] or "").strip().lower()
            if loc not in {"en", "ru"}:
                raise ValueError("ui_locale must be 'en' or 'ru'")
            clean["ui_locale"] = loc
        backend = clean.pop("tts_backend", None)
        if backend is not None:
            backend = str(backend).strip().lower()
            if backend not in TTS_BACKENDS:
                raise ValueError(t("error.tts_backend", backends=", ".join(TTS_BACKENDS)))
            # Saved for the next API start; the running backend is not swapped live.
            self._saved_backend = backend
            self._values["tts_backend_saved"] = backend
        self._merge(clean)
        self._user_keys.update(clean)
        if persist:
            self.save()
        return self.public_dict()

    def save(self) -> None:
        path = self.layout.settings_path
        path.parent.mkdir(parents=True, exist_ok=True)
        # pc-run-fixes-2 #7: only user-set keys + the schema version; defaults stay live.
        data: Dict[str, Any] = {SCHEMA_KEY: SETTINGS_SCHEMA_VERSION}
        for key in sorted(self._user_keys):
            if key in self._values and key not in _RUNTIME_KEYS and key != "tts_backend":
                data[key] = self._values[key]
        # Never persist an env/override value as if the user had chosen it.
        if self._saved_backend:
            data["tts_backend"] = self._saved_backend
        else:
            data.pop("tts_backend", None)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


def save_backend_choice(data_dir: Path, backend: str) -> Dict[str, Any]:
    """manage.py start api --backend qwen: persist the choice into settings.json."""
    s = Settings(data_dir)
    s.update({"tts_backend": backend}, persist=True)
    return {"saved": backend, "effective": s.get("tts_backend"), "source": s.get("tts_backend_source")}
