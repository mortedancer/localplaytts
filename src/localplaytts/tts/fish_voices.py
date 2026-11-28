"""Ready-made Fish Audio Drama 3 voices (runpod_fish).

Recipe (maintainer, voice_candidates/ + voices_fish/): a ``[voice description]`` tag + seed, no
reference, gives take A; take A is then pinned as reference_audio + reference_text and every
other line is generated from it (clone of a self-generated voice). So a library voice is:

* **anchored** — tag + seed + the pinned take (reference file + transcript): assigning it makes
  the character a *clone on runpod_fish* (mode ``clone``, backend ``runpod_fish``);
* **design** — tag + seed only (no take yet): mode ``fish_design``; the tag leads every request.
  «Закрепить дубль как голос» pins a previewed/generated take and turns it into a clone.

Understood folder layouts (docs/voices_fish.md):

* Set A ``voice_candidates/candidates.json`` — ``{"candidates": {"F1": {"description",
  "file" (mp3 sample), "voice_design": {"text": "[tag] line", "seed", ...},
  "pinned_reference": {"file": "refs/F1_ref.wav", "transcript"}}}}``;
* Set B ``voices_fish/voices.json`` — ``[{"name", "gender", "description", "seed",
  "sampling": {...}, "anchor": {"tag", "text", "file"}, "sample_files": [...]}]``;
* generic ``*.json`` with ``"format": "localplaytts.fish_voices/1"`` (``voices`` list).

Only those files are read: helper scripts, logs, specs_*.json and anything with endpoint ids
or keys are ignored; free-text fields that name an endpoint (``model``, ``backend``) are not
kept. Files are copied into ``<data>/voice_library/<id>/`` (ref.wav, sample.*). Import is
idempotent: same params + same file contents → unchanged (nothing rewritten).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from localplaytts.compat import utcnow_iso
from localplaytts.i18n import t

FORMAT = "localplaytts.fish_voices/1"
FISH_MODE = "fish_design"
FISH_BACKEND = "runpod_fish"
MAX_DESCRIPTION = 400
MAX_JSON_BYTES = 2 * 1024 * 1024
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}

_TRANSLIT = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                     ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p",
                      "r", "s", "t", "u", "f", "h", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"]))
_TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*")


# --------------------------------------------------------------------------- profile helpers
def is_fish_voice(vp: Optional[Dict[str, Any]]) -> bool:
    """A design-only Fish voice (description tag + seed, no reference)."""
    vp = vp or {}
    return str(vp.get("mode") or vp.get("voice_mode") or "").strip().lower() in (FISH_MODE, "fish")


def routes_to_fish(vp: Optional[Dict[str, Any]]) -> bool:
    """Generated via runpod_fish: a design Fish voice, or a clone pinned for runpod_fish.
    A Qwen mode (ready voice / VoiceDesign) never routes there, whatever ``backend`` says."""
    vp = vp or {}
    if is_fish_voice(vp):
        return True
    mode = str(vp.get("mode") or vp.get("voice_mode") or "").strip().lower()
    return mode in ("clone", "base", "base_clone") and str(vp.get("backend") or "").lower() == FISH_BACKEND


def fish_description(vp: Optional[Dict[str, Any]]) -> str:
    vp = vp or {}
    return str(vp.get("voice_description") or vp.get("description") or "").strip()


def with_voice_tag(text: str, description: str) -> str:
    """Drama 3 text with the voice description as a leading direction tag."""
    desc = re.sub(r"[\[\]]", "", description or "").strip()
    if not desc:
        return text
    return "[%s] %s" % (desc[:MAX_DESCRIPTION], text)


def slug(name: str) -> str:
    s = "".join(_TRANSLIT.get(ch, ch) for ch in (name or "").lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return ("fish-" + s)[:60] if s else "fish-" + hashlib.sha1((name or "").encode("utf-8")).hexdigest()[:8]


def _num_or_none(val: Any) -> Optional[float]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None  # "worker default (0.7)" and the like: keep the worker default


def _sampling(raw: Any) -> Dict[str, float]:
    out: Dict[str, float] = {}
    if isinstance(raw, dict):
        for key in ("temperature", "top_p"):
            v = _num_or_none(raw.get(key))
            if v is not None:
                out[key] = min(1.0, max(0.1, v))
    return out


def _inside(folder: Path, rel: Any) -> Optional[Path]:
    """A file referenced by a voice JSON, only if it really lies inside the folder."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    p = (folder / rel.strip()).resolve()
    try:
        p.relative_to(folder.resolve())
    except ValueError:
        return None
    return p if p.is_file() and p.suffix.lower() in AUDIO_EXT else None


