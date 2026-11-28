"""Lazy Qwen3-TTS adapter.

Weights are loaded with local_files_only=True — never downloaded by this process.
Three generation modes share a single in-memory slot: CustomVoice, Base clone,
and VoiceDesign. Switching mode (or size) unloads the previous model first.

The community Russian stress LoRA (siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf)
is applied only to 1.7B-Base (clone mode) and only from a local path.

CUDA OOM is never allowed to crash the process: it is raised as CUDAOOMError
with a hint to press “Free GPU memory”.
"""
from __future__ import annotations

import gc
import inspect
import os
import random
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from localplaytts.tts.base import TTSBackend, TTSRequest, TTSResult
from localplaytts.tts.mock import MockTTS
from localplaytts.tts.vram import MODEL_INFO

# Official Qwen3-TTS 12 Hz checkpoints. 0.6B stays selectable in config.
# VoiceDesign is published for 1.7B only.
SIZE_TO_ID = {
    "0.6B": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "1.7B": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "0.6B-Base": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
    "1.7B-Base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "0.6B-VoiceDesign": "Qwen/Qwen3-TTS-12Hz-0.6B-VoiceDesign",
    "1.7B-VoiceDesign": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
}

# Voice modes stored in character.voice_profile.mode
MODE_CUSTOM = "custom_voice"
MODE_CLONE = "clone"
MODE_DESIGN = "voice_design"
VOICE_MODES = (MODE_CUSTOM, MODE_CLONE, MODE_DESIGN)

OOM_HINT = (
    "GPU out of memory (CUDA OOM). Click “Free GPU memory” and try again, "
    "or stop other processes on the GPU."
)

DEFAULT_STRESS_LORA_ID = "siriusfreak/qwen3-tts-12hz-1.7b-ru-stress-cf"


class QwenNotAvailable(RuntimeError):
    """qwen-tts / weights missing, or CUDA ran out of memory."""


class CUDAOOMError(QwenNotAvailable):
    """CUDA out-of-memory during load or generate. Never fatal for the server."""


def is_cuda_oom(exc: BaseException) -> bool:
    name = type(exc).__name__
    if name in {"CUDAOutOfMemoryError", "OutOfMemoryError"}:
        return True
    msg = str(exc).lower()
    needles = (
        "out of memory",
        "cuda oom",
        "cuda error: out of memory",
        "cublas",
        "cudnn_status_alloc_failed",
    )
    if "cuda" in msg and "out of memory" in msg:
        return True
    return any(n in msg for n in ("out of memory", "cuda oom"))


def normalize_voice_mode(raw: Optional[str]) -> str:
    if not raw:
        return MODE_CUSTOM
    key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "custom": MODE_CUSTOM,
        "customvoice": MODE_CUSTOM,
        "custom_voice": MODE_CUSTOM,
        "base": MODE_CLONE,
        "base_clone": MODE_CLONE,
        "clone": MODE_CLONE,
        "voice_clone": MODE_CLONE,
        "voiceclone": MODE_CLONE,
        "design": MODE_DESIGN,
        "voicedesign": MODE_DESIGN,
        "voice_design": MODE_DESIGN,
        "voice_description": MODE_DESIGN,
    }
    return aliases.get(key, MODE_CUSTOM)


