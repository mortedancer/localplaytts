"""Pure helpers for queue/TTS text prep.

Used to (a) skip lines with nothing to pronounce and (b) strip stress marks
in modes that have no stress model (CustomVoice / VoiceDesign, or clone
without a LoRA path). Stress LoRA keeps combining acute and ``+`` markup.
"""
from __future__ import annotations

import re
from typing import Optional

# Combining acute used by the community stress LoRA (U+0301 after the vowel).
ACUTE = "\u0301"
# RUAccent / app markup: "+" immediately before the stressed vowel: зам+ок
_VOWELS = "АаЕеЁёИиОоУуЫыЭэЮюЯяAEIOUYaeiouy"
PLUS_STRESS_RE = re.compile(r"\+([" + _VOWELS + r"])")

# Character cue at the start of a play line: «Лопахин.», «Дуня́ша:»,
# «Ермолай Алексеич (прислушивается).»
_NAME_CHAR = r"[A-Za-zА-Яа-яЁё" + ACUTE + r"\-]"
# Patronymic / second part of a two-word cue («Ермолай Алексеич»).
# Avoid treating a capitalised sentence («Это Дуняша.») as a name cue.
_PATRONYMIC = (
    r"[A-ZА-ЯЁ]" + _NAME_CHAR + r"*(?:вич|вна|ична|ич|овна|евна|ыч|инична)"
)
NAME_PREFIX_RE = re.compile(
    r"^\s*"
    r"(?:[A-ZА-ЯЁ]" + _NAME_CHAR + r"{1,40}"
    r"(?:[ \-]" + _PATRONYMIC + r")?)"
    r"(?:\s*\([^)]{0,80}\))?"
    r"\s*[.:]\s*"
)

# Tags the markup parser may leave behind, including long [stage_direction: …].
STAGE_TAG_RE = re.compile(r"\[stage[_\s\-]?direction:[^\]]*\]", re.IGNORECASE)
BRACKET_TAG_RE = re.compile(r"\[[^\]\n]*\]")
ANGLE_TAG_RE = re.compile(r"<[^>]{0,80}>")
INSTRUCT_RE = re.compile(r"instruct\s*:\s*[«\"'].*?[»\"']", re.IGNORECASE)
NOTE_RE = re.compile(r"//\s*note\s*:.*$", re.IGNORECASE | re.MULTILINE)
PAREN_RE = re.compile(r"\([^)]{0,200}\)")
# Letters or digits — something a voice can actually say.
SPEECH_CHAR_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]")

# Line types that are never sent to TTS.
NONSPEECH_LINE_TYPES = frozenset({
    "heading", "stage", "stage_direction", "pause", "note", "scene",
})

_MODE_ALIASES = {
    "custom": "custom_voice",
    "customvoice": "custom_voice",
    "custom_voice": "custom_voice",
    "base": "clone",
    "base_clone": "clone",
    "clone": "clone",
    "voice_clone": "clone",
    "voiceclone": "clone",
    "design": "voice_design",
    "voicedesign": "voice_design",
    "voice_design": "voice_design",
    "voice_description": "voice_design",
}


