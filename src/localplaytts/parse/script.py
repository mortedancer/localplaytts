from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from localplaytts.ids import new_id

# Act / scene headings (RU + EN).
ACT_RE = re.compile(
    r"^\s*(?:#{1,3}\s*)?(АКТ|ДЕЙСТВИЕ|КАРТИНА|ACT)\s+"
    r"([IVXLCDM]+|\d+|[А-ЯЁA-Z]+)\s*[.:,—–-]?\s*(.*)$",
    re.IGNORECASE,
)
SCENE_RE = re.compile(
    r"^\s*(?:#{1,3}\s*)?(СЦЕНА|ЯВЛЕНИЕ|SCENE)\s+"
    r"([IVXLCDM]+|\d+)\s*[.:,—–-]?\s*(.*)$",
    re.IGNORECASE,
)

# Character: text   or   Character (remark): text
CHAR_COLON_RE = re.compile(
    r"^\s*(?:#{0,6}\s*)?"
    r"(?P<name>[А-ЯЁA-Z][А-ЯЁа-яёA-Za-z0-9\- ]{0,60}?)"
    r"(?:\s*\((?P<remark>[^)]{0,80})\))?\s*:\s*(?P<text>.*)$"
)

# [Name] text
BRACKET_CHAR_RE = re.compile(
    r"^\s*\[(?P<name>[^\]\n]{1,80})\]\s*(?P<text>.*)$"
)

# Character. text   or   Character (remark). text
# Classical Russian play cue: «Лопахин. Текст» / «Лопахин (прислушивается). Текст».
CHAR_PERIOD_RE = re.compile(
    r"^\s*(?P<name>[А-ЯЁA-Z][А-ЯЁа-яёA-Za-z\-]+(?:[ \-][А-ЯЁA-Z][А-ЯЁа-яёA-Za-z\-]+)?)"
    r"(?:\s*\((?P<remark>[^)]{0,80})\))?"
    r"\.\s+(?P<text>\S.*)$"
)

# Whole-line stage direction: ( ... ) or *...*
STAGE_LINE_RE = re.compile(
    r"^\s*(?:\((?P<paren>.+)\)|\*(?P<ital>.+)\*)\s*$"
)

EMOTION_HINTS = {
    "устало", "усталая", "шёпотом", "шепотом", "тихо", "громко", "зло",
    "радостно", "нежно", "холодно", "сердито", "плача", "смеясь", "сквозь слёзы",
    "сквозь слезы", "paused", "whisper", "angrily", "sadly", "happily",
}

SKIP_COLON_NAMES = {
    "примечание", "примечания", "note", "примечание автора", "http", "https",
    "tel", "attention", "warning",
}


@dataclass
class ParsedLine:
    character: Optional[str]
    original_text: str
    line_type: str  # dialogue | stage_direction | heading
    order: int
    # «КИРА (внутренний голос). …» — the cue's parenthetical is a stage direction for
    # this line, never part of the name. Kept losslessly in line.params.cue_remark.
    remark: Optional[str] = None


@dataclass
class ParsedScene:
    title: str
    order: int
    heading_raw: Optional[str] = None
    act_title: Optional[str] = None
    lines: List[ParsedLine] = field(default_factory=list)


@dataclass
class ParsedAct:
    title: str
    order: int
    heading_raw: Optional[str] = None


