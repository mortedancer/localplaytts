"""Voice previews on disk (data/previews): cache, LRU cap, cleanup, safe names.

pc-run-fixes-6 §13.6 #4/#5: every preview is named by a hash of what was synthesized
(backend, model, mode, voice, text, seed, sampling) and stored with a sidecar ``<name>.json``
(signature + metadata such as the spoken text and seed, used by «Закрепить дубль как голос»).
The same request is served from disk (no synthesis, no Runpod money). The folder is capped by
size and file count (least recently used go first); «Очистить кэш» empties it.

File names are never taken from the client unsanitized: only ``[A-Za-z0-9_-]`` (≤ 80 chars),
the path must resolve inside the previews folder — ``..``, ``/``, ``\\``, drive letters and
separators are rejected (path traversal).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Optional

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def safe_name(raw: str, fallback: str = "voice") -> str:
    """Sanitize a client-given name into a file-safe stem (no separators, no dots)."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(raw or "")).strip("_")[:80]
    return s or fallback


def sig_name(prefix: str, sig: Dict[str, Any]) -> str:
    blob = json.dumps(sig, ensure_ascii=False, sort_keys=True, default=str)
    return "%s-%s" % (safe_name(prefix, "p"), hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16])


class PreviewCache:
    def __init__(self, root: Path, max_mb: float = 200.0, max_files: int = 400):
        self.root = Path(root)
        self.max_bytes = int(max(1.0, float(max_mb)) * 1024 * 1024)
        self.max_files = max(10, int(max_files))
        self._lock = threading.Lock()
        #: pc-run-fixes-10 F: paid (Fish / RunPod) previews live in previews/paid/ — never evicted
        #: by the LRU cap, cleared only on request («и платные»)
        self.paid_root = self.root / "paid"
        self._migrate_paid()

    @staticmethod
    def is_paid_name(name: str) -> bool:
        return str(name).startswith("f-")

    def _migrate_paid(self) -> None:
        if not self.root.is_dir():
            return
        for p in list(self.root.glob("f-*.wav")) + list(self.root.glob("f-*.json")):
            try:
                self.paid_root.mkdir(parents=True, exist_ok=True)
                os.replace(p, self.paid_root / p.name)
            except OSError:
                pass

    def configure(self, max_mb: Any = None, max_files: Any = None) -> None:
        try:
            if max_mb not in (None, ""):
                self.max_bytes = int(max(1.0, float(max_mb)) * 1024 * 1024)
            if max_files not in (None, ""):
                self.max_files = max(10, int(max_files))
        except (TypeError, ValueError):
            pass

    def path(self, name: str) -> Path:
        """Path of a preview by name; ValueError for anything that is not a plain safe name."""
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ValueError("bad preview name")
        base = self.paid_root if self.is_paid_name(name) else self.root
        base.mkdir(parents=True, exist_ok=True)
        p = (base / ("%s.wav" % name)).resolve()
        if p.parent != base.resolve():
            raise ValueError("bad preview name")
        return p

    def meta(self, name: str) -> Dict[str, Any]:
        try:
            p = self.path(name).with_suffix(".json")
            return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except (OSError, ValueError):
            return {}

    def lookup(self, name: str, sig: Dict[str, Any]) -> Optional[Path]:
        """The cached file when it was made from exactly this signature (touches it for LRU)."""
        p = self.path(name)
        if not p.is_file():
            return None
        m = self.meta(name)
        if m.get("sig") != json.loads(json.dumps(sig, ensure_ascii=False, sort_keys=True, default=str)):
            return None
        try:
            os.utime(p, None)
        except OSError:
            pass
        return p

    def store_meta(self, name: str, sig: Dict[str, Any], **meta: Any) -> None:
        p = self.path(name).with_suffix(".json")
        payload = {"sig": json.loads(json.dumps(sig, ensure_ascii=False, sort_keys=True, default=str))}
        payload.update(meta)
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.prune(keep=name)

    def _files(self):
        if not self.root.is_dir():
            return []
        out = []
        for p in self.root.glob("*.wav"):
            try:
                st = p.stat()
            except OSError:
                continue
            side = p.with_suffix(".json")
            size = st.st_size + (side.stat().st_size if side.is_file() else 0)
            out.append((st.st_mtime, size, p))
        return sorted(out)

    def _paid_files(self):
        return sorted(self.paid_root.glob("*.wav")) if self.paid_root.is_dir() else []

    def stats(self) -> Dict[str, Any]:
        files = self._files()
        paid = self._paid_files()
        usd = 0.0
        for p in paid:
            try:
                usd += float(json.loads(p.with_suffix(".json").read_text(encoding="utf-8")).get("usd") or 0.0)
            except (OSError, ValueError):
                pass
        return {"files": len(files), "bytes": sum(s for _, s, _ in files),
                "max_bytes": self.max_bytes, "max_files": self.max_files,
                "paid_files": len(paid), "paid_usd": round(usd, 4)}

    def _remove(self, p: Path) -> int:
        freed = 0
        for f in (p, p.with_suffix(".json")):
            try:
                freed += f.stat().st_size
                f.unlink()
            except OSError:
                pass
        return freed

    def prune(self, keep: Optional[str] = None) -> int:
        """Drop least recently used previews over the size/count cap. Returns files removed."""
        with self._lock:
            files = self._files()
            total = sum(s for _, s, _ in files)
            removed = 0
            for _mtime, size, p in files:
                if total <= self.max_bytes and len(files) - removed <= self.max_files:
                    break
                if keep and p.stem == keep:
                    continue
                self._remove(p)
                total -= size
                removed += 1
            # orphan sidecars
            for side in self.root.glob("*.json") if self.root.is_dir() else []:
                if not side.with_suffix(".wav").exists():
                    try:
                        side.unlink()
                    except OSError:
                        pass
            return removed

    def clear(self, include_paid: bool = False) -> Dict[str, Any]:
        """Free previews only by default; paid ones only with ``include_paid`` (F)."""
        with self._lock:
            files = self._files()
            freed = sum(self._remove(p) for _, _, p in files)
            removed = len(files)
            paid_removed = 0
            if include_paid:
                for p in self._paid_files():
                    freed += self._remove(p)
                    paid_removed += 1
            for p in list(self.root.glob("*.part*")) if self.root.is_dir() else []:
                try:
                    p.unlink()
                except OSError:
                    pass
            return {"removed": removed + paid_removed, "freed_bytes": freed, "paid_removed": paid_removed,
                    "paid_kept": len(self._paid_files())}