class QwenTTS(TTSBackend):
    name = "qwen"

    def __init__(
        self,
        model_size: str = "1.7B",
        model_id: Optional[str] = None,
        device: str = "auto",
        language: str = "Russian",
        stress_lora_path: Optional[str] = None,
        fallback: Optional[TTSBackend] = None,
        model_paths: Optional[Dict[str, str]] = None,
        attn_implementation: str = "auto",
        fast_code_predictor: bool = False,
        talker_graph: bool = False,
        deterministic: bool = False,
    ) -> None:
        self.deterministic = bool(deterministic)
        self.last_determinism_fallback = ""
        self.attn_implementation = attn_implementation or "auto"
        self.fast_code_predictor = bool(fast_code_predictor)
        self.talker_graph = bool(talker_graph)
        self.active_attn = ""
        self.model_size = model_size or "1.7B"
        self.model_id = model_id or ""
        self.device = device
        self.language = language
        self.stress_lora_path = stress_lora_path or ""
        self.model_paths = dict(model_paths or {})
        self.fallback = fallback or MockTTS()
        self._model: Any = None
        self._loaded_key: Optional[tuple] = None  # (mode, size, repo)
        self._staged_lora: Optional[Path] = None
        self.lora_applied = 0  # merged LoRA layers in the loaded model (-1: via load_lora)
        # §13.6 #3: a cold first preview took 63–87 s behind “Preparing a sample…”. Loading is
        # serialized (warm-up thread, preview, queue) and visible as load_state.
        self._load_lock = threading.RLock()
        self.load_state: Dict[str, Any] = {"state": "idle", "mode": None, "since": None, "error": None}

    # ------------------------------------------------------------------ load

    def apply_settings(self, settings: Dict[str, Any]) -> None:
        """Update local paths from saved settings without restarting the server."""
        self.model_size = settings.get("qwen_model_size") or self.model_size
        self.model_id = settings.get("qwen_model_id") or ""
        self.stress_lora_path = settings.get("qwen_stress_lora_path") or ""
        self.attn_implementation = settings.get("qwen_attn_implementation") or self.attn_implementation
        before = (self.fast_code_predictor, self.talker_graph, self.stress_lora_path)
        if settings.get("qwen_stress_lora_enabled", True) in (False, 0, "0", "false", "no"):
            self.stress_lora_path = ""
        if "qwen_fast_code_predictor" in settings:
            self.fast_code_predictor = bool(settings.get("qwen_fast_code_predictor"))
        if "qwen_talker_graph" in settings:
            self.talker_graph = bool(settings.get("qwen_talker_graph"))
        if "qwen_deterministic" in settings:
            self.deterministic = bool(settings.get("qwen_deterministic"))
        if self._model is not None and before != (self.fast_code_predictor, self.talker_graph, self.stress_lora_path):
            # Accelerations and the LoRA are applied at load time: reload on next generate.
            self.unload()
        self.model_paths = {
            "custom_voice": settings.get("qwen_customvoice_path") or "",
            "base": settings.get("qwen_base_path") or "",
            "voice_design": settings.get("qwen_voicedesign_path") or "",
        }

    def _path_for_mode(self, mode: str) -> str:
        if mode == MODE_CLONE:
            return (self.model_paths.get("base") or "").strip()
        if mode == MODE_DESIGN:
            return (self.model_paths.get("voice_design") or "").strip()
        return (self.model_paths.get("custom_voice") or "").strip()

    def _size_key(self, mode: str, size: Optional[str] = None) -> str:
        raw = (size or self.model_size or "1.7B").strip()
        if raw in {"auto", ""}:
            raw = "1.7B"
        # Honour an already-qualified size ("1.7B-Base"), but a plain
        # "1.7B" / "0.6B" still has to be mapped onto the voice mode.
        if raw in SIZE_TO_ID and ("Base" in raw or "VoiceDesign" in raw):
            return raw
        base = "1.7B" if "1.7" in raw else ("0.6B" if "0.6" in raw else "1.7B")
        if mode == MODE_CLONE:
            return f"{base}-Base"
        if mode == MODE_DESIGN:
            # VoiceDesign is published for 1.7B; keep 0.6B selectable if a
            # matching id is ever provided via qwen_model_id.
            return f"{base}-VoiceDesign"
        return base

    def _resolve_id(self, mode: str, size_key: str) -> str:
        if self.model_id:
            return self.model_id
        local = self._path_for_mode(mode)
        if local:
            return local
        return SIZE_TO_ID.get(size_key, SIZE_TO_ID["1.7B"])

    def resolved_model_id(self, mode: Optional[str] = None) -> str:
        """Model identity for the TTS cache key (generation_queue.py). Includes the LoRA for clone."""
        m = normalize_voice_mode(mode) if mode else MODE_CUSTOM
        size_key = self._size_key(m)
        ident = self._resolve_id(m, size_key)
        if m == MODE_CLONE and self.stress_lora_path and self._is_17b(size_key):
            ident += "+lora:" + str(self.stress_lora_path)
        return ident

    def _is_17b(self, size_key: str) -> bool:
        return "1.7" in str(size_key) or "1.7" in str(self.model_id)

    def unload(self) -> None:
        if self._model is not None:
            # Drop CUDA graphs / static caches first so their memory pools go too.
            try:
                from localplaytts.tts import qwen_fast

                qwen_fast.disable_talker_graph(self._model)
                qwen_fast.disable_fast_code_predictor(self._model)
            except Exception:
                pass
        self._model = None
        self._loaded_key = None
        self.lora_applied = 0
        if getattr(self, "load_state", {}).get("state") == "ready":
            self.load_state = {"state": "idle", "mode": None, "since": None, "error": None}
        gc.collect()
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _ensure_loaded(self, mode: str) -> Any:
        with self._load_lock:
            return self._ensure_loaded_locked(mode)

    def warmup(self, mode: str = "custom_voice") -> Dict[str, Any]:
        """Load the model for ``mode`` ahead of the first preview (background thread)."""
        try:
            self._ensure_loaded(normalize_voice_mode(mode))
        except Exception:  # noqa: BLE001 - reported through load_state
            pass
        return dict(self.load_state)

    def _ensure_loaded_locked(self, mode: str) -> Any:
        size_key = self._size_key(mode)
        repo = self._resolve_id(mode, size_key)
        key = (mode, size_key, repo)
        if self._model is not None and self._loaded_key == key:
            return self._model
        # Exclusive slot: drop the previous mode/size before loading the next.
        if self._model is not None or self._loaded_key is not None:
            self.unload()
        self.load_state = {"state": "loading", "mode": mode, "since": time.time(), "error": None}
        try:
            self._load(mode, size_key, repo)
        except Exception as exc:
            self.unload()
            self.load_state = {"state": "error", "mode": mode, "since": None, "error": type(exc).__name__}
            if is_cuda_oom(exc):
                raise CUDAOOMError(OOM_HINT) from exc
            raise
        self._loaded_key = key
        self.load_state = {"state": "ready", "mode": mode, "since": None, "error": None}
        return self._model

    def _load(self, mode: str, size_key: str, repo: str) -> None:
        repo = _ensure_local_model_dir(repo)
        try:
            from qwen_tts import Qwen3TTSModel  # type: ignore
        except ImportError as exc:
            raise QwenNotAvailable(
                "The qwen-tts package is not installed. Install it in the project .venv "
                "(pip install qwen-tts) or switch to MockTTS "
                "(LOCALPLAYTTS_TTS_BACKEND=mock)."
            ) from exc

        # qwen-tts: Qwen3TTSModel.from_pretrained(path, **hf_kwargs); the path is
        # positional and everything else goes to AutoModel.from_pretrained.
        from localplaytts.tts import qwen_fast

        kwargs: Dict[str, Any] = {"local_files_only": True}
        # pc-run-fixes-2 #1: no process-global deterministic mode at load time any more;
        # it is applied per call in _dispatch (see _determinism) and only when enabled.
        device_kw = _device_kwargs(self.device)
        kwargs.update(device_kw)
        if device_kw.get("device_map", "").startswith("cuda"):
            kwargs.update(qwen_fast.attention_kwargs(self.attn_implementation))
        loader = getattr(Qwen3TTSModel, "from_pretrained", None)
        try:
            if callable(loader):
                try:
                    self._model = loader(repo, **kwargs)
                except Exception as exc:
                    # flash_attention_2 requested but unusable -> retry with sdpa.
                    if kwargs.get("attn_implementation") != "flash_attention_2" or is_cuda_oom(exc):
                        raise
                    kwargs["attn_implementation"] = "sdpa"
                    self._model = loader(repo, **kwargs)
                self.active_attn = kwargs.get("attn_implementation", "")
                if self.fast_code_predictor and device_kw.get("device_map", "").startswith("cuda"):
                    # code predictor: plain loop + CUDA graphs; talker: StaticCache + CUDA graph
                    qwen_fast.enable_fast_code_predictor(self._model, cuda_graphs=True)
                    if self.talker_graph:
                        qwen_fast.enable_talker_graph(self._model)
            else:
                self._model = Qwen3TTSModel(model=repo, device=self.device, local_files_only=True)
        except Exception as exc:
            if is_cuda_oom(exc):
                raise
            raise QwenNotAvailable(
                f"Failed to load {repo} from the local cache (local_files_only=True). "
                "Download the weights ahead of time (CustomVoice ~4.62 GB, Base ~4.54 GB, "
                "VoiceDesign ~4.52 GB; LoRA ~35 MB). Original error: "
                f"{exc}"
            ) from exc

        self._maybe_apply_lora(mode, size_key)

    def _maybe_apply_lora(self, mode: str, size_key: str) -> None:
        path = (self.stress_lora_path or "").strip()
        if not path:
            return
        # siriusfreak adapter is trained on 1.7B-Base only.
        if not self._is_17b(size_key):
            return
        if mode != MODE_CLONE and "-Base" not in size_key:
            return
        try:
            lora = resolve_lora_dir(Path(path))
        except QwenNotAvailable:
            raise
        try:
            if hasattr(self._model, "load_lora"):
                self._model.load_lora(str(lora))
                self.lora_applied = -1
            else:
                # qwen-tts has no adapter API and the siriusfreak adapter is not in
                # PEFT format (adapter.json with a regex over talker.model), so the
                # deltas are merged into the freshly loaded Base weights. The model
                # is dropped on mode switch, so there is nothing to un-merge.
                self.lora_applied = merge_stress_lora(self._model, lora)
        except Exception as exc:
            if is_cuda_oom(exc):
                raise
            raise QwenNotAvailable(f"Failed to apply the local LoRA {path}: {exc}") from exc

    # ------------------------------------------------------------------ generate
    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        profile = request.voice_profile or {}
        mode = normalize_voice_mode(profile.get("mode") or profile.get("voice_mode"))
        try:
            model = self._ensure_loaded(mode)
            meta = self._dispatch(model, request, dest, mode)
        except CUDAOOMError:
            raise
        except QwenNotAvailable:
            raise
        except Exception as exc:
            if is_cuda_oom(exc):
                self.unload()
                raise CUDAOOMError(OOM_HINT) from exc
            raise
        duration_ms = int(meta.get("duration_ms") or 0)
        if dest.exists() and duration_ms <= 0:
            duration_ms = _wav_duration_ms(dest, request.sample_rate)
        return TTSResult(
            path=dest,
            duration_ms=duration_ms,
            sample_rate=int(meta.get("sample_rate") or request.sample_rate),
            backend=self.name,
            meta={"model_id": self._resolve_id(mode, self._size_key(mode)), "mode": mode, **meta},
        )

    def _dispatch(self, model: Any, request: TTSRequest, dest: Path, mode: str) -> Dict[str, Any]:
        text = request.text
        language = request.language or self.language
        speaker = request.speaker or (request.voice_profile or {}).get("qwen_speaker")
        instruct = request.instruct
        description = (
            request.voice_description
            or (request.voice_profile or {}).get("voice_description")
            or (request.voice_profile or {}).get("description")
        )
        ref_audio = request.reference_audio
        if ref_audio is None:
            raw = (request.voice_profile or {}).get("reference_audio_path") or (
                request.voice_profile or {}
            ).get("reference_audio")
            if raw:
                ref_audio = Path(str(raw))
        ref_text = request.reference_transcript or (request.voice_profile or {}).get(
            "reference_transcript"
        )

        kwargs: Dict[str, Any] = {"text": text, "language": language}
        if request.seed is not None:
            # qwen-tts forwards unknown kwargs into model.generate() and has no
            # ``generator=`` argument: sampling (torch.multinomial in the talker and the
            # code predictor) draws from the GLOBAL torch/CUDA RNG.  So we reseed every
            # global RNG right before each call; the queue runs one generation at a time
            # (tts_concurrency=1), so nothing else consumes the RNG in between.
            _seed_everything(int(request.seed), deterministic=self.deterministic)
        if request.temperature is not None:
            kwargs["temperature"] = float(request.temperature)
        if request.top_p is not None:
            kwargs["top_p"] = float(request.top_p)
        method_name = "generate_custom_voice"
        if mode == MODE_CLONE:
            method_name = "generate_voice_clone"
            if ref_audio is None:
                raise QwenNotAvailable(
                    "Base-clone mode needs a reference: upload a voice audio "
                    "into the character profile (and, better, its transcript)."
                )
            ref_path = Path(str(ref_audio))
            if not ref_path.is_file():
                raise QwenNotAvailable(
                    "Reference file not found: %s. Upload the reference again in the profile "
                    "the character (Clone mode)." % ref_path
                )
            kwargs["ref_audio"] = str(ref_path)
            if ref_text:
                kwargs["ref_text"] = ref_text
            else:
                # Without a transcript only the speaker embedding can be used.
                kwargs["x_vector_only_mode"] = True
        elif mode == MODE_DESIGN:
            method_name = "generate_voice_design"
            kwargs["instruct"] = description or instruct or ""
        else:
            if not speaker:
                speaker = _first_speaker(model)
            if speaker:
                kwargs["speaker"] = speaker
            if instruct:
                kwargs["instruct"] = instruct

        fn = getattr(model, method_name, None)
        if not callable(fn):
            # Fall back to a generic .generate if the mode-specific API is absent.
            fn = getattr(model, "generate", None)
        if not callable(fn):
            raise QwenNotAvailable(
                f"The model does not provide {method_name} (and has no .generate). "
                "Update the qwen-tts package."
            )
        call_kwargs = dict(kwargs)

        if self.deterministic:
            try:
                with _determinism(True):
                    wavs, sr = fn(**call_kwargs)
            except RuntimeError as exc:
                if is_cuda_oom(exc):
                    raise
                # torch 2.11: F.pad(mode="replicate") in the Mimi reference encoder has no
                # deterministic kernel -> "_unsafe_index found unexpected index type Float".
                # Retry this call without the deterministic mode (same seed).
                self.last_determinism_fallback = "%s: %s" % (type(exc).__name__, str(exc).splitlines()[0][:200])
                if request.seed is not None:
                    _seed_everything(int(request.seed), deterministic=False)
                with _determinism(False):
                    wavs, sr = fn(**call_kwargs)
        else:
            with _determinism(False):
                wavs, sr = fn(**call_kwargs)
        return self._save_wavs(wavs, sr, dest)

    def _save_wavs(self, wavs: Any, sr: Any, dest: Path) -> Dict[str, Any]:
        sample_rate = int(sr) if sr else 24000
        first = wavs[0] if isinstance(wavs, (list, tuple)) else wavs
        try:
            import soundfile as sf  # type: ignore

            sf.write(str(dest), first, sample_rate)
        except Exception:
            _write_pcm_wav(dest, first, sample_rate)
        duration_ms = _wav_duration_ms(dest, sample_rate)
        return {"sample_rate": sample_rate, "duration_ms": duration_ms}




