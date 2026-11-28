"""Normalize xAI markup into the app's spoken-text contract.

The live grok-4.3 run invented ``[emotion:]`` / ``[pause:]`` tags, left character
cues and parenthetical stage directions inside ``marked_text``, and once altered
a word («присовокупить» → «присвоокупить»). This module:

* strips the leading cue name and parenthesized directions into their fields;
* rewrites invented colon-tags into the app grammar (or drops them);
* checks that, after removing stress marks and normalizing ё→е, the spoken
  words still equal the original. A mismatch rejects the line with a warning.

The API key is never touched here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# Combining accents commonly used for stress, plus RUAccent's ``+`` marker.
_STRESS_RE = re.compile(r"[\u0300\u0301\u0302\u0308\u0341+]")

# Leading play cue: «Имя.» or «Имя (ремарка).» — name may already carry stress.
_CUE_RE = re.compile(
    r"^\s*(?P<name>[А-ЯЁA-Z][^\s.(]{0,60}?)"
    r"(?:\s*\((?P<remark>[^)]{0,80})\))?"
    r"\.\s+",
)

_TAG_BRACKET_RE = re.compile(r"\[([^\]\n]{1,200})\]")
_STAGE_DIR_TAG_RE = re.compile(
    r"\[\s*stage_direction\s*:\s*(.*?)\s*\]",
    re.IGNORECASE | re.DOTALL,
)
_BREAK_RE = re.compile(r"<\s*break\s*[:\s][^>]*>", re.IGNORECASE)
_RATE_RE = re.compile(r"<\s*rate\s*[:\s][^>]*>", re.IGNORECASE)
_XML_WRAP_RE = re.compile(
    r"</?\s*(?:emphasis|whisper|prosody|speak)[^>]*>",
    re.IGNORECASE,
)
_INSTRUCT_RE = re.compile(r"instruct\s*:\s*[«\"].*?[»\"]", re.IGNORECASE | re.DOTALL)
_PAREN_RE = re.compile(r"\([^)]{1,200}\)")

EMOTION_EN_RU = {
    "anxious": "тревожно",
    "nervous": "нервно",
    "excited": "взволнованно",
    "overwhelmed": "растерянно",
    "admonishing": "наставительно",
    "annoyed": "раздражённо",
    "melancholic": "меланхолично",
    "resigned": "смиренно",
    "clumsy": "неловко",
    "surprised": "удивлённо",
    "impatient": "нетерпеливо",
    "hurried": "торопливо",
    "shy": "застенчиво",
    "amused": "оживлённо",
    "confused": "растерянно",
    "alert": "настороженно",
    "anticipatory": "с предвкушением",
    "sad": "грустно",
    "angry": "сердито",
    "calm": "спокойно",
    "happy": "радостно",
    "fearful": "испуганно",
    "tender": "нежно",
    "ironic": "иронично",
    "warm": "тепло",
}

PAUSE_MS = {
    "short": 400,
    "medium": 700,
    "long": 1200,
    "короткая": 400,
    "средняя": 700,
    "длинная": 1200,
}

RATE_MAP = {
    "fast": 1.15,
    "быстро": 1.15,
    "slow": 0.85,
    "медленно": 0.85,
    "deliberate": 0.85,
    "медленнее": 0.85,
    "moderate": None,  # drop: default rate
    "normal": None,
    "обычный": None,
}


@dataclass
class SanitizedLine:
    marked_text: str
    character: Optional[str] = None
    line_type: str = "dialogue"
    stage_note: str = ""
    warnings: List[str] = field(default_factory=list)
    unknown_tags: List[str] = field(default_factory=list)
    text_changed: bool = False
    rejected: bool = False

    def to_entry_fields(self) -> Dict[str, Any]:
        return {
            "marked_text": self.marked_text,
            "character": self.character,
            "line_type": self.line_type,
            "stage_note": self.stage_note,
            "warnings": list(self.warnings),
            "unknown_tags": list(self.unknown_tags),
            "text_changed": self.text_changed,
            "rejected": self.rejected,
        }


def strip_stress(text: str) -> str:
    return _STRESS_RE.sub("", text or "")


def yo_to_ye(text: str) -> str:
    return (text or "").replace("ё", "е").replace("Ё", "Е")


def collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _ms_from_pause_value(value: str) -> Optional[int]:
    raw = (value or "").strip().lower().replace(" ", "")
    if raw in PAUSE_MS:
        return PAUSE_MS[raw]
    m = re.match(r"^(\d+(?:\.\d+)?)(ms|s|сек|мсек)?$", raw)
    if not m:
        return None
    amount = float(m.group(1))
    unit = m.group(2) or "s"
    if unit in {"s", "сек"}:
        return int(round(amount * 1000))
    return int(round(amount))


def _plain_identity(text: str) -> str:
    """Spoken wording without treating the first sentence as a character cue.

    ``Отстань. Надоел.`` must stay intact; only real leading cues are stripped
    by ``_split_cue``.
    """
    out = text or ""
    out, _ = extract_parentheticals(out)
    out, _, _ = _rewrite_invented_tags(out)
    out = strip_markup_tokens(out)
    from localplaytts.xai.protect import fold_latin_acutes
    out = yo_to_ye(strip_stress(fold_latin_acutes(out)))
    return collapse_ws(out)


def _name_key(value: Optional[str]) -> str:
    return collapse_ws(yo_to_ye(strip_stress(value or ""))).casefold()


def _words(text: str) -> List[str]:
    return [w.strip(".,!?…:;—-«»\"'").casefold() for w in (text or "").split() if w.strip(".,!?…:;—-«»\"'")]


def _original_directions(original_text: Optional[str]) -> List[str]:
    """Stage directions present in the original: parentheticals like «(Вздыхает.)»."""
    _, notes = extract_parentheticals(original_text or "")
    return [_name_key(n).rstrip(".") for n in notes if n]


def _allowed_names(character: Optional[str], known_names: Optional[List[str]]) -> set:
    allowed = {_name_key(n) for n in (known_names or []) if n}
    if character:
        allowed.add(_name_key(character))
    allowed.discard("")
    return allowed


def _own_names(
    character: Optional[str],
    known_names: Optional[List[str]],
    speaker_aliases: Optional[List[str]] = None,
) -> set:
    """Names that can be the line's OWN cue: the speaker and their aliases.

    pc-run-fixes-2 #2: another character's name at the start is usually a vocative
    («Кира. Ты в порядке?» said by Фёдор). Without a known speaker every known name
    counts (legacy behaviour).
    """
    if not character and not speaker_aliases:
        return _allowed_names(None, known_names)
    own = {_name_key(n) for n in (speaker_aliases or []) if n}
    if character:
        own.add(_name_key(character))
    own.discard("")
    return own


def strip_known_cue(
    original_text: Optional[str],
    character: Optional[str] = None,
    known_names: Optional[List[str]] = None,
    speaker_aliases: Optional[List[str]] = None,
    extra: Optional[List[str]] = None,
) -> str:
    """Original wording without a leading «Имя.» cue — only if Имя is the speaker's own
    name/alias (or in ``extra``). Another character's name is a vocative and stays."""
    text = original_text or ""
    match = _CUE_RE.match(text)
    if not match:
        return text
    allowed = _own_names(character, known_names, speaker_aliases) | {_name_key(n) for n in (extra or []) if n}
    if _name_key(match.group("name")) in allowed:
        return text[match.end():]
    return text


