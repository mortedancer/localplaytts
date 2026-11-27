from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional


def cache_key(payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def key_for_line(
    text: str,
    instruct: Optional[str],
    rate: Optional[float],
    seed: Optional[int],
    voice: Optional[Dict[str, Any]],
    backend: str,
    model_id: str,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    sample_rate: int = 24000,
    language: str = "Russian",
) -> str:
    return cache_key({
        "text": text,
        "instruct": instruct or "",
        "rate": rate,
        "seed": seed,
        "voice": voice or {},
        "backend": backend,
        "model_id": model_id,
        "temperature": temperature,
        "top_p": top_p,
        "sample_rate": sample_rate,
        "language": language,
    })