def normalize_voice_mode(mode: Optional[str]) -> str:
    key = (mode or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key in _MODE_ALIASES:
        return _MODE_ALIASES[key]
    if "clone" in key or key == "base":
        return "clone"
    if "design" in key:
        return "voice_design"
    if "custom" in key:
        return "custom_voice"
    return key or "custom_voice"


def lora_is_configured(lora_path: Optional[str]) -> bool:
    return bool((lora_path or "").strip())


def keep_stress_marks(mode: Optional[str], lora_path: Optional[str]) -> bool:
    """Keep U+0301 and ``+`` stress markup only when a stress LoRA will apply.

    Qwen merges the stress LoRA in Base-clone mode when a local path is set.
    CustomVoice and VoiceDesign have no stress model; clone without a LoRA
    path likewise does not. Keyed on ``mode`` and ``lora_path`` only.
    """
    if not lora_is_configured(lora_path):
        return False
    return normalize_voice_mode(mode) == "clone"


def strip_stress_marks(text: str) -> str:
    """Remove combining acute (U+0301) and the app's ``+`` vowel markup."""
    if not text:
        return text
    text = text.replace(ACUTE, "")
    return PLUS_STRESS_RE.sub(r"\1", text)


def prepare_tts_text(text: str, *, mode: Optional[str], lora_path: Optional[str]) -> str:
    """Text actually sent to the model, after the stress-mode rule."""
    if keep_stress_marks(mode, lora_path):
        return text
    return strip_stress_marks(text)


def _strip_name_prefix(s: str) -> str:
    """Drop a leading «Имя.» / «Имя:» cue only when spoken text follows it.

    A lone «Есть.» or «Первая.» must stay speakable: after import the character
    name is already stored separately and the line text is just the reply.
    """
    match = NAME_PREFIX_RE.match(s)
    if not match:
        return s
    rest = s[match.end():]
    if SPEECH_CHAR_RE.search(rest):
        return rest
    return s


def _normalize_name(value: Optional[str]) -> str:
    text = strip_stress_marks(value or "")
    text = re.sub(r"^\s+|[\s.:]+$", "", text)
    return text.casefold()


def pronounceable_core(text: Optional[str]) -> str:
    """Spoken remainder after markup, stage directions and a name cue are stripped."""
    s = text or ""
    s = STAGE_TAG_RE.sub(" ", s)
    s = BRACKET_TAG_RE.sub(" ", s)
    s = ANGLE_TAG_RE.sub(" ", s)
    s = INSTRUCT_RE.sub(" ", s)
    s = NOTE_RE.sub(" ", s)
    s = PAREN_RE.sub(" ", s)
    s = _strip_name_prefix(s)
    s = strip_stress_marks(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def is_speakable(
    text: Optional[str],
    line_type: Optional[str] = None,
    character_name: Optional[str] = None,
) -> bool:
    """True when the line has something a voice should pronounce.

    Empty lines, punctuation-only lines, name-only cues (the remainder equals
    the assigned character name), and lines that are only a stage direction
    (or a non-speech ``line_type``) return False.
    """
    kind = (line_type or "").strip().lower()
    if kind in NONSPEECH_LINE_TYPES:
        return False
    core = pronounceable_core(text)
    if not SPEECH_CHAR_RE.search(core):
        return False
    if character_name and _normalize_name(core) == _normalize_name(character_name):
        return False
    return True


def strip_spoken_remarks(text: str, character_names: Optional[list] = None) -> str:
    """ui-integration (live finding #10): text for TTS without stage directions or a name cue.

    Removes ``[stage_direction: …]`` tags and parenthesised remarks such as «(Вздыхает.)»,
    and a leading «Имя.» / «Имя (ремарка):» cue — the latter only when «Имя» is one of the
    project's character names, so a normal first word («Нет. Я не пойду») is never cut.
    App markup such as ``[пауза:0.5]`` or emotion tags is kept for ``plan_tts``.
    """
    if not text:
        return text
    s = STAGE_TAG_RE.sub(" ", text)
    s = PAREN_RE.sub(" ", s)
    names = [n for n in (character_names or []) if n and n.strip()]
    if names:
        alts = "|".join(sorted((re.escape(strip_stress_marks(n).strip()) for n in names), key=len, reverse=True))
        cue = re.compile(
            r"^((?:\s*\[[^\]\n]*\])*)\s*(?:" + alts + r")\s*[.:]\s*",
            re.IGNORECASE,
        )
        plain = strip_stress_marks(s)
        m = cue.match(plain)
        if m and SPEECH_CHAR_RE.search(plain[m.end():]):
            # Map plain offsets back onto the original (stress marks are zero-width extras).
            def _orig(pos: int) -> int:
                consumed, i = 0, 0
                while i < len(s) and consumed < pos:
                    if s[i] != ACUTE:
                        consumed += 1
                    i += 1
                while i < len(s) and s[i] == ACUTE:
                    i += 1
                return i
            s = s[:_orig(m.end(1))] + " " + s[_orig(m.end()):]
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\s+([.,!?…;:])", r"\1", s)
    return s.strip()