@dataclass
class ParsedScript:
    scenes: List[ParsedScene] = field(default_factory=list)
    acts: List[ParsedAct] = field(default_factory=list)
    characters: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_entities(self, project_id: str) -> Dict[str, List[Dict[str, Any]]]:
        """Build insertable entity dicts with official §5 field names."""
        act_ids: Dict[str, str] = {}
        acts_out: List[Dict[str, Any]] = []
        for act in self.acts:
            aid = new_id()
            act_ids[act.title] = aid
            acts_out.append({
                "id": aid,
                "project_id": project_id,
                "title": act.title,
                "order": act.order,
                "heading_raw": act.heading_raw,
            })
        scenes_out: List[Dict[str, Any]] = []
        lines_out: List[Dict[str, Any]] = []
        char_ids: Dict[str, str] = {}
        characters_out: List[Dict[str, Any]] = []

        def ensure_char(name: Optional[str]) -> Optional[str]:
            if not name:
                return None
            key = name.strip()
            if not key:
                return None
            fold = key.casefold()
            if fold not in char_ids:
                cid = new_id()
                char_ids[fold] = cid
                characters_out.append({
                    "id": cid,
                    "project_id": project_id,
                    "name": key,
                    "voice_profile": {},
                    "default_instruct": None,
                    "aliases": [],
                    "order": len(characters_out),
                })
            return char_ids[fold]

        for scene in self.scenes:
            sid = new_id()
            act_id = act_ids.get(scene.act_title) if scene.act_title else None
            scenes_out.append({
                "id": sid,
                "project_id": project_id,
                "title": scene.title,
                "order": scene.order,
                "act_id": act_id,
                "heading_raw": scene.heading_raw,
            })
            for ln in scene.lines:
                lines_out.append({
                    "id": new_id(),
                    "scene_id": sid,
                    "character_id": ensure_char(ln.character),
                    "original_text": ln.original_text,
                    "marked_text": ln.original_text,
                    "params": ({"cue_remark": ln.remark} if ln.remark else {}),
                    "audio_path": None,
                    "status": "draft",
                    "seed": None,
                    "markup_source": "manual",
                    "project_id": project_id,
                    "line_type": ln.line_type,
                    "order": ln.order,
                })
        # Include characters discovered only in the character list.
        for name in self.characters:
            ensure_char(name)
        return {
            "acts": acts_out,
            "scenes": scenes_out,
            "characters": characters_out,
            "lines": lines_out,
        }


def _is_emotion_bracket(name: str) -> bool:
    text = name.strip().casefold()
    if not text:
        return True
    if "," in text or " " in text:
        parts = [p.strip() for p in re.split(r"[,;]", text) if p.strip()]
        if parts and all(
            p in EMOTION_HINTS or any(h in p for h in EMOTION_HINTS) for p in parts
        ):
            return True
    return text in EMOTION_HINTS


def _looks_like_character(name: str) -> bool:
    text = name.strip()
    if not text or _is_emotion_bracket(text):
        return False
    if text.casefold() in SKIP_COLON_NAMES:
        return False
    # URLs / times
    if re.search(r"https?|www\.", text, re.IGNORECASE):
        return False
    words = text.split()
    if len(words) > 4:
        return False
    return True


def _accepted_period_names(raw_lines: List[str]) -> set:
    """Period-cues are accepted only for names seen ≥2 times or also used with a colon.

    A one-off «Москва. Утро.» must not become a character.
    """
    period_counts = {}
    colon_names = set()
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped:
            continue
        col = CHAR_COLON_RE.match(stripped)
        if col and _looks_like_character(col.group("name")):
            colon_names.add(col.group("name").strip())
        per = CHAR_PERIOD_RE.match(stripped)
        if per and _looks_like_character(per.group("name")):
            name = per.group("name").strip()
            period_counts[name] = period_counts.get(name, 0) + 1
    accepted = {name for name, count in period_counts.items() if count >= 2}
    accepted.update(colon_names)
    return accepted


def parse_text(text: str, fmt: str = "txt") -> ParsedScript:
    fmt = (fmt or "txt").lower().lstrip(".")
    if fmt in {"json"}:
        return parse_json_script(text)
    if fmt in {"srt"}:
        return parse_srt(text)
    if fmt in {"md", "markdown"}:
        return parse_plain(text)
    return parse_plain(text)