def _split_cue(
    text: str,
    *,
    character: Optional[str] = None,
    original_text: Optional[str] = None,
    known_names: Optional[List[str]] = None,
    speaker_aliases: Optional[List[str]] = None,
) -> Tuple[Optional[str], Optional[str], str]:
    """Return (character_name, cue_remark, remainder) if a *real* leading cue is present.

    pc-run-fixes #2: a short first phrase («Отстань. Надоел.») is spoken text, not a
    cue. A leading «X.» / «X (ремарка).» is a cue only if

    1. X is the line's character, an alias or another known character name; or
    2. X (or its «(ремарка)») is a stage direction present in the original
       («Вздыхает. Не могу.» for «(Вздыхает.) Не могу.»): returned as a remark; or
    3. the model *prepended* X: X is not one of the original's words and the
       remainder is the original wording (or X looks like a proper name absent
       from the original — the «Епиходов. … присвоокупить» case).

    The original's own first word never becomes an allowed name.
    """
    raw = text or ""
    match = _CUE_RE.match(raw)
    if not match:
        return None, None, raw
    name = collapse_ws(strip_stress(match.group("name") or ""))
    remark = collapse_ws(strip_stress(match.group("remark") or "")) or None
    rest = raw[match.end():]
    key = _name_key(name)
    own = _own_names(character, known_names, speaker_aliases)
    if key and key in own:
        # The speaker's own name/alias: a real cue.
        return name, remark, rest

    directions = _original_directions(original_text)
    if key and key.rstrip(".") in directions:
        # «Вздыхает. Не могу.» — the model unwrapped a stage direction.
        return None, name, rest

    orig_spoken = strip_known_cue(original_text, character, known_names, speaker_aliases)
    orig_words = _words(_plain_identity(orig_spoken))
    if key and key in orig_words:
        # The phrase is part of the original spoken text: never a cue. This is also
        # how a vocative is told apart (pc-run-fixes-2 #2): «Кира. Ты в порядке?» said
        # by Фёдор keeps «Кира» because the original starts with it.
        return None, None, raw
    if key and key in _allowed_names(None, known_names):
        # Another character's name that is NOT in the original: the model prepended a
        # cue (e.g. it named the wrong speaker) — drop it, the wording check follows.
        return name, remark, rest
    if remark and _name_key(remark).rstrip(".") in directions:
        return name, remark, rest
    rest_id = _plain_identity(rest)
    orig_id = _plain_identity(orig_spoken)
    if key and orig_id and rest_id and _words(rest_id) == _words(orig_id):
        return name, remark, rest
    # A prepended proper-name cue even when the model also altered a later word.
    if name and re.match(
        r"^[А-ЯЁA-Z][а-яёa-z\-]+(?:[ \-][А-ЯЁA-Z][а-яёa-z\-]+)?$",
        name,
    ):
        return name, remark, rest
    return None, None, raw


