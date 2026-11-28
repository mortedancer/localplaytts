from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class TTSRequest:
    text: str
    instruct: Optional[str] = None
    rate: Optional[float] = None
    seed: Optional[int] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    language: str = "Russian"
    speaker: Optional[str] = None
    voice_profile: Dict[str, Any] = field(default_factory=dict)
    sample_rate: int = 24000
    reference_audio: Optional[Path] = None
    reference_transcript: Optional[str] = None
    voice_description: Optional[str] = None
    #: Fish library voice: the seed defines the timbre, retries must not change it
    seed_locked: bool = False


@dataclass
class TTSResult:
    path: Path
    duration_ms: int
    sample_rate: int
    backend: str
    cache_hit: bool = False
    meta: Dict[str, Any] = field(default_factory=dict)


class TTSBackend(ABC):
    name = "base"

    @abstractmethod
    def generate(self, request: TTSRequest, dest: Path) -> TTSResult:
        raise NotImplementedError

    def close(self) -> None:
        return None

    def unload(self) -> None:
        return None

    def free_vram(self) -> Dict[str, Any]:
        """Unload weights, gc, empty CUDA cache. Never raises."""
        from localplaytts.gpu import NO_DATA, vram_snapshot, clear_cuda_cache
        before = vram_snapshot()
        try:
            self.unload()
        except Exception:
            pass
        try:
            clear_cuda_cache()
        except Exception:
            pass
        after = vram_snapshot()
        available = bool(before.get("available") or after.get("available"))
        return {
            "available": available,
            "label": (after.get("label") or before.get("label") or NO_DATA()) if available else NO_DATA(),
            "before": before,
            "after": after,
            "unloaded": True,
        }
