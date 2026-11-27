"""LocalPlayTTS markup -> Fish Audio Drama 3 text (runpod_fish backend).

Drama 3 is steered by the text itself (docs.fish.audio/features/text-to-speech/drama-3):
``[direction]`` before the words in any language, ``[sound]`` / ``[short pause]`` where they
happen, and paired word tags ``<whisper> <emphasis> <soft> <fast> <slow> <stress> <forceful>``.

Mapping (see docs/runpod_fish.md for the full table):

=====================================  ==============================================
our markup                             Drama 3
=====================================  ==============================================
``[устало]`` (emotion bracket)         ``[устало]`` verbatim
``[шёпотом]``                          ``[шёпотом]`` verbatim (a direction)
``<whisper>…</whisper>``               ``<whisper>…</whisper>``
``<emphasis>…</emphasis>``             ``<emphasis>…</emphasis>``
``instruct: «…»``                      leading ``[…]``
character / line default instruct      leading ``[…]`` when the line has no own leading [..]
``<rate:x>`` / line speed              x >= 1.15 -> ``<fast>…</fast>``, x <= 0.87 -> ``<slow>…</slow>``
``<break:Nms>``                        mode "tag": N <= 300 ``[short pause]``, <= 1000 ``[pause]``,
                                       else ``[long pause]``; mode "split": N >= split threshold ->
                                       separate request + exact local silence, shorter -> tag
``...`` / ``…``                        kept as text (the model voices it natively)
stress ``о́`` / RUAccent ``+о``          mode "strip" (default): removed; "keep": U+0301 kept
                                       (Drama 3 has no documented Russian stress syntax)
``// note: …``                         dropped
=====================================  ==============================================
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from localplaytts.markup.syntax import parse_markup, plus_to_acute
from localplaytts.tts.textprep import strip_stress_marks

FAST_AT = 1.15
SLOW_AT = 0.87
SHORT_PAUSE_MAX_MS = 300
PAUSE_MAX_MS = 1000
DEFAULT_SPLIT_MS = 700
BREAK_MODES = ("tag", "split")
STRESS_MODES = ("strip", "keep")
DRAMA_TAGS = ("whisper", "emphasis", "soft", "fast", "slow", "stress", "forceful")
ANGLE_RE = re.compile(r"</?[A-Za-z][^>]{0,40}>")
MERGE_RE = re.compile(r"</(\w+)>(\s*)<\1>")


def pause_tag(ms: int) -> str:
    if ms <= SHORT_PAUSE_MAX_MS:
        return "[short pause]"
    if ms <= PAUSE_MAX_MS:
        return "[pause]"
    return "[long pause]"


def _rate_tag(rate: Optional[float]) -> Optional[str]:
    if rate is None:
        return None
    try:
        value = float(rate)
    except (TypeError, ValueError):
        return None
    if value >= FAST_AT:
        return "fast"
    if value <= SLOW_AT:
        return "slow"
    return None


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([.,!?…;:])", r"\1", text)
    return text.strip()


def _spoken(text: str) -> str:
    s = re.sub(r"\[[^\]\n]*\]", " ", text)
    s = re.sub(r"<[^>]{0,40}>", " ", s)
    return _clean(strip_stress_marks(s))


def to_drama3(
    marked: str,
    *,
    default_instruct: Optional[str] = None,
    rate: Optional[float] = None,
    break_mode: str = "tag",
    stress_mode: str = "strip",
    split_ms: int = DEFAULT_SPLIT_MS,
) -> List[Dict[str, Any]]:
    """Pieces to synthesize: [{"text": <Drama 3 text>, "spoken": <plain>, "silence_after_ms": N}]."""
    if break_mode not in BREAK_MODES:
        break_mode = "tag"
    if stress_mode not in STRESS_MODES:
        stress_mode = "strip"
    doc = parse_markup(marked or "", ellipsis_break_ms=1)
    pieces: List[Dict[str, Any]] = []
    buf: List[str] = []
    stack: List[str] = []   # open <whisper>/<emphasis>; Drama 3 tags are not nested, the innermost wins
    rate_tag = _rate_tag(rate)  # doc.rate is the LAST <rate:..>; segments switch it in order

    def add_text(chunk: str) -> None:
        chunk = ANGLE_RE.sub(" ", chunk)  # stray/unknown <tags> are never sent to the model
        tag = stack[-1] if stack else rate_tag
        if tag and chunk.strip():
            lead = chunk[: len(chunk) - len(chunk.lstrip())]
            tail = chunk[len(chunk.rstrip()):]
            buf.append("%s<%s>%s</%s>%s" % (lead, tag, chunk.strip(), tag, tail))
        else:
            buf.append(chunk)

    def flush(silence_after_ms: int = 0) -> None:
        text = "".join(buf)
        text = MERGE_RE.sub(lambda m: m.group(2), text)   # </fast> <fast> -> " "
        text = _clean(text)
        buf.clear()
        spoken = _spoken(text)
        if spoken or silence_after_ms:
            pieces.append({"text": text, "spoken": spoken, "silence_after_ms": int(silence_after_ms)})

    for seg in doc.segments:
        kind = seg.kind
        if kind == "text":
            add_text(seg.text)
        elif kind == "emotion":
            buf.append("[%s]" % seg.value)
        elif kind in ("whisper", "emphasis"):
            if seg.value == "on":
                stack.append(kind)
            elif seg.value == "off":
                if kind in stack:
                    stack.remove(kind)
            else:  # [шёпотом] bracket label: keep it as a direction
                buf.append("[%s]" % seg.value)
        elif kind == "rate":
            rate_tag = _rate_tag(seg.rate)
        elif kind == "break":
            if seg.value == "ellipsis":
                add_text("…")
                continue
            ms = int(seg.ms or 0)
            if break_mode == "split" and ms >= split_ms:
                flush(silence_after_ms=ms)
            elif ms > 0:
                buf.append(" %s " % pause_tag(ms))
    flush(0)

    if not pieces:
        return []
    # Leading direction: instruct «…» from the line, else the character/line default
    # (only when the line does not already start with its own [direction]).
    lead = (doc.instruct or "").strip()
    first = pieces[0]["text"]
    if not lead and default_instruct and default_instruct.strip() and not first.startswith("["):
        lead = default_instruct.strip()
    if lead:
        pieces[0]["text"] = ("[%s] %s" % (lead.strip("[] ").rstrip("."), first)).strip()
    for p in pieces:
        if stress_mode == "keep":
            p["text"] = plus_to_acute(p["text"])
        else:
            p["text"] = strip_stress_marks(p["text"])
    return pieces