def _clean_id(vid: str) -> str:
    vid = re.sub(r"[^A-Za-z0-9_.-]+", "-", vid).strip("-.")[:80]
    if not vid:
        raise ValueError(t("error.empty_id"))
    return vid


# --------------------------------------------------------------------------- parsers
def normalize(raw: Any, source: str = "") -> Dict[str, Any]:
    """Generic entry → canonical dict (no files); ValueError with a Russian reason."""
    if not isinstance(raw, dict):
        raise ValueError(t("error.expected_voice_object"))
    name = str(raw.get("name") or "").strip()
    description = str(raw.get("description") or raw.get("voice_description") or "").strip()
    if not name:
        raise ValueError(t("error.no_name"))
    if not description:
        raise ValueError(t("error.voice_no_description_named", name=name))
    try:
        seed = int(raw.get("seed"))
    except (TypeError, ValueError):
        raise ValueError(t("error.voice_no_int_seed", name=name))
    sampling_in = raw.get("sampling") if isinstance(raw.get("sampling"), dict) else {}
    sampling: Dict[str, float] = {}
    for key in ("temperature", "top_p"):
        val = sampling_in.get(key, raw.get(key))
        if val not in (None, ""):
            try:
                sampling[key] = min(1.0, max(0.1, float(val)))
            except (TypeError, ValueError):
                raise ValueError(t("error.voice_bad_sampling", name=name, key=key))
    vid = str(raw.get("id") or "").strip() or slug(name)
    if not re.match(r"^[A-Za-z0-9_.-]{1,80}$", vid):
        raise ValueError(t("error.invalid_id", **{"id": vid[:80]}))
    tag = str(raw.get("voice_tag") or "").strip().strip("[]").strip() or description
    out: Dict[str, Any] = {
        "id": vid, "name": name, "description": description[:MAX_DESCRIPTION], "voice_tag": tag[:MAX_DESCRIPTION],
        "seed": seed & 0x7FFFFFFF, "sampling": sampling, "set": "custom",
    }
    for key in ("gender", "sample_text", "notes"):
        if raw.get(key):
            out[key] = str(raw[key]).strip()
    if isinstance(raw.get("tags"), list):
        out["tags"] = [str(t) for t in raw["tags"] if str(t).strip()][:12]
    if source:
        out["source"] = source
    return out


Entry = Tuple[Dict[str, Any], Dict[str, Path]]  # (voice, {"ref": path, "sample": path})


def _confirmed_seed(c: Dict[str, Any], pin: Dict[str, Any]) -> Optional[int]:
    """Seed of the line that was checked through the pinned reference (candidates.json
    ``second_line``), when that check used the same reference file."""
    sl = c.get("second_line") if isinstance(c.get("second_line"), dict) else {}
    if sl.get("seed") is None:
        return None
    ref = str(sl.get("reference") or "").strip()
    if ref and ref != str(pin.get("file") or "").strip():
        return None
    try:
        return int(sl["seed"]) & 0x7FFFFFFF
    except (TypeError, ValueError):
        return None