def parse_bytes(data: bytes, filename: str = "", fmt: Optional[str] = None) -> ParsedScript:
    name = filename or ""
    suffix = Path(name).suffix.lower().lstrip(".")
    kind = (fmt or suffix or "txt").lower()
    if kind in {"docx"}:
        return parse_docx(data)
    text = _decode(data)
    return parse_text(text, fmt=kind)


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_plain(text: str) -> ParsedScript:
    script = ParsedScript()
    current_act: Optional[str] = None
    scene: Optional[ParsedScene] = None

    def ensure_scene() -> ParsedScene:
        nonlocal scene
        if scene is None:
            scene = ParsedScene(title="Сцена 1", order=len(script.scenes), act_title=current_act)
            script.scenes.append(scene)
            if not script.acts and len(script.scenes) == 1:
                implicit.append(scene)
        return scene

    implicit: List[ParsedScene] = []  # preamble scene created before any heading
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pending_dialog_name: Optional[str] = None
    period_names = _accepted_period_names(raw_lines)

    for raw in raw_lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            pending_dialog_name = None
            continue
        # Markdown horizontal rule
        if re.match(r"^[-*_]{3,}$", stripped):
            continue

        act_m = ACT_RE.match(stripped)
        if act_m:
            title_bits = [act_m.group(1).strip().title(), act_m.group(2).strip()]
            rest = (act_m.group(3) or "").strip(" .—–-")
            if rest:
                title_bits.append(rest)
            title = " ".join(title_bits)
            current_act = title
            script.acts.append(ParsedAct(title=title, order=len(script.acts), heading_raw=stripped))
            scene = None
            pending_dialog_name = None
            continue

        sc_m = SCENE_RE.match(stripped)
        if sc_m:
            title_bits = [sc_m.group(1).strip().title(), sc_m.group(2).strip()]
            rest = (sc_m.group(3) or "").strip(" .—–-")
            if rest:
                title_bits.append(rest)
            title = " ".join(title_bits)
            scene = ParsedScene(
                title=title, order=len(script.scenes), heading_raw=stripped, act_title=current_act
            )
            script.scenes.append(scene)
            pending_dialog_name = None
            continue

        # Markdown heading that is not act/scene → treat as scene title
        md_h = re.match(r"^(#{1,3})\s+(.+)$", stripped)
        if md_h:
            title = md_h.group(2).strip()
            scene = ParsedScene(
                title=title, order=len(script.scenes), heading_raw=stripped, act_title=current_act
            )
            script.scenes.append(scene)
            pending_dialog_name = None
            continue

        br = BRACKET_CHAR_RE.match(stripped)
        if br and _looks_like_character(br.group("name")):
            sc = ensure_scene()
            name = br.group("name").strip()
            text_part = (br.group("text") or "").strip()
            sc.lines.append(ParsedLine(
                character=name, original_text=text_part or stripped,
                line_type="dialogue", order=len(sc.lines),
            ))
            pending_dialog_name = name
            continue

        # Emotion bracket at start should stay as part of the line text
        col = CHAR_COLON_RE.match(stripped)
        if col and _looks_like_character(col.group("name")):
            sc = ensure_scene()
            name = col.group("name").strip()
            text_part = (col.group("text") or "").strip()
            sc.lines.append(ParsedLine(
                character=name, original_text=text_part,
                line_type="dialogue", order=len(sc.lines),
                remark=(col.group("remark") or "").strip() or None,
            ))
            pending_dialog_name = name
            continue

        per = CHAR_PERIOD_RE.match(stripped)
        if per and _looks_like_character(per.group("name")):
            name = per.group("name").strip()
            if name in period_names:
                sc = ensure_scene()
                text_part = (per.group("text") or "").strip()
                sc.lines.append(ParsedLine(
                    character=name, original_text=text_part,
                    line_type="dialogue", order=len(sc.lines),
                    remark=(per.group("remark") or "").strip() or None,
                ))
                pending_dialog_name = name
                continue

        st = STAGE_LINE_RE.match(stripped)
        if st:
            sc = ensure_scene()
            body = (st.group("paren") or st.group("ital") or stripped).strip()
            sc.lines.append(ParsedLine(
                character=None, original_text=body,
                line_type="stage_direction", order=len(sc.lines),
            ))
            pending_dialog_name = None
            continue

        # Continuation of a dialog block (indented or after a character cue)
        sc = ensure_scene()
        if pending_dialog_name and (raw.startswith("  ") or raw.startswith("\t")):
            prev = sc.lines[-1]
            prev.original_text = (prev.original_text + "\n" + stripped).strip()
            continue
        # Unattributed unindented line (often a narrative stage direction in plays).
        # Do not inherit the previous speaker — «Входит Епиходов…» is not Лопахин.
        sc.lines.append(ParsedLine(
            character=None, original_text=stripped,
            line_type="dialogue",
            order=len(sc.lines),
        ))
        pending_dialog_name = None

    # A preamble before the first act/scene heading (title «ДО УТРА», list of
    # characters) is not a scene of its own: fold it into the first real scene.
    # Unattributed text there is the title -> "heading", never spoken.
    if implicit and len(script.scenes) > 1 and script.scenes[0] is implicit[0]:
        pre = script.scenes.pop(0)
        for ln in pre.lines:
            if ln.line_type == "dialogue" and not ln.character:
                ln.line_type = "heading"
        first = script.scenes[0]
        first.lines = pre.lines + first.lines
        for i, ln in enumerate(first.lines):
            ln.order = i
        for i, sc in enumerate(script.scenes):
            sc.order = i

    # Collect character names
    seen = []
    for sc in script.scenes:
        for ln in sc.lines:
            if ln.character and ln.character not in seen:
                seen.append(ln.character)
    script.characters = seen
    if not script.scenes:
        script.warnings.append("no scenes or lines detected")
    if script.scenes and not script.characters:
        script.warnings.append(
            "ни одна строка не атрибутирована персонажу; проверьте формат реплик («Имя. текст» или «Имя: текст»)"
        )
    return script