def _device_kwargs(device: str) -> Dict[str, Any]:
    """HF loading kwargs: bf16 on CUDA, plain CPU otherwise. No torch -> {}."""
    try:
        import torch  # type: ignore
    except Exception:
        return {}
    dev = (device or "auto").strip().lower()
    if dev in {"auto", "cuda", "gpu"}:
        dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    if dev.startswith("cuda"):
        return {"device_map": dev, "dtype": torch.bfloat16}
    return {"device_map": "cpu", "dtype": torch.float32}


class _determinism:
    """Set torch's deterministic mode for one model call and restore it afterwards.

    pc-run-fixes-2 #1: ``use_deterministic_algorithms`` is process-global; setting it
    once at load time made the Settings switch useless without an API restart and broke
    the clone reference encoder on torch 2.11.  Now the state is applied around each
    call from the CURRENT setting, so toggling it in Settings takes effect immediately.
    """

    def __init__(self, enabled: bool):
        self.enabled = bool(enabled)
        self._prev: Optional[tuple] = None

    def __enter__(self):
        try:
            import torch  # type: ignore
        except Exception:
            return self
        try:
            prev_alg = bool(torch.are_deterministic_algorithms_enabled())
            prev_warn = bool(getattr(torch, "is_deterministic_algorithms_warn_only_enabled", lambda: False)())
            cudnn = torch.backends.cudnn
            self._prev = (prev_alg, prev_warn, cudnn.deterministic, cudnn.benchmark)
            if self.enabled:
                os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
                torch.use_deterministic_algorithms(True, warn_only=True)
                cudnn.deterministic, cudnn.benchmark = True, False
            else:
                torch.use_deterministic_algorithms(False)
        except Exception:
            self._prev = None
        return self

    def __exit__(self, *exc):
        if self._prev is None:
            return False
        try:
            import torch  # type: ignore

            prev_alg, prev_warn, det, bench = self._prev
            if prev_alg:
                torch.use_deterministic_algorithms(True, warn_only=prev_warn)
            else:
                torch.use_deterministic_algorithms(False)
            torch.backends.cudnn.deterministic, torch.backends.cudnn.benchmark = det, bench
        except Exception:
            pass
        return False


