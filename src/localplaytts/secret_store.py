"""Local secret storage. The xAI key never enters the git repo or API responses.

Precedence for the xAI key:
1. ``data/secrets/xai_key`` (the file written by PUT /settings/xai-key) wins
   when it exists and is non-empty.
2. Otherwise the ``XAI_API_KEY`` environment variable is used, if non-empty.

``has_key`` is true when either source has a value. The raw key is never
returned by status payloads, logs, or API responses. The status field
``source`` is ``"file"``, ``"env"``, or omitted/None.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Optional

from localplaytts.paths import DataLayout


class SecretStore:
    def __init__(self, layout: DataLayout):
        self.layout = layout
        self.layout.secrets_dir.mkdir(parents=True, exist_ok=True)

    def xai_key_configured(self) -> bool:
        return bool(self.get_xai_key())

    def file_xai_key(self) -> Optional[str]:
        return self._read(self.layout.xai_key_path)

    def env_xai_key(self) -> Optional[str]:
        return (os.environ.get("XAI_API_KEY") or "").strip() or None

    def get_xai_key_source(self) -> Optional[str]:
        """Return ``file``, ``env``, or None. Never returns the key itself."""
        if self.file_xai_key():
            return "file"
        if self.env_xai_key():
            return "env"
        return None

    def get_xai_key(self) -> Optional[str]:
        return self.file_xai_key() or self.env_xai_key()

    def set_xai_key(self, key: str) -> None:
        text = (key or "").strip()
        if not text:
            raise ValueError("empty key")
        path = self.layout.xai_key_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            # Windows may not honour POSIX modes; the file still lives only in data/.
            pass

    def delete_xai_key(self) -> None:
        path = self.layout.xai_key_path
        if path.is_file():
            path.unlink()

    # ----- Runpod (runpod-fish backend): same rules as the xAI key -----
    def file_runpod_key(self) -> Optional[str]:
        return self._read(self.layout.runpod_key_path)

    def env_runpod_key(self) -> Optional[str]:
        from localplaytts.tts.runpod_guard import offline

        if offline():  # tests/e2e: an env key is never used
            return None
        return (os.environ.get("RUNPOD_API_KEY") or "").strip() or None

    def get_runpod_key_source(self) -> Optional[str]:
        if self.file_runpod_key():
            return "file"
        if self.env_runpod_key():
            return "env"
        return None

    def get_runpod_key(self) -> Optional[str]:
        return self.file_runpod_key() or self.env_runpod_key()

    def set_runpod_key(self, key: str) -> None:
        text = (key or "").strip()
        if not text:
            raise ValueError("empty key")
        path = self.layout.runpod_key_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def delete_runpod_key(self) -> None:
        path = self.layout.runpod_key_path
        if path.is_file():
            path.unlink()

    @staticmethod
    def _read(path: Path) -> Optional[str]:
        if not path.is_file():
            return None
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return text or None


def key_format_ok(key: str) -> bool:
    """Local format sanity check only. Never contacts xAI."""
    text = (key or "").strip()
    if len(text) < 8:
        return False
    if any(ch.isspace() for ch in text):
        return False
    return True


def xai_key_status_payload(secrets: "SecretStore") -> dict:
    """Return has_key / format / label / source. The key itself is never included."""
    source = secrets.get_xai_key_source()
    stored = secrets.get_xai_key()
    has_key = bool(stored)
    fmt = key_format_ok(stored) if has_key else None
    if not has_key:
        label = "ключ не задан"
    elif source == "env":
        label = "ключ из переменной окружения (не проверен)"
    else:
        label = "ключ сохранён (не проверен)"
    return {
        "has_key": has_key,
        "configured": has_key,
        "format_ok": fmt,
        "verified": False,
        "label": label,
        "source": source,
    }


def runpod_key_status_payload(secrets: "SecretStore") -> dict:
    """has_key / format / label / source for the Runpod key. Never includes the key."""
    source = secrets.get_runpod_key_source()
    stored = secrets.get_runpod_key()
    has_key = bool(stored)
    if not has_key:
        label = "ключ Runpod не задан"
    elif source == "env":
        label = "ключ Runpod из переменной окружения RUNPOD_API_KEY (не проверен)"
    else:
        label = "ключ Runpod сохранён (не проверен)"
    return {
        "has_key": has_key,
        "configured": has_key,
        "format_ok": key_format_ok(stored) if has_key else None,
        "verified": False,
        "label": label,
        "source": source,
    }
