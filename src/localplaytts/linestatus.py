"""Line.status enum and transitions (spec stage 2)."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

STATUSES = ("draft", "marked", "queued", "generating", "ready", "error", "stale", "skipped")

# Fields whose change after generation makes a ready (or in-flight) line stale.
CONTENT_FIELDS = ("original_text", "marked_text", "params", "seed")


def normalize(status: Optional[str], default: str = "draft") -> str:
    value = (status or default).strip().lower()
    if value not in STATUSES:
        raise ValueError("unknown line status %r (expected %s)" % (status, ", ".join(STATUSES)))
    return value


def next_status(
    current: Optional[str],
    patch: Dict[str, Any],
    audio_path: Optional[str] = None,
) -> str:
    """Compute the status after an update.

    Explicit ``status`` in the patch always wins (used by the queue).
    Otherwise a change to text/params/seed after the line has audio, or while
    it is ready/queued/generating/stale, moves it to ``stale``.
    Applying markup to a draft/error line (no audio) moves it to ``marked``.
    """
    if "status" in patch and patch["status"] is not None:
        return normalize(patch["status"])
    cur = (current or "draft").strip().lower()
    if cur not in STATUSES:
        cur = "draft"
    content_changed = any(key in patch for key in CONTENT_FIELDS)
    has_audio = bool(audio_path or patch.get("audio_path"))
    if content_changed and cur == "skipped":
        if "marked_text" in patch or "markup_source" in patch:
            return "marked"
        return "draft"
    if content_changed and (has_audio or cur in ("ready", "queued", "generating", "stale")):
        return "stale"
    if content_changed and ("marked_text" in patch or "markup_source" in patch) and cur in ("draft", "error", "marked"):
        return "marked"
    return cur