def _deterministic_backend() -> None:
    """Deterministic cuBLAS/cuDNN (pc-run-fixes #3a). Must run before CUDA init for cuBLAS."""
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    try:
        import torch  # type: ignore

        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False
        # warn_only: ops without a deterministic kernel warn instead of failing the line.
        torch.use_deterministic_algorithms(True, warn_only=True)
    except Exception:
        pass


def _seed_everything(seed: int, deterministic: bool = True) -> Dict[str, bool]:
    """Seed python ``random``, numpy, torch CPU and every CUDA device with one value.

    Returns which RNGs were seeded (for tests / the A/B harness log).
    """
    seed = int(seed) & 0xFFFFFFFF
    done = {"random": False, "numpy": False, "torch": False, "cuda": False}
    random.seed(seed)
    done["random"] = True
    try:
        import numpy as np  # type: ignore

        np.random.seed(seed)
        done["numpy"] = True
    except Exception:
        pass
    try:
        import torch  # type: ignore

        torch.manual_seed(seed)  # also seeds CUDA devices lazily
        done["torch"] = True
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
            done["cuda"] = True
        if deterministic:
            torch.backends.cudnn.deterministic = True
            torch.backends.cudnn.benchmark = False
    except Exception:
        pass
    return done


def _first_speaker(model: Any) -> Optional[str]:
    """CustomVoice requires a speaker id; default to Ryan, else the first listed."""
    getter = getattr(model, "get_supported_speakers", None)
    if not callable(getter):
        return None
    try:
        speakers = [str(x) for x in (getter() or [])]
    except Exception:
        return None
    for name in speakers:
        if name.lower() == "ryan":
            return name
    return speakers[0] if speakers else None