def _rewrite_invented_tags(text: str) -> Tuple[str, List[str], List[str]]:
    """Replace ``[emotion:]`` / ``[pause:]`` / ``[rate:]`` / ``[stage_direction:]``.

    Returns (rewritten_text, stage_notes, unknown_colon_tags).
    """
    notes: List[str] = []
    unknown: List[str] = []

    def stage_repl(match: re.Match) -> str:
        value = collapse_ws(strip_stress(match.group(1) or ""))
        if value:
            notes.append(value)
        return " "

    text = _STAGE_DIR_TAG_RE.sub(stage_repl, text or "")

    def repl(match: re.Match) -> str:
        inner = (match.group(1) or "").strip()
        if ":" not in inner:
            return match.group(0)
        kind, _, value = inner.partition(":")
        kind_l = kind.strip().lower()
        value = value.strip()
        if kind_l in {"emotion", "эмоция"}:
            mapped = EMOTION_EN_RU.get(value.lower(), value)
            return "[%s]" % mapped if mapped else ""
        if kind_l in {"pause", "пауза"}:
            ms = _ms_from_pause_value(value)
            return "<break:%sms>" % ms if ms else ""
        if kind_l in {"rate", "темп"}:
            key = value.lower()
            if key in RATE_MAP:
                rate = RATE_MAP[key]
                return "" if rate is None else "<rate:%s>" % rate
            try:
                return "<rate:%s>" % float(value.replace(",", "."))
            except ValueError:
                unknown.append(inner)
                return ""
        if kind_l in {"stage_direction", "ремарка", "stage", "direction"}:
            if value:
                notes.append(collapse_ws(strip_stress(value)))
            return ""
        unknown.append(inner)
        return ""

    return _TAG_BRACKET_RE.sub(repl, text or ""), notes, unknown


