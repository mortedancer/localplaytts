"""SFX / non-speech protection and markup scope helpers (xai_markup_scope SPEC).

Non-speech lines (ЗВУК:, stage directions, headings) stay verbatim on the line
and are never emptied into stage_note. Comments (instruct) may be dropped;
the speech that follows must remain.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Unique placeholder the model may see instead of the cue text.
PLACEHOLDER_RE = re.compile(r"⟦(?:SFX|STAGE|HEADING):([0-9a-fA-F\-]{8,})⟧")
SFX_TOKEN_RE = re.compile(r"(?:^|[\s.!?…;:—-])ЗВУК\s*:", re.IGNORECASE)
INSTRUCT_RE = re.compile(
    r"^\s*instruct\s*:\s*(?:«[^»]*»|\"[^\"]*\"|„[^“]*“|'[^']*')\s*",
    re.IGNORECASE | re.DOTALL,
)
NON_SPEECH_TYPES = frozenset({"stage_direction", "stage", "heading", "pause"})

# Latin vowel + acute (U+00E1…) used by the model instead of Cyrillic + U+0301.
_LATIN_ACUTE = {
    "á": "а", "é": "е", "í": "и", "ó": "о", "ú": "у", "ý": "ы",
    "Á": "А", "É": "Е", "Í": "И", "Ó": "О", "Ú": "У", "Ý": "Ы",
}
_LATIN_ACUTE_TO_STRESS = {
    "á": "а́", "é": "е́", "í": "и́", "ó": "о́", "ú": "у́", "ý": "ы́",
    "Á": "А́", "É": "Е́", "Í": "И́", "Ó": "О́", "Ú": "У́", "Ý": "Ы́",
}


def is_sfx_text(text: Optional[str]) -> bool:
    """A line that is or contains a `ЗВУК:` cue (whole line or a clause)."""
    raw = (text or "").strip()
    if not raw:
        return False
    if re.match(r"^ЗВУК\s*:", raw, re.IGNORECASE):
        return True
    return bool(SFX_TOKEN_RE.search(" " + raw))


def is_non_speech(line_type: Optional[str], text: Optional[str] = None) -> bool:
    kind = (line_type or "").strip().lower()
    if kind in NON_SPEECH_TYPES:
        return True
    return is_sfx_text(text)


def placeholder_for(line_id: str, text: Optional[str] = None, line_type: Optional[str] = None) -> str:
    kind = "SFX" if is_sfx_text(text) else ("HEADING" if (line_type or "") == "heading" else "STAGE")
    return "⟦%s:%s⟧" % (kind, line_id)


def is_placeholder(text: Optional[str]) -> bool:
    return bool(PLACEHOLDER_RE.fullmatch((text or "").strip()))


def strip_instruct(text: Optional[str]) -> str:
    """Drop a leading ``instruct: «…»`` comment; keep the speech that follows."""
    raw = text or ""
    return INSTRUCT_RE.sub("", raw, count=1).strip()


def speech_after_instruct(text: Optional[str]) -> str:
    """The spoken tail after an instruct comment, or the whole text if there is none."""
    raw = (text or "").strip()
    if not INSTRUCT_RE.match(raw):
        return raw
    return strip_instruct(raw)


def fold_latin_acutes(text: Optional[str]) -> str:
    """Map Latin vowel+acute to the Cyrillic vowel (for wording comparison)."""
    out = text or ""
    for src, dst in _LATIN_ACUTE.items():
        out = out.replace(src, dst)
    return out


def rewrite_latin_acutes(text: Optional[str]) -> str:
    """Rewrite Latin acute vowels as Cyrillic + combining U+0301 (visible markup)."""
    out = text or ""
    for src, dst in _LATIN_ACUTE_TO_STRESS.items():
        out = out.replace(src, dst)
    return out


def restore_non_speech_text(
    original_text: Optional[str],
    proposed: Optional[str],
    stage_note: Optional[str] = None,
    line_type: Optional[str] = None,
) -> str:
    """Visible text of a frozen non-speech line: original, else stage_note, never empty
    when the original was not empty. Ignores whatever the model wrote (including
    placeholders and typo'd notes)."""
    orig = (original_text or "").strip()
    if is_non_speech(line_type, orig) or is_non_speech(line_type, proposed) or is_sfx_text(stage_note):
        if orig:
            return original_text or orig
        note = (stage_note or "").strip()
        if note and not is_placeholder(note):
            return stage_note or note
    prop = proposed or ""
    if is_placeholder(prop):
        return original_text or ""
    return prop


def protect_payload_line(line: Dict[str, Any]) -> Dict[str, Any]:
    """Replace a non-speech body with a placeholder before the text is sent to xAI."""
    entry = dict(line)
    lid = str(entry.get("id") or "")
    text = entry.get("original_text") or entry.get("marked_text") or ""
    kind = entry.get("line_type")
    if lid and is_non_speech(kind, text):
        entry["role"] = "sfx" if is_sfx_text(text) else "nonspeech"
        entry["original_text"] = placeholder_for(lid, text, kind)
        if "marked_text" in entry:
            entry["marked_text"] = entry["original_text"]
    return entry


def line_scope_stats(lines: Iterable[Dict[str, Any]], scenes: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Breakdown for the confirm dialog: counts and titles of the selected lines."""
    rows = list(lines)
    dialogue = stage = sfx = heading = other = 0
    scene_ids = []
    for ln in rows:
        text = ln.get("original_text") or ln.get("marked_text") or ""
        kind = (ln.get("line_type") or "dialogue").lower()
        if is_sfx_text(text):
            sfx += 1
        elif kind == "heading":
            heading += 1
        elif kind in ("stage_direction", "stage", "pause"):
            stage += 1
        elif kind == "dialogue":
            dialogue += 1
        else:
            other += 1
        sid = ln.get("scene_id")
        if sid and sid not in scene_ids:
            scene_ids.append(sid)
    titles_by_id = {s.get("id"): (s.get("title") or "") for s in (scenes or []) if s.get("id")}
    titles = [titles_by_id[s] for s in scene_ids if titles_by_id.get(s)]
    return {
        "line_count": len(rows),
        "scene_count": len(scene_ids) or (1 if rows else 0),
        "scene_ids": scene_ids,
        "scene_titles": titles,
        "breakdown": {
            "dialogue": dialogue,
            "stage_direction": stage,
            "sfx": sfx,
            "heading": heading,
            "other": other,
        },
    }


def classify_scope(scope: Optional[str], line_ids: Optional[List[str]], all_count: int) -> str:
    """Normalize a request scope. Empty ids without ``project`` is an error (caller raises)."""
    raw = (scope or "").strip().lower()
    if raw in ("project", "scene", "selection"):
        return raw
    ids = [i for i in (line_ids or []) if i]
    if not ids:
        return ""  # missing — caller must 400 unless explicit text
    if len(ids) == all_count and all_count > 0:
        return "project"
    return "selection"


def accept_marked_text(
    original_text: Optional[str],
    proposed: Optional[str],
    line_type: Optional[str] = None,
    stage_note: Optional[str] = None,
) -> Optional[str]:
    """Value to write as marked_text on accept. Never returns ``\"\"`` over a
    non-empty SFX / stage / heading original. None means «skip this row»."""
    orig = original_text or ""
    if is_non_speech(line_type, orig) or is_sfx_text(orig):
        restored = restore_non_speech_text(orig, proposed, stage_note, line_type)
        if not (restored or "").strip() and orig.strip():
            return orig
        return restored
    # Dialogue: empty proposed must not wipe speech that followed a dropped instruct
    if proposed is not None and not str(proposed).strip():
        speech = speech_after_instruct(orig)
        if speech:
            return None  # skip — do not write empty over speech
        if orig.strip() and is_non_speech(line_type, orig):
            return orig
        return None
    return proposed