def merge_stress_lora(wrapper: Any, lora_dir: Path) -> int:
    """Merge a siriusfreak-style LoRA (adapter.json + adapter.safetensors) in place.

    Keys look like ``layers.0.mlp.down_proj.lora_A.weight`` relative to
    ``applied_to`` (``talker.model``); delta = (alpha / r) * B @ A.
    Returns the number of merged linear layers.
    """
    import json
    import re

    import torch  # type: ignore
    from safetensors.torch import load_file  # type: ignore

    lora_dir = Path(lora_dir)
    cfg_path = lora_dir / "adapter.json"
    if not cfg_path.exists():
        cfg_path = lora_dir / "adapter_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    r = float(cfg.get("r") or 16)
    alpha = float(cfg.get("alpha") or cfg.get("lora_alpha") or r)
    scale = alpha / r
    applied_to = str(cfg.get("applied_to") or "talker.model")

    weights_path = lora_dir / "adapter.safetensors"
    if not weights_path.exists():
        weights_path = next(iter(sorted(lora_dir.glob("*.safetensors"))))
    tensors = load_file(str(weights_path))

    root = getattr(wrapper, "model", wrapper)
    for part in applied_to.split("."):
        if part:
            root = getattr(root, part)

    pattern = cfg.get("target_modules")
    rx = re.compile(pattern) if isinstance(pattern, str) else None
    merged = 0
    with torch.no_grad():
        for key in sorted(tensors):
            if not key.endswith(".lora_A.weight"):
                continue
            prefix = key[: -len(".lora_A.weight")]
            b_key = prefix + ".lora_B.weight"
            if b_key not in tensors:
                continue
            if rx is not None and not rx.search(prefix):
                continue
            module = root.get_submodule(prefix)
            weight = module.weight
            a = tensors[key].to(device=weight.device, dtype=torch.float32)
            b = tensors[b_key].to(device=weight.device, dtype=torch.float32)
            delta = (b @ a) * scale
            if tuple(delta.shape) != tuple(weight.shape):
                raise ValueError("LoRA shape mismatch for %s: %s vs %s" % (prefix, tuple(delta.shape), tuple(weight.shape)))
            weight.add_(delta.to(weight.dtype))
            merged += 1
    if merged == 0:
        raise ValueError("no lora_A/lora_B pair was found in the adapter")
    return merged


