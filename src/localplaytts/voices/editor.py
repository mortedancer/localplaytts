"""Voice editor store (pc-run-fixes-7, maintainer: “a proper full voice editor”).

Every voice is a card: built-in Qwen speakers (read-only, can be duplicated), imported Fish voices
(sets A/B; editable — the first save keeps the imported state as v1) and the user's own voices.
A voice has versions v1, v2, …; ``current`` points at the active one, so rollback is a pointer
move and nothing is lost. An *anchor* is the take pinned as reference_audio + reference_text.

Storage: ``<data>/voice_editor.json`` + files in ``<data>/voice_editor/<id>/``. JSON next to
``voices_fish.json`` on purpose: no SQLite schema change on the PC (additive, lossless).
"""

from __future__ import annotations

import base64
import json
import random
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from localplaytts.compat import utcnow_iso
from localplaytts.voices.avatar import AVATAR_FILENAME, AvatarError, prepare_avatar
from localplaytts.i18n import t

FORMAT = "localplaytts.voice_editor/1"
EXPORT_FORMAT = "localplaytts.voice/1"
ENGINES = ("fish", "qwen")
GENDERS = ("female", "male", "other", "")

# Worker parameters with their ranges (Fish Drama 3 worker clamps temperature/top_p to 0.1–1.0).
PARAM_RANGES: Dict[str, Dict[str, float]] = {
    "temperature": {"min": 0.1, "max": 1.0, "step": 0.01, "default": 0.7},
    "top_p": {"min": 0.1, "max": 1.0, "step": 0.01, "default": 0.7},
    "max_new_tokens": {"min": 256, "max": 4096, "step": 64, "default": 1024},
    "tempo": {"min": 1.0, "max": 1.6, "step": 0.05, "default": 1.0},
}
HINTS = {
    "age": ["молодой", "лет 20", "лет 30", "средних лет", "пожилой"],
    "timbre": ["низкий", "высокий", "бархатный", "звонкий", "хрипловатый", "мягкий", "тёплый"],
    "manner": ["спокойно", "неспешно", "устало", "иронично", "взволнованно", "шёпотом", "разборчиво"],
}
MAX_DESCRIPTION = 400


class VoiceEditorError(ValueError):
    pass


def new_seed() -> int:
    return random.SystemRandom().randint(1, 2**31 - 1)


def _clean_id(vid: str) -> str:
    vid = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(vid)).strip("-.")[:80]
    if not vid:
        raise VoiceEditorError(t("error.empty_id"))
    return vid


