"""Square avatars for voices and roles (upload only, no generation).

Accepted formats: PNG, JPEG, WebP. The server center-crops to a square and
resizes to at most MAX_EDGE, then stores WebP next to the voice (or in the
project for a role override).
"""
from __future__ import annotations

from io import BytesIO
from typing import Any, Dict, Optional

from localplaytts.i18n import t

MAX_BYTES = 5 * 1024 * 1024
MAX_EDGE = 512
AVATAR_FILENAME = "avatar.webp"
ALLOWED = ("png", "jpeg", "webp")


class AvatarError(ValueError):
    """User-facing validation error (HTTP 422)."""


def sniff_image(data: bytes) -> Optional[str]:
    if not data:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def prepare_avatar(data: bytes) -> bytes:
    """Validate, center-crop to a square, resize, return WebP bytes."""
    if not data:
        raise AvatarError(t("error.empty_file"))
    if len(data) > MAX_BYTES:
        raise AvatarError(t("error.avatar_over_5mb"))
    kind = sniff_image(data)
    if kind not in ALLOWED:
        raise AvatarError(t("error.avatar_types"))
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:  # pragma: no cover
        raise AvatarError(t("error.avatar_pillow")) from exc
    try:
        im = Image.open(BytesIO(data))
        im.load()
    except Exception as exc:
        raise AvatarError(t("error.avatar_corrupt")) from exc
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA") if "A" in im.getbands() else im.convert("RGB")
    w, h = im.size
    if w < 1 or h < 1:
        raise AvatarError(t("error.avatar_corrupt"))
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    im = im.crop((left, top, left + side, top + side))
    if side > MAX_EDGE:
        im = im.resize((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    out = BytesIO()
    im.save(out, format="WEBP", quality=85, method=4)
    return out.getvalue()


def assigned_voice_id(voice_profile: Optional[Dict[str, Any]]) -> Optional[str]:
    vp = voice_profile or {}
    for key in ("editor_voice_id", "fish_voice_id"):
        vid = str(vp.get(key) or "").strip()
        if vid:
            return vid
    speaker = str(vp.get("qwen_speaker") or "").strip()
    if speaker:
        return "qwen-" + speaker
    return None


def character_avatar_rel(character_id: str) -> str:
    return "audio/avatars/%s.webp" % character_id