def extract_parentheticals(text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []

    def repl(match: re.Match) -> str:
        body = collapse_ws(strip_stress(match.group(0)[1:-1]))
        if body:
            notes.append(body)
        return " "

    return _PAREN_RE.sub(repl, text or ""), notes


def strip_markup_tokens(text: str) -> str:
    """Drop app markup so only spoken words remain."""
    out = _INSTRUCT_RE.sub(" ", text or "")
    out = _BREAK_RE.sub(" ", out)
    out = _RATE_RE.sub(" ", out)
    out = _XML_WRAP_RE.sub(" ", out)
    out = _TAG_BRACKET_RE.sub(" ", out)
    return out


def spoken_identity(text: str) -> str:
    """Canonical spoken wording for the change-detection check."""
    return _plain_identity(text)


def _word_diffs(original_id: str, proposed_id: str) -> List[str]:
    orig_words = original_id.split()
    prop_words = proposed_id.split()
    if orig_words == prop_words:
        return []
    from itertools import zip_longest
    diffs = []
    for a, b in zip_longest(orig_words, prop_words, fillvalue=""):
        if a != b and a and b:
            diffs.append("%s → %s" % (a, b))
        elif a and not b:
            diffs.append("удалено: %s" % a)
        elif b and not a:
            diffs.append("добавлено: %s" % b)
    return diffs


def normalize_line_type(raw: Optional[str], default: str = "dialogue") -> str:
    value = (raw or "").strip().lower()
    if value in {"stage", "stage_direction", "direction", "remark", "ремарка", "note"}:
        return "stage_direction"
    if value in {"pause", "пауза"}:
        return "pause"
    if value in {"dialogue", "speech", "dialog", "реплика"}:
        return "dialogue"
    return default


def sanitize_marked_line(
    marked_text: Optional[str],
    original_text: Optional[str] = None,
    character: Optional[str] = None,
    line_type: Optional[str] = None,
    stage_note: Optional[str] = None,
    known_names: Optional[List[str]] = None,
    speaker_aliases: Optional[List[str]] = None,
) -> SanitizedLine:
    """Return a cleaned line ready to put on the diff / accept path."""
    warnings: List[str] = []
    notes: List[str] = []
    if stage_note:
        notes.append(collapse_ws(strip_stress(stage_note)))

    raw = marked_text or ""
    cue_name, cue_remark, rest = _split_cue(
        raw, character=character, original_text=original_text, known_names=known_names,
        speaker_aliases=speaker_aliases,
    )
    if cue_remark:
        notes.append(cue_remark)

    rewritten, tag_notes, unknown = _rewrite_invented_tags(rest)
    notes.extend(tag_notes)

    spoken, paren_notes = extract_parentheticals(rewritten)
    notes.extend(paren_notes)
    from localplaytts.xai.protect import (
        is_non_speech, is_placeholder, rewrite_latin_acutes, speech_after_instruct,
        restore_non_speech_text,
    )
    spoken = rewrite_latin_acutes(spoken)
    spoken = collapse_ws(spoken)
    # pc-run-fixes-3 #5: wrong stress on frequent words («Это́» → «Э́то»), none on
    # one-syllable words. Letters are untouched, so the wording check below is unaffected.
    from localplaytts.xai.stress_fix import fix_stress

    spoken, stress_notes = fix_stress(spoken)

    resolved_character = (character or "").strip() or cue_name
    if resolved_character:
        resolved_character = collapse_ws(strip_stress(resolved_character))

    resolved_type = normalize_line_type(line_type, "dialogue")
    if not spoken and notes:
        resolved_type = "stage_direction"

    if unknown:
        warnings.append("неизвестные теги: %s" % ", ".join(unknown))
    freq_fixes = [n for n in stress_notes if len([c for c in n.split("→")[1] if c.lower() in "аеёиоуыэюя"]) > 1]
    if freq_fixes:
        warnings.append("исправлены ударения: %s" % ", ".join(freq_fixes[:8]))

    identity_new = _plain_identity(spoken)
    # Legacy imports kept the «Имя.» cue in original_text; drop it for comparison,
    # but only when it is a known name (never the first spoken word).
    identity_old = _plain_identity(strip_known_cue(
        original_text, character, known_names, speaker_aliases, extra=[cue_name] if cue_name else None,
    ))

    text_changed = bool(identity_old) and identity_new != identity_old
    # Non-speech / ЗВУК: keep the original cue on the line. Empty marked_text,
    # a placeholder, or a typo'd stage_note is not an applyable change.
    if is_non_speech(line_type, original_text) or is_non_speech(resolved_type, original_text) or is_placeholder(spoken):
        spoken = restore_non_speech_text(original_text, spoken, stage_note, line_type or resolved_type)
        if (line_type or "").lower() == "heading":
            resolved_type = "heading"
        elif is_non_speech(line_type, original_text):
            resolved_type = normalize_line_type(line_type, resolved_type)
        identity_new = _plain_identity(spoken)
        text_changed = False
    elif not identity_new:
        # Dialogue wiped (often after the model dropped instruct and the speech with it).
        speech = speech_after_instruct(original_text)
        if speech:
            spoken = rewrite_latin_acutes(speech)
            identity_new = _plain_identity(spoken)
            text_changed = False
    rejected = text_changed
    if text_changed:
        diffs = _word_diffs(identity_old, identity_new)
        detail = (", ".join(diffs[:6])) if diffs else "%s ≠ %s" % (identity_old, identity_new)
        warnings.append("слова изменены, строка отклонена: %s" % detail)

    return SanitizedLine(
        marked_text=spoken,
        character=resolved_character or None,
        line_type=resolved_type,
        stage_note="; ".join(n for n in notes if n),
        warnings=warnings,
        unknown_tags=unknown,
        text_changed=text_changed,
        rejected=rejected,
    )


# Shared contract appended to every xAI system prompt.
MARKUP_CONTRACT_PROMPT = """
Markup contract (mandatory):
- Input lines are either JSON {id, character, original_text, marked_text} or `id<TAB>text`. Return every line with the same `id` (required).
- Fields: id (required), character (name or null), line_type (`dialogue` | `stage` | `pause`), marked_text, optional stage_note.
- Non-speech lines (`line_type=stage`, headings, and any text with `ЗВУК:`) must be returned UNCHANGED: marked_text is the visible cue itself (the original wording). Do not empty them, do not typo them, and do not move the only copy into stage_note. Placeholders such as ⟦SFX:id⟧ must be returned as-is (the app restores the original).
- For dialogue, marked_text is spoken text: do NOT include the character name cue (`Имя.` / `Имя (ремарка).`). Parenthesized remarks in a dialogue line may be omitted. `instruct: «…»` comments may be dropped, but the speech that follows must remain.
- Allowed markup only, from the app grammar: `[эмоция по-русски]` (1–3 words, no colon), `instruct: «…»`, `<break:400ms>`, `<rate:0.9>`, `<emphasis>…</emphasis>`, `<whisper>…</whisper>`, stress as combining acute U+0301 after the vowel (за́мок).
- Forbidden: invented tags such as `[emotion: anxious]`, `[pause: short]`, `[rate: moderate]`, `[stage_direction: …]`. Never invent new tag syntax.
- Do not change words. You may add stress marks and restore ё. After removing U+0301 and normalizing ё→е the wording must equal the original spoken text. Do not typo, paraphrase, or replace words.
""".strip()