def clean_params(raw: Dict[str, Any], base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Validate editor fields; unknown keys are dropped."""
    out: Dict[str, Any] = dict(base or {})
    raw = raw or {}
    if "name" in raw:
        out["name"] = str(raw.get("name") or "").strip()[:120]
    if "gender" in raw:
        g = str(raw.get("gender") or "")
        out["gender"] = g if g in GENDERS else "other"
    if "notes" in raw:
        out["notes"] = str(raw.get("notes") or "")[:2000]
    if "engine" in raw:
        e = str(raw.get("engine") or "fish").lower()
        if e not in ENGINES:
            raise VoiceEditorError(t("error.engine_fish_or_qwen"))
        out["engine"] = e
    if "description" in raw:
        out["description"] = str(raw.get("description") or "").strip().strip("[]").strip()[:MAX_DESCRIPTION]
    if "qwen_speaker" in raw:
        out["qwen_speaker"] = str(raw.get("qwen_speaker") or "")[:60]
    if "test_phrase" in raw:
        out["test_phrase"] = str(raw.get("test_phrase") or "")[:500]
    if "seed" in raw:
        try:
            out["seed"] = int(raw["seed"]) & 0x7FFFFFFF
        except (TypeError, ValueError):
            raise VoiceEditorError(t("error.seed_integer"))
    for key, rng in PARAM_RANGES.items():
        if key in raw:
            val = raw.get(key)
            if val in (None, ""):
                out.pop(key, None)
                continue
            try:
                f = float(val)
            except (TypeError, ValueError):
                raise VoiceEditorError(t("error.value_must_be_number", key=key))
            if not (rng["min"] - 1e-9 <= f <= rng["max"] + 1e-9):
                raise VoiceEditorError(t("error.value_out_of_range", key=key, min=rng["min"], max=rng["max"]))
            out[key] = int(f) if key == "max_new_tokens" else round(f, 4)
    out.setdefault("engine", "fish")
    out.setdefault("gender", "other")
    if not out.get("name") and out.get("description"):
        # pc7: a new voice may be named later — until then by its description
        words = re.split(r"[,;]\s*", out["description"])[0].split()[:4]
        out["name"] = " ".join(words)[:60].capitalize()
    if not out.get("name") and out.get("engine") == "qwen" and out.get("qwen_speaker"):
        out["name"] = "Qwen %s" % out["qwen_speaker"]
    if not out.get("name"):
        raise VoiceEditorError(t("error.voice_no_name"))
    if out["engine"] == "fish" and not out.get("description") and not out.get("_has_anchor"):
        raise VoiceEditorError(t("error.fish_need_description_tag"))
    if out["engine"] == "qwen" and not out.get("qwen_speaker"):
        raise VoiceEditorError(t("error.qwen_need_speaker"))
    out.pop("_has_anchor", None)
    if out["engine"] == "fish" and out.get("seed") is None:
        out["seed"] = new_seed()
    return out


def _params_from_imported(v: Dict[str, Any]) -> Dict[str, Any]:
    sampling = v.get("sampling") or {}
    p: Dict[str, Any] = {
        "name": v.get("name") or v.get("id"), "gender": v.get("gender") or "other",
        "notes": v.get("notes") or "", "engine": "fish",
        "description": v.get("voice_tag") or v.get("description") or "",
        "seed": int(v.get("seed") or 0),
    }
    for k in ("temperature", "top_p"):
        if sampling.get(k) is not None:
            p[k] = float(sampling[k])
    if v.get("sample_text"):
        p["test_phrase"] = v["sample_text"]
    return p


class VoiceEditorStore:
    def __init__(self, root: Path, fish_lib: Any, presets: List[Dict[str, Any]]):
        self.path = Path(root) / "voice_editor.json"
        self.files = Path(root) / "voice_editor"
        self.fish_lib = fish_lib
        self.presets = presets
        self._lock = threading.RLock()

    # ------------------------------------------------------------- persistence
    def _load(self) -> Dict[str, Any]:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("voices"), dict):
                    data.setdefault("hidden", [])
                    return data
            except (OSError, ValueError):
                pass
        return {"format": FORMAT, "voices": {}, "hidden": []}

    def _save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # ------------------------------------------------------------- views
    def _builtin(self, pid: str) -> Optional[Dict[str, Any]]:
        for p in self.presets:
            if "qwen-" + p["id"] == pid:
                return p
        return None

    def _card_builtin(self, p: Dict[str, Any]) -> Dict[str, Any]:
        return self._with_avatar({"id": "qwen-" + p["id"], "name": p["name"], "origin": "builtin", "readonly": True,
                "engine": "qwen", "gender": p.get("gender") or "other", "tags": p.get("style_tags") or [],
                "version": 1, "versions": 1, "has_anchor": False, "scope": "shared",
                "params": {"name": p["name"], "engine": "qwen", "qwen_speaker": p["id"], "gender": p.get("gender") or "other"}})

    def _card_record(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        cur = self._version(rec)
        params = cur["params"]
        return self._with_avatar({
                "id": rec["id"], "name": params.get("name"), "origin": rec.get("origin", "user"), "readonly": False,
                "engine": params.get("engine", "fish"), "gender": params.get("gender") or "other",
                "tags": rec.get("tags") or [], "version": cur["v"], "versions": len(rec["versions"]),
                "has_anchor": bool(cur.get("anchor")), "scope": rec.get("scope", "shared"),
                "project_id": rec.get("project_id"), "based_on": rec.get("based_on"),
                "set": rec.get("set"), "params": params,
                "anchor": self._anchor_public(rec, cur)})

    def _anchor_public(self, rec: Dict[str, Any], cur: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        a = cur.get("anchor")
        if not a:
            return None
        return {"text": a.get("text"), "seed": a.get("seed"), "from": a.get("from"), "file": a.get("file"),
                "duration_s": a.get("duration_s"), "design_seed": a.get("design_seed")}

    def _imported_record(self, v: Dict[str, Any]) -> Dict[str, Any]:
        """Virtual v1 of an imported Fish voice (materialized on the first save)."""
        anchor = None
        if v.get("reference_file"):
            anchor = {"file": "@fish/%s" % v.get("reference_file"), "text": v.get("reference_transcript") or "",
                      "seed": v.get("seed"), "from": "import", "design_seed": v.get("design_seed")}
        return {"id": v["id"], "origin": "imported", "set": v.get("set"), "tags": v.get("tags") or [],
                "scope": "shared", "current": 1,
                "versions": [{"v": 1, "created_at": v.get("imported_at"), "note": "import",
                              "params": _params_from_imported(v), "anchor": anchor}]}

    @staticmethod
    def _version(rec: Dict[str, Any], v: Optional[int] = None) -> Dict[str, Any]:
        want = v if v is not None else rec.get("current", 1)
        for x in rec["versions"]:
            if x["v"] == want:
                return x
        return rec["versions"][-1]

    def _record(self, data: Dict[str, Any], vid: str) -> Optional[Dict[str, Any]]:
        if vid in data["voices"]:
            return data["voices"][vid]
        if self.fish_lib is not None:
            v = self.fish_lib.get(vid)
            if v:
                return self._imported_record(v)
        return None

    def list(self, project_id: Optional[str] = None, assigned_ids: Optional[set] = None) -> Dict[str, Any]:
        data = self._load()
        hidden = set(data.get("hidden") or [])
        cards: List[Dict[str, Any]] = []
        seen = set()
        if self.fish_lib is not None:
            for v in self.fish_lib.list():
                if v["id"] in hidden:
                    continue
                rec = data["voices"].get(v["id"]) or self._imported_record(v)
                cards.append(self._card_record(rec))
                seen.add(v["id"])
        for vid, rec in data["voices"].items():
            if vid in seen or vid in hidden or rec.get("deleted"):
                continue
            cards.append(self._card_record(rec))
        cards += [self._card_builtin(p) for p in self.presets]
        assigned_ids = assigned_ids or set()
        shared = [c for c in cards if c.get("scope") != "project"]
        project = [c for c in cards if (c.get("scope") == "project" and c.get("project_id") == project_id)
                   or c["id"] in assigned_ids] if project_id else []
        return {"shared": shared, "project": project, "hints": HINTS, "ranges": PARAM_RANGES}

    def get(self, vid: str) -> Dict[str, Any]:
        p = self._builtin(vid)
        if p:
            card = self._card_builtin(p)
            card["history"] = [{"v": 1, "note": "built-in Qwen voice", "created_at": None, "current": True}]
            return card
        data = self._load()
        rec = self._record(data, vid)
        if rec is None or rec.get("deleted"):
            raise KeyError(t("error.voice_not_found", id=vid))
        card = self._card_record(rec)
        card["history"] = [{"v": x["v"], "note": x.get("note"), "created_at": x.get("created_at"),
                            "current": x["v"] == rec.get("current", 1),
                            "params": x["params"], "has_anchor": bool(x.get("anchor"))} for x in rec["versions"]]
        return card

    # ------------------------------------------------------------- edits
    def _dir(self, vid: str) -> Path:
        return self.files / _clean_id(vid)

    def avatar_path(self, vid: str) -> Optional[Path]:
        p = (self._dir(vid) / AVATAR_FILENAME).resolve()
        try:
            p.relative_to(self.files.resolve())
        except ValueError:
            return None
        return p if p.is_file() else None

    def _with_avatar(self, card: Dict[str, Any]) -> Dict[str, Any]:
        p = self.avatar_path(card["id"])
        card["has_avatar"] = bool(p)
        if p is not None:
            card["avatar_url"] = "/api/v1/voice-editor/voices/%s/avatar?v=%d" % (card["id"], int(p.stat().st_mtime))
        else:
            card["avatar_url"] = None
        return card

    def set_avatar(self, vid: str, data: bytes) -> Dict[str, Any]:
        self.get(vid)  # 404 if unknown
        prepared = prepare_avatar(data)
        d = self._dir(vid)
        d.mkdir(parents=True, exist_ok=True)
        dest = d / AVATAR_FILENAME
        tmp = d / (AVATAR_FILENAME + ".tmp")
        tmp.write_bytes(prepared)
        tmp.replace(dest)
        return self.get(vid)

    def delete_avatar(self, vid: str) -> Dict[str, Any]:
        self.get(vid)
        p = self.avatar_path(vid)
        if p is not None:
            p.unlink()
        return self.get(vid)

    def anchor_path(self, vid: str, version: Optional[int] = None) -> Optional[Path]:
        data = self._load()
        rec = self._record(data, vid)
        if not rec:
            return None
        a = self._version(rec, version).get("anchor")
        if not a or not a.get("file"):
            return None
        f = str(a["file"])
        if f.startswith("@fish/"):
            return self.fish_lib.file(vid, "ref") if self.fish_lib is not None else None
        p = (self._dir(vid) / f).resolve()
        try:
            p.relative_to(self.files.resolve())
        except ValueError:
            return None
        return p if p.is_file() else None

    def create(self, params: Dict[str, Any], scope: str = "shared", project_id: Optional[str] = None,
               origin: str = "user", based_on: Optional[str] = None, vid: Optional[str] = None,
               anchor: Optional[Dict[str, Any]] = None, note: str = "created") -> Dict[str, Any]:
        clean = clean_params(dict(params, _has_anchor=bool(anchor)))
        with self._lock:
            data = self._load()
            base = _clean_id(vid or ("uv-%s" % re.sub(r"[^a-z0-9]+", "-", _translit(clean["name"]).lower()).strip("-")[:30] or "uv"))
            new = base
            i = 2
            while new in data["voices"] or (self.fish_lib is not None and self.fish_lib.get(new)) or self._builtin(new):
                new = "%s-%d" % (base, i)
                i += 1
            rec = {"id": new, "origin": origin, "based_on": based_on, "scope": scope if scope in ("shared", "project") else "shared",
                   "project_id": project_id if scope == "project" else None, "current": 1, "created_at": utcnow_iso(),
                   "versions": [{"v": 1, "created_at": utcnow_iso(), "note": note, "params": clean, "anchor": None}]}
            data["voices"][new] = rec
            if anchor:
                rec["versions"][0]["anchor"] = self._store_anchor(new, 1, anchor)
            self._save(data)
        return self.get(new)

    def save(self, vid: str, params: Dict[str, Any], anchor: Any = "keep", note: str = "") -> Dict[str, Any]:
        """New version from the current one + changes. anchor: "keep" | None (clear the anchor) | {path, text, seed, from}."""
        if self._builtin(vid):
            raise VoiceEditorError(t("error.builtin_voice_readonly"))
        with self._lock:
            data = self._load()
            rec = self._record(data, vid)
            if rec is None or rec.get("deleted"):
                raise KeyError(t("error.voice_not_found", id=vid))
            cur = self._version(rec)
            next_v = max(x["v"] for x in rec["versions"]) + 1
            new_anchor = cur.get("anchor") if anchor == "keep" else None
            clean = clean_params(dict(params, _has_anchor=bool(new_anchor) or isinstance(anchor, dict)), base=cur["params"])
            if isinstance(anchor, dict):
                new_anchor = self._store_anchor(vid, next_v, anchor)
            rec["versions"].append({"v": next_v, "created_at": utcnow_iso(), "note": note or "v%d" % next_v,
                                    "params": clean, "anchor": new_anchor})
            rec["current"] = next_v
            data["voices"][vid] = rec
            self._save(data)
        return self.get(vid)

    def rollback(self, vid: str, version: int) -> Dict[str, Any]:
        with self._lock:
            data = self._load()
            rec = self._record(data, vid)
            if rec is None:
                raise KeyError(t("error.voice_not_found", id=vid))
            if not any(x["v"] == int(version) for x in rec["versions"]):
                raise VoiceEditorError(t("error.voice_version_missing", version=version))
            rec["current"] = int(version)
            data["voices"][vid] = rec
            self._save(data)
        return self.get(vid)

    def duplicate(self, vid: str, name: Optional[str] = None, scope: str = "shared",
                  project_id: Optional[str] = None) -> Dict[str, Any]:
        src = self.get(vid)
        params = dict(src["params"])
        params["name"] = name or ("%s (copy)" % params.get("name"))
        if src.get("readonly") and src.get("engine") == "qwen":
            params.setdefault("engine", "qwen")
        anchor = None
        ap = self.anchor_path(vid) if src.get("anchor") else None
        if ap is not None:
            anchor = {"path": ap, "text": src["anchor"].get("text"), "seed": src["anchor"].get("seed"),
                      "from": "copy %s" % vid}
        card = self.create(params, scope=scope, project_id=project_id, origin="duplicate", based_on=vid,
                           anchor=anchor, note="copy «%s» v%s" % (src.get("name"), src.get("version")))
        src_av = self.avatar_path(vid)
        if src_av is not None:
            d = self._dir(card["id"])
            d.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_av, d / AVATAR_FILENAME)
            card = self.get(card["id"])
        return card

    def delete(self, vid: str) -> None:
        if self._builtin(vid):
            raise VoiceEditorError(t("error.builtin_voice_undeletable"))
        with self._lock:
            data = self._load()
            rec = self._record(data, vid)
            if rec is None:
                raise KeyError(t("error.voice_not_found", id=vid))
            if rec.get("origin") == "imported":
                if vid not in data["hidden"]:
                    data["hidden"].append(vid)  # the set's folder still has it; hidden from the library
            else:
                rec["deleted"] = True
                rec["deleted_at"] = utcnow_iso()
                data["voices"][vid] = rec
            self._save(data)

    def _store_anchor(self, vid: str, version: int, anchor: Dict[str, Any]) -> Dict[str, Any]:
        src = Path(anchor["path"])
        if not src.is_file():
            raise VoiceEditorError(t("error.anchor_file_missing"))
        d = self._dir(vid)
        d.mkdir(parents=True, exist_ok=True)
        name = "anchor_v%d%s" % (version, src.suffix.lower() or ".wav")
        shutil.copyfile(src, d / name)
        text = str(anchor.get("text") or "").strip()
        if not text:
            raise VoiceEditorError(t("error.anchor_no_text"))
        out = {"file": name, "text": text, "seed": anchor.get("seed"), "from": anchor.get("from") or "",
               "created_at": utcnow_iso()}
        if anchor.get("duration_s") is not None:
            out["duration_s"] = anchor["duration_s"]
        return out

    # ------------------------------------------------------------- export / import (one file)
    def export_voice(self, vid: str) -> Dict[str, Any]:
        card = self.get(vid)
        out: Dict[str, Any] = {"format": EXPORT_FORMAT, "exported_at": utcnow_iso(), "id": card["id"],
                               "origin": card.get("origin"), "version": card.get("version"),
                               "params": card["params"], "anchor": None}
        ap = self.anchor_path(vid) if card.get("anchor") else None
        if ap is not None:
            out["anchor"] = {"text": card["anchor"].get("text"), "seed": card["anchor"].get("seed"),
                             "filename": ap.name, "audio_base64": base64.b64encode(ap.read_bytes()).decode("ascii")}
        av = self.avatar_path(vid)
        if av is not None:
            out["avatar"] = {"filename": av.name, "image_base64": base64.b64encode(av.read_bytes()).decode("ascii")}
        return out

    def import_voice(self, payload: Dict[str, Any], tmp_dir: Path) -> Dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("format") != EXPORT_FORMAT:
            raise VoiceEditorError(t("error.not_a_voice_file", format=EXPORT_FORMAT))
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        anchor = None
        a = payload.get("anchor")
        if isinstance(a, dict) and a.get("audio_base64"):
            tmp_dir.mkdir(parents=True, exist_ok=True)
            suffix = Path(str(a.get("filename") or "anchor.wav")).suffix.lower()
            if suffix not in (".wav", ".mp3", ".flac"):
                suffix = ".wav"
            f = tmp_dir / ("anchor" + suffix)
            try:
                f.write_bytes(base64.b64decode(a["audio_base64"]))
            except (ValueError, TypeError):
                raise VoiceEditorError(t("error.anchor_in_file_corrupt"))
            anchor = {"path": f, "text": a.get("text"), "seed": a.get("seed"), "from": "file import"}
        card = self.create(params, origin="user", based_on=payload.get("id"), anchor=anchor, note="imported from a file")
        av = payload.get("avatar")
        if isinstance(av, dict) and av.get("image_base64"):
            try:
                raw = base64.b64decode(av["image_base64"])
            except (ValueError, TypeError):
                raise VoiceEditorError(t("error.avatar_in_file_corrupt"))
            try:
                card = self.set_avatar(card["id"], raw)
            except AvatarError as exc:
                raise VoiceEditorError(t("error.avatar_in_file", exc=exc))
        return card


_TR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
               ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
                "u", "f", "h", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"]))


def _translit(s: str) -> str:
    return "".join(_TR.get(ch, _TR.get(ch.lower(), ch)) for ch in s)