def _looks_like_path(value: str) -> bool:
    if not value:
        return False
    p = Path(value)
    if p.drive or value.startswith("\\") or value.startswith("/") or value.startswith("."):
        return True
    return p.exists() or ("\\" in value or "/" in value and not value.startswith("Qwen/"))


def _ensure_local_model_dir(repo: str) -> str:
    """Use a local directory when configured. Missing path → clear error, no download."""
    if not _looks_like_path(repo) and not Path(repo).exists():
        return repo
    path = Path(repo)
    if not path.exists():
        raise QwenNotAvailable(
            "Local model directory not found: %s. "
            "Check the path in settings (or the environment variable). "
            "Downloading weights from the network is disabled."
            % repo
        )
    if not path.is_dir():
        raise QwenNotAvailable("Expected a model directory, not a file: %s" % repo)
    has_cfg = (path / "config.json").exists()
    has_weights = (path / "model.safetensors").exists() or any(path.glob("*.safetensors"))
    if not (has_cfg or has_weights):
        raise QwenNotAvailable(
            "Directory %s has no model files (expected config.json and model.safetensors, "
            "the tokenizer is in speech_tokenizer/)."
            % repo
        )
    return str(path)


def resolve_lora_dir(path: Path) -> Path:
    """Return a directory PEFT/qwen-tts can load.

    The siriusfreak package ships ``adapter.json`` (not ``adapter_config.json``).
    Both names are accepted; if only adapter.json is present we stage a temporary
    directory with a copy named adapter_config.json.
    """
    path = Path(path)
    if path.is_file():
        path = path.parent
    if not path.exists():
        raise QwenNotAvailable(
            "Local LoRA path not found: %s. "
            "Point to a directory with adapter.json (or adapter_config.json) and "
            "adapter.safetensors. Downloading from the network is disabled."
            % path
        )
    weights = path / "adapter.safetensors"
    if not weights.exists():
        safes = list(path.glob("*.safetensors"))
        if not safes:
            raise QwenNotAvailable(
                "The LoRA directory has no adapter.safetensors: %s" % path
            )
    if (path / "adapter_config.json").exists():
        return path
    adapter_json = path / "adapter.json"
    if not adapter_json.exists():
        raise QwenNotAvailable(
            "The LoRA directory has neither adapter_config.json nor adapter.json: %s" % path
        )
    dest = Path(tempfile.mkdtemp(prefix="localplaytts-lora-"))
    shutil.copy2(adapter_json, dest / "adapter_config.json")
    shutil.copy2(adapter_json, dest / "adapter.json")
    for item in path.iterdir():
        if item.name in {"adapter.json", "adapter_config.json"}:
            continue
        target = dest / item.name
        if item.is_file():
            shutil.copy2(item, target)
    return dest


def _write_pcm_wav(dest: Path, data: Any, sample_rate: int) -> None:
    """Stdlib fallback so soundfile is not a hard dependency."""
    import array
    import wave

    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 44 and data is None:
        return
    if hasattr(data, "tolist"):
        try:
            data = data.tolist()
        except Exception:
            data = list(data)
    if isinstance(data, (bytes, bytearray)):
        payload = bytes(data)
    else:
        ints = []
        for x in data or [0]:
            if isinstance(x, float):
                ints.append(max(-32767, min(32767, int(x * 32767))))
            else:
                ints.append(int(x))
        payload = array.array("h", ints).tobytes()
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate) or 24000)
        wf.writeframes(payload)


def _wav_duration_ms(path: Path, fallback_sr: int) -> int:
    import wave

    try:
        with wave.open(str(path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate() or fallback_sr
            return int(round(frames / float(rate) * 1000))
    except Exception:
        try:
            size = path.stat().st_size
            return int(max(0, (size - 44) / max(1, fallback_sr * 2) * 1000))
        except OSError:
            return 0