def _parse_candidates(folder: Path, data: Dict[str, Any], errors: List[str]) -> List[Entry]:
    out: List[Entry] = []
    cands = data.get("candidates")
    if not isinstance(cands, dict):
        errors.append("candidates.json: missing a candidates object")
        return out
    for key, c in cands.items():
        try:
            if not isinstance(c, dict):
                raise ValueError(t("error.not_an_object"))
            vd = c.get("voice_design") if isinstance(c.get("voice_design"), dict) else {}
            m = _TAG_RE.match(str(vd.get("text") or ""))
            tag = m.group(1).strip() if m else ""
            desc = str(c.get("description") or "").strip()
            if not (tag or desc):
                raise ValueError(t("error.no_voice_description"))
            try:
                seed = int(vd.get("seed"))
            except (TypeError, ValueError):
                raise ValueError(t("error.no_seed"))
            pin = c.get("pinned_reference") if isinstance(c.get("pinned_reference"), dict) else {}
            files: Dict[str, Path] = {}
            ref = _inside(folder, pin.get("file"))
            if pin.get("file") and ref is None:
                raise ValueError(t("error.sample_file_not_in_folder", name=str(pin.get("file"))[:80]))
            if ref is not None and str(pin.get("transcript") or "").strip():
                files["ref"] = ref
            sample = _inside(folder, c.get("file"))
            if sample is not None:
                files["sample"] = sample
            vid = _clean_id("vc-%s" % key)
            voice = {
                "id": vid, "name": "%s — %s" % (key, desc) if desc else str(key),
                "description": (desc or tag)[:MAX_DESCRIPTION], "voice_tag": (tag or desc)[:MAX_DESCRIPTION],
                "seed": seed & 0x7FFFFFFF, "sampling": _sampling(vd), "set": "voice_candidates",
                "gender": "female" if str(key)[:1].upper() == "F" else "male" if str(key)[:1].upper() == "M" else "",
                "source": "candidates.json#%s" % key,
            }
            if "ref" in files:
                voice["reference_transcript"] = str(pin["transcript"]).strip()
                # D5: lines are spoken through the pinned reference, so use the seed the reference
                # was confirmed with (second_line), not the design seed of take A.
                confirmed = _confirmed_seed(c, pin)
                if confirmed is not None and confirmed != voice["seed"]:
                    voice["design_seed"] = voice["seed"]
                    voice["seed"] = confirmed
                    voice["seed_source"] = "second_line"
            lines = data.get("lines")
            if isinstance(lines, dict) and lines:
                voice["sample_lines"] = {str(k): str(v) for k, v in lines.items()}
            out.append((voice, files))
        except ValueError as exc:
            errors.append("candidates.json[%s]: %s" % (key, exc))
    return out


def _parse_voices_list(folder: Path, items: List[Any], errors: List[str], fname: str) -> List[Entry]:
    out: List[Entry] = []
    for i, v in enumerate(items):
        try:
            if not isinstance(v, dict):
                raise ValueError(t("error.not_an_object"))
            if "anchor" not in v and "sample_files" not in v:
                out.append((normalize(v, source=fname), {}))
                continue
            name = str(v.get("name") or "").strip()
            if not name:
                raise ValueError(t("error.no_name"))
            anchor = v.get("anchor") if isinstance(v.get("anchor"), dict) else {}
            tag = str(anchor.get("tag") or "").strip().strip("[]").strip()
            desc = str(v.get("description") or "").strip()
            try:
                seed = int(v.get("seed"))
            except (TypeError, ValueError):
                raise ValueError(t("error.named_no_seed", name=name))
            files: Dict[str, Path] = {}
            transcript = str(anchor.get("text") or "").strip()
            lr = v.get("line_request") if isinstance(v.get("line_request"), dict) else {}
            if not transcript and isinstance(lr.get("reference_text"), list) and lr["reference_text"]:
                transcript = str(lr["reference_text"][0]).strip()
            ref = _inside(folder, anchor.get("file"))
            if anchor.get("file") and ref is None:
                raise ValueError(t("error.sample_file_not_in_folder", name=str(anchor.get("file"))[:80]))
            if ref is not None and transcript:
                files["ref"] = ref
            for sf in v.get("sample_files") or []:
                p = _inside(folder, sf)
                if p is not None and p.suffix.lower() == ".mp3":
                    files["sample"] = p
                    break
            sampling = _sampling(v.get("sampling"))
            if not sampling:
                sampling = _sampling(lr)
            voice = {
                "id": _clean_id("vf-%s" % name), "name": name,
                "description": (desc or tag)[:MAX_DESCRIPTION], "voice_tag": (tag or desc)[:MAX_DESCRIPTION],
                "seed": seed & 0x7FFFFFFF, "sampling": sampling, "set": "voices_fish",
                "gender": str(v.get("gender") or ""), "source": "%s#%s" % (fname, name),
            }
            if "ref" in files:
                voice["reference_transcript"] = transcript
                # D5: the per-line request (through the anchor) states the confirmed seed
                try:
                    lr_seed = int(lr["seed"]) & 0x7FFFFFFF if lr.get("seed") is not None else None
                except (TypeError, ValueError):
                    lr_seed = None
                if lr_seed is not None and lr_seed != voice["seed"]:
                    voice["design_seed"] = voice["seed"]
                    voice["seed"] = lr_seed
                    voice["seed_source"] = "line_request"
            if isinstance(v.get("sample_lines"), dict):
                voice["sample_lines"] = {str(k): str(x) for k, x in v["sample_lines"].items()}
            out.append((voice, files))
        except ValueError as exc:
            errors.append("%s[%d]: %s" % (fname, i, exc))
    return out


