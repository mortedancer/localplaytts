"""pc-run-fixes-7: voice-editor workshop — take analysis (duration, mean pitch, ASR match),
stability phrases and the paid-action confirm tokens.

Every paid action (Fish on Runpod) is two steps: the client asks for an estimate (job count
+ price from the ledger price) and gets a short-lived single-use ``confirm_token``; the paid
endpoint refuses to run without a token that covers at least that many jobs."""
from __future__ import annotations

import secrets
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from localplaytts.i18n import t

STABILITY_PHRASES = [
    "Ну что ты стоишь? Заходи, раз пришёл.",
    "Я правда не знаю, что тебе ответить. Давай завтра поговорим.",
    "Тише! Слышишь? Кто-то идёт по лестнице.",
]
#: relative mean-pitch drift from the anchor above which a voice is “unstable”
DRIFT_WARN = 0.08


def mean_pitch_hz(samples: List[int], sample_rate: int) -> Optional[float]:
    """Median F0 of the periodic loud frames (autocorrelation at 4 kHz, 60–400 Hz)."""
    from localplaytts.tts.garble import pitch_track

    _, track = pitch_track(samples, sample_rate, int16=True)
    voiced = [f for f in track if f]
    if len(voiced) < 3:
        return None
    return round(float(statistics.median(voiced)), 1)