def parse_json_script(text: str) -> ParsedScript:
    data = json.loads(text)
    script = ParsedScript()
    if isinstance(data, dict) and "scenes" not in data and "acts" not in data and "lines" in data:
        data = {"scenes": [{"title": data.get("title") or "Сцена 1", "lines": data["lines"]}]}
    acts = []
    scenes_spec: List[Dict[str, Any]] = []
    if isinstance(data, list):
        scenes_spec = data
    elif isinstance(data, dict):
        if data.get("acts"):
            for i, act in enumerate(data["acts"]):
                title = act.get("title") or ("Акт %s" % (i + 1))
                script.acts.append(ParsedAct(title=title, order=i, heading_raw=act.get("heading")))
                for sc in act.get("scenes") or []:
                    sc = dict(sc)
                    sc["_act_title"] = title
                    scenes_spec.append(sc)
        else:
            scenes_spec = list(data.get("scenes") or [])
    else:
        raise ValueError("JSON script must be an object or array")

    for i, sc in enumerate(scenes_spec):
        title = sc.get("title") or ("Сцена %s" % (i + 1))
        scene = ParsedScene(
            title=title,
            order=int(sc.get("order", i)),
            heading_raw=sc.get("heading") or sc.get("heading_raw"),
            act_title=sc.get("_act_title") or sc.get("act"),
        )
        for j, ln in enumerate(sc.get("lines") or []):
            if isinstance(ln, str):
                scene.lines.append(ParsedLine(character=None, original_text=ln, line_type="dialogue", order=j))
            else:
                typ = ln.get("type") or ln.get("line_type") or "dialogue"
                text_val = ln.get("text") or ln.get("original_text") or ln.get("marked_text") or ""
                scene.lines.append(ParsedLine(
                    character=ln.get("character") or ln.get("name"),
                    original_text=text_val,
                    line_type=typ,
                    order=int(ln.get("order", j)),
                ))
        script.scenes.append(scene)
    seen = []
    for sc in script.scenes:
        for ln in sc.lines:
            if ln.character and ln.character not in seen:
                seen.append(ln.character)
    script.characters = seen
    return script


def parse_srt(text: str) -> ParsedScript:
    script = ParsedScript()
    scene = ParsedScene(title="Сцена 1", order=0)
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip())
    order = 0
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip() != ""]
        if not lines:
            continue
        # skip index and timestamp
        body_lines = []
        for ln in lines:
            if re.match(r"^\d+$", ln.strip()):
                continue
            if re.search(r"\d{2}:\d{2}:\d{2}[.,]\d{1,3}\s*-->", ln):
                continue
            body_lines.append(ln.strip())
        if not body_lines:
            continue
        body = " ".join(body_lines)
        character = None
        col = CHAR_COLON_RE.match(body)
        if col and _looks_like_character(col.group("name")):
            character = col.group("name").strip()
            body = col.group("text").strip()
        else:
            br = BRACKET_CHAR_RE.match(body)
            if br and _looks_like_character(br.group("name")):
                character = br.group("name").strip()
                body = (br.group("text") or "").strip()
            else:
                per = CHAR_PERIOD_RE.match(body)
                if per and _looks_like_character(per.group("name")):
                    character = per.group("name").strip()
                    body = (per.group("text") or "").strip()
        scene.lines.append(ParsedLine(
            character=character, original_text=body, line_type="dialogue", order=order
        ))
        order += 1
    script.scenes.append(scene)
    script.characters = []
    for ln in scene.lines:
        if ln.character and ln.character not in script.characters:
            script.characters.append(ln.character)
    return script


def parse_docx(data: bytes) -> ParsedScript:
    try:
        import io
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("python-docx is required to import DOCX") from exc
    document = Document(io.BytesIO(data))
    paragraphs = [p.text for p in document.paragraphs]
    return parse_plain("\n".join(paragraphs))