def read_dir(folder: Path) -> Tuple[List[Entry], List[str]]:
    """All voices of one folder (Set A, Set B or generic files) with their audio files."""
    entries: List[Entry] = []
    errors: List[str] = []
    folder = Path(folder)
    if not folder.is_dir():
        return entries, errors

    def load(path: Path) -> Any:
        if path.stat().st_size > MAX_JSON_BYTES:
            raise ValueError(t("error.file_too_large"))
        return json.loads(path.read_text(encoding="utf-8"))

    cand = folder / "candidates.json"
    voices = folder / "voices.json"
    if cand.is_file():
        try:
            data = load(cand)
            if isinstance(data, dict):
                entries += _parse_candidates(folder, data, errors)
        except (OSError, ValueError) as exc:
            errors.append("candidates.json: %s" % exc)
    if voices.is_file():
        try:
            data = load(voices)
            items = data.get("voices") if isinstance(data, dict) else data
            if isinstance(items, list):
                entries += _parse_voices_list(folder, items, errors, "voices.json")
        except (OSError, ValueError) as exc:
            errors.append("voices.json: %s" % exc)
    for path in sorted(folder.glob("*.json")):
        if path.name in ("candidates.json", "voices.json"):
            continue
        try:
            data = load(path)
        except (OSError, ValueError):
            continue  # specs, logs, foreign JSON: not voice files
        if isinstance(data, dict) and data.get("format") == FORMAT and isinstance(data.get("voices"), list):
            entries += _parse_voices_list(folder, data["voices"], errors, path.name)
    return entries, errors