def analyze(path: Path, text: str = "", settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """{duration_ms, pitch_hz, asr: {similarity, ok} | None, asr_error}. ASR only when a model is set."""
    from localplaytts.audio.wavutil import read_pcm16_mono

    samples, sr = read_pcm16_mono(path)
    out: Dict[str, Any] = {"duration_ms": int(round(len(samples) * 1000.0 / max(1, sr))),
                           "pitch_hz": mean_pitch_hz(samples, sr), "asr": None, "asr_error": None}
    if text and settings and str(settings.get("tts_garble_asr_model") or "").strip():
        try:
            from localplaytts.tts.garble import asr_check

            res, err = asr_check(text, samples, sr, settings)
            if res is not None:
                problem, sim = res
                out["asr"] = {"similarity": round(float(sim), 3), "ok": problem is None, "problem": problem}
            out["asr_error"] = err
        except Exception as exc:  # noqa: BLE001 — analysis never breaks the compare strip
            out["asr_error"] = str(exc)[:200]
    return out


def drift(pitch: Optional[float], ref: Optional[float]) -> Optional[float]:
    if not pitch or not ref:
        return None
    return round((pitch - ref) / ref, 4)


class PaidConfirm:
    """Single-use confirm tokens for paid batches (TTL 15 min)."""

    TTL_S = 900

    def __init__(self, clock=time.monotonic):
        self._tokens: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.clock = clock

    def issue(self, kind: str, jobs: int, usd: float, scope: str = "") -> str:
        tok = secrets.token_urlsafe(12)
        with self._lock:
            now = self.clock()
            self._tokens = {k: v for k, v in self._tokens.items() if v["exp"] > now}
            self._tokens[tok] = {"kind": kind, "jobs": int(jobs), "usd": float(usd), "scope": scope,
                                 "exp": now + self.TTL_S}
        return tok

    def consume(self, token: Optional[str], kind: str, jobs: int, scope: str = "") -> bool:
        if not token:
            return False
        with self._lock:
            t = self._tokens.get(token)
            if not t or t["exp"] < self.clock() or t["kind"] != kind or int(jobs) > t["jobs"]:
                return False
            if t["scope"] and scope and t["scope"] != scope:
                return False
            del self._tokens[token]
        return True


# ------------------------------------------------------------------ batches and drafts
MAX_BATCH_JOBS = 64
MAX_BATCH_TEXTS = 5


class DraftStore:
    """Batches of variant takes and their drafts: <root>/voice_editor_drafts.json + audio in
    <root>/voice_editor/drafts/<batch>/. Drafts are never deleted automatically — only by the user."""

    def __init__(self, path: Path, files_dir: Path):
        import json as _json  # noqa: F401  (kept local; module stays import-light)

        self.path = Path(path)
        self.files_dir = Path(files_dir)
        self._lock = threading.RLock()

    # -- persistence
    def _load(self) -> Dict[str, Any]:
        import json

        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("batches", {})
                    data.setdefault("drafts", {})
                    return data
            except (OSError, ValueError):
                pass
        return {"format": "localplaytts.voice_drafts/1", "batches": {}, "drafts": {}}

    def _save(self, data: Dict[str, Any]) -> None:
        import json
        import os

        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # -- batches
    def create_batch(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        from localplaytts.compat import utcnow_iso

        with self._lock:
            data = self._load()
            bid = "b%s" % secrets.token_hex(4)
            n = len(data["batches"]) + 1
            rec = dict(rec, id=bid, number=n, created_at=utcnow_iso(), status="queued", done=0, failed=0,
                       usd_spent=0.0, errors=[], label=rec.get("label") or "Пакет %d" % n)
            data["batches"][bid] = rec
            self._save(data)
        return rec

    def update_batch(self, bid: str, **changes: Any) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            b = data["batches"].get(bid)
            if b is None:
                raise KeyError(t("error.batch_not_found", id=bid))
            for k, v in changes.items():
                if k == "inc":
                    for kk, dv in v.items():
                        b[kk] = (b.get(kk) or 0) + dv
                elif k == "error":
                    b.setdefault("errors", []).append(v)
                    b["errors"] = b["errors"][-20:]
                else:
                    b[k] = v
            self._save(data)
            return dict(b)

    def batch(self, bid: str) -> Dict[str, Any]:
        with self._lock:
            b = self._load()["batches"].get(bid)
        if b is None:
            raise KeyError(t("error.batch_not_found", id=bid))
        return b

    def batches(self, voice_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._load()
        out = []
        for b in data["batches"].values():
            if voice_id and voice_id not in [v.get("voice_id") for v in b.get("voices") or []]:
                continue
            count = sum(1 for d in data["drafts"].values() if d.get("batch_id") == b["id"])
            out.append({k: v for k, v in b.items() if k != "plan"} | {"drafts": count})
        return sorted(out, key=lambda b: b.get("created_at") or "", reverse=True)

    # -- drafts
    def add_draft(self, bid: str, src: Path, meta: Dict[str, Any]) -> Dict[str, Any]:
        import shutil

        from localplaytts.compat import utcnow_iso

        with self._lock:
            data = self._load()
            did = "d%s" % secrets.token_hex(5)
            d = self.files_dir / bid
            d.mkdir(parents=True, exist_ok=True)
            name = "%s%s" % (did, Path(src).suffix.lower() or ".wav")
            shutil.copyfile(src, d / name)
            rec = dict(meta, id=did, batch_id=bid, file="%s/%s" % (bid, name), created_at=utcnow_iso(),
                       picked=None)
            data["drafts"][did] = rec
            self._save(data)
        return rec

    def drafts(self, batch_id: Optional[str] = None, voice_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._load()
        out = [d for d in data["drafts"].values()
               if (not batch_id or d.get("batch_id") == batch_id) and (not voice_id or d.get("voice_id") == voice_id)]
        return sorted(out, key=lambda d: (d.get("created_at") or "", d.get("order") or 0))

    def draft(self, did: str) -> Dict[str, Any]:
        with self._lock:
            d = self._load()["drafts"].get(did)
        if d is None:
            raise KeyError(t("error.variant_not_found"))
        return d

    def draft_path(self, did: str) -> Path:
        d = self.draft(did)
        p = (self.files_dir / d["file"]).resolve()
        if self.files_dir.resolve() not in p.parents:
            raise KeyError(t("error.variant_not_found"))
        return p

    def mark_picked(self, did: str, how: str, voice_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            d = data["drafts"].get(did)
            if d is None:
                raise KeyError(t("error.variant_not_found"))
            d["picked"] = {"as": how, "voice_id": voice_id}
            if voice_id and not d.get("voice_id"):
                d["voice_id"] = voice_id
            self._save(data)
            return dict(d)

    def adopt(self, batch_ids: List[str], voice_id: str, name: str = "") -> int:
        """Drafts of an unsaved voice's batches get tied to the voice once it is saved."""
        n = 0
        with self._lock:
            data = self._load()
            for d in data["drafts"].values():
                if d.get("batch_id") in batch_ids and not d.get("voice_id"):
                    d["voice_id"] = voice_id
                    if name:
                        d["voice_name"] = name
                    n += 1
            for bid in batch_ids:
                b = data["batches"].get(bid)
                for v in (b or {}).get("voices") or []:
                    if not v.get("voice_id"):
                        v["voice_id"] = voice_id
            self._save(data)
        return n

    def delete_drafts(self, ids: List[str]) -> int:
        """Only on the user's action (“Delete” / “Delete unselected in the batch”)."""
        n = 0
        with self._lock:
            data = self._load()
            for did in ids:
                d = data["drafts"].pop(did, None)
                if d is None:
                    continue
                n += 1
                try:
                    (self.files_dir / d["file"]).unlink()
                except OSError:
                    pass
            self._save(data)
        return n