# --------------------------------------------------------------------------- library
def _file_sha(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _params_sig(v: Dict[str, Any], files: Dict[str, Path]) -> str:
    keep = {k: v.get(k) for k in ("name", "description", "voice_tag", "seed", "design_seed", "sampling", "gender", "tags",
                                   "sample_text", "notes", "reference_transcript", "sample_lines", "set")}
    keep["files"] = {k: _file_sha(p) for k, p in sorted(files.items())}
    return hashlib.sha1(json.dumps(keep, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def profile_for(voice: Dict[str, Any], reference_rel: Optional[str] = None) -> Dict[str, Any]:
    """voice_profile fields that make a character speak with this library voice.

    With a pinned take (``reference_rel`` set by the caller after copying it into the project)
    the character becomes a clone on runpod_fish; otherwise a design Fish voice."""
    sampling = voice.get("sampling") or {}
    vp: Dict[str, Any] = {
        "backend": FISH_BACKEND, "fish_voice_id": voice["id"], "seed": int(voice["seed"]),
        "voice_name": voice.get("name"),
        "voice_description": voice.get("voice_tag") or voice.get("description"),
    }
    if reference_rel:
        vp.update(mode="clone", reference_audio_path=reference_rel,
                  reference_transcript=voice.get("reference_transcript") or "")
    else:
        vp["mode"] = FISH_MODE
    for key in ("temperature", "top_p"):
        if sampling.get(key) is not None:
            vp[key] = float(sampling[key])
    return vp


class FishVoiceLibrary:
    """<data>/voices_fish.json + files in <data>/voice_library/<id>/."""

    def __init__(self, path: Path, files_dir: Optional[Path] = None):
        self.path = Path(path)
        self.files_dir = Path(files_dir) if files_dir else self.path.parent / "voice_library"
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, Any]:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("voices"), list):
                    return data
            except (OSError, ValueError):
                pass
        return {"format": FORMAT, "voices": []}

    def _save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def list(self) -> List[Dict[str, Any]]:
        return [self._public(v) for v in self._load()["voices"]]

    def get(self, voice_id: str) -> Optional[Dict[str, Any]]:
        for v in self._load()["voices"]:
            if v.get("id") == voice_id:
                return dict(v)
        return None

    def _public(self, v: Dict[str, Any]) -> Dict[str, Any]:
        out = {k: x for k, x in v.items() if k not in ("sig",)}
        out["kind"] = "anchored" if v.get("reference_file") else "design"
        out["has_sample"] = bool(v.get("sample_file"))
        return out

    def file(self, voice_id: str, which: str) -> Optional[Path]:
        v = self.get(voice_id)
        if not v:
            return None
        name = v.get("reference_file") if which == "ref" else v.get("sample_file") if which == "sample" else None
        if not name:
            return None
        p = (self.files_dir / voice_id / name).resolve()
        try:
            p.relative_to(self.files_dir.resolve())
        except ValueError:
            return None
        return p if p.is_file() else None

    def _store_files(self, voice: Dict[str, Any], files: Dict[str, Path]) -> Dict[str, Any]:
        d = self.files_dir / voice["id"]
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)
        if "ref" in files:
            shutil.copyfile(files["ref"], d / ("ref" + files["ref"].suffix.lower()))
            voice["reference_file"] = "ref" + files["ref"].suffix.lower()
        if "sample" in files:
            shutil.copyfile(files["sample"], d / ("sample" + files["sample"].suffix.lower()))
            voice["sample_file"] = "sample" + files["sample"].suffix.lower()
        return voice

    def import_entries(self, entries: List[Entry]) -> Dict[str, Any]:
        stats: Dict[str, Any] = {"added": [], "updated": [], "unchanged": []}
        with self._lock:
            data = self._load()
            by_id = {v.get("id"): i for i, v in enumerate(data["voices"])}
            changed = False
            for voice, files in entries:
                sig = _params_sig(voice, files)
                idx = by_id.get(voice["id"])
                if idx is not None and data["voices"][idx].get("sig") == sig:
                    stats["unchanged"].append(voice["id"])
                    continue
                stored = self._store_files(dict(voice, sig=sig), files)
                if idx is None:
                    stored["imported_at"] = utcnow_iso()
                    data["voices"].append(stored)
                    by_id[voice["id"]] = len(data["voices"]) - 1
                    stats["added"].append(voice["id"])
                else:
                    stored["imported_at"] = data["voices"][idx].get("imported_at")
                    stored["updated_at"] = utcnow_iso()
                    data["voices"][idx] = stored
                    stats["updated"].append(voice["id"])
                changed = True
            if changed:
                self._save(data)
        stats["total"] = len(data["voices"])
        return stats

    # kept for callers/tests of the first version
    def import_voices(self, voices: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self.import_entries([(v, {}) for v in voices])

    def import_dir(self, folder: Path) -> Dict[str, Any]:
        entries, errors = read_dir(folder)
        stats = self.import_entries(entries)
        stats["errors"] = errors
        stats["folder"] = str(folder)
        stats["found"] = Path(folder).is_dir()
        return stats
