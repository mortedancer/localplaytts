from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

# Combining acute used by the community stress LoRA (U+0301 after the vowel).
ACUTE = "\u0301"
# RUAccent puts "+" immediately before the stressed vowel: зам+ок
PLUS_STRESS_RE = re.compile(r"\+([АаЕеЁёИиОоУуЫыЭэЮюЯяAEIOUYaeiouy])")
# Already-stressed vowel (letter + combining acute)
ACUTE_STRESS_RE = re.compile(r"([АаЕеЁёИиОоУуЫыЭэЮюЯяAEIOUYaeiouy])\u0301")

BREAK_RE = re.compile(r"<break\s*:\s*(\d+)\s*(ms|s)?>", re.IGNORECASE)
RATE_RE = re.compile(r"<rate\s*:\s*([0-9]*\.?[0-9]+)\s*>", re.IGNORECASE)
EMPHASIS_OPEN_RE = re.compile(r"<emphasis>", re.IGNORECASE)
EMPHASIS_CLOSE_RE = re.compile(r"</emphasis>", re.IGNORECASE)
WHISPER_OPEN_RE = re.compile(r"<whisper>", re.IGNORECASE)
WHISPER_CLOSE_RE = re.compile(r"</whisper>", re.IGNORECASE)
INSTRUCT_RE = re.compile(r"instruct\s*:\s*[«\"'](.+?)[»\"']", re.IGNORECASE)
# Bare ellipsis (ASCII ... or typographic …) not already inside a tag
ELLIPSIS_RE = re.compile(r"\.{3}|…")
NOTE_RE = re.compile(r"//\s*note\s*:\s*(.*)$", re.IGNORECASE)
# Emotion / whisper brackets that are not character cues
BRACKET_RE = re.compile(r"\[([^\]\n]{1,80})\]")

WHISPER_LABELS = {"шёпотом", "шепотом", "whisper", "whispering"}

DEFAULT_ELLIPSIS_MS = 400


@dataclass
class Segment:
    kind: str
    text: str = ""
    ms: Optional[int] = None
    value: Optional[str] = None
    rate: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        data = {"kind": self.kind}
        if self.text:
            data["text"] = self.text
        if self.ms is not None:
            data["ms"] = self.ms
        if self.value is not None:
            data["value"] = self.value
        if self.rate is not None:
            data["rate"] = self.rate
        return data


@dataclass
class MarkupDocument:
    original: str
    marked: str
    segments: List[Segment] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    emotions: List[str] = field(default_factory=list)
    instruct: Optional[str] = None
    rate: Optional[float] = None
    whisper: bool = False
    emphasis: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original": self.original,
            "marked": self.marked,
            "segments": [s.to_dict() for s in self.segments],
            "notes": list(self.notes),
            "emotions": list(self.emotions),
            "instruct": self.instruct,
            "rate": self.rate,
            "whisper": self.whisper,
            "emphasis": self.emphasis,
        }


def plus_to_acute(text: str) -> str:
    """Convert RUAccent `зам+ок` to LoRA form `замо́к` (vowel + U+0301)."""
    return PLUS_STRESS_RE.sub(lambda m: m.group(1) + ACUTE, text)


def acute_to_plus(text: str) -> str:
    """Convert `замо́к` to RUAccent `зам+ок`."""
    return ACUTE_STRESS_RE.sub(lambda m: "+" + m.group(1), text)


def _break_ms(amount: str, unit: Optional[str]) -> int:
    value = int(amount)
    if unit and unit.lower() == "s":
        return value * 1000
    return value


def parse_markup(text: str, ellipsis_break_ms: int = DEFAULT_ELLIPSIS_MS) -> MarkupDocument:
    original = text or ""
    working = original
    notes: List[str] = []
    emotions: List[str] = []
    instruct: Optional[str] = None
    rate: Optional[float] = None
    whisper = False
    emphasis = False

    # Notes are not spoken: strip from the working copy, keep the comment.
    def _note_sub(match: re.Match) -> str:
        notes.append(match.group(1).strip())
        return ""

    working = NOTE_RE.sub(_note_sub, working)

    instruct_m = INSTRUCT_RE.search(working)
    if instruct_m:
        instruct = instruct_m.group(1).strip()
        working = working[: instruct_m.start()] + working[instruct_m.end() :]

    # Walk left-to-right collecting segments.
    token_re = re.compile(
        r"(?P<break><break\s*:\s*\d+\s*(?:ms|s)?>)|"
        r"(?P<rate><rate\s*:\s*[0-9]*\.?[0-9]+\s*>)|"
        r"(?P<emp_open><emphasis>)|(?P<emp_close></emphasis>)|"
        r"(?P<wh_open><whisper>)|(?P<wh_close></whisper>)|"
        r"(?P<ellipsis>\.{3}|…)|"
        r"(?P<bracket>\[[^\]\n]{1,80}\])",
        re.IGNORECASE,
    )

    segments: List[Segment] = []
    pos = 0
    in_emphasis = False
    in_whisper = False

    def push_text(chunk: str) -> None:
        if not chunk:
            return
        segments.append(Segment(kind="text", text=chunk, rate=rate))

    for match in token_re.finditer(working):
        push_text(working[pos:match.start()])
        pos = match.end()
        token = match.group(0)
        if match.group("break"):
            bm = BREAK_RE.match(token)
            ms = _break_ms(bm.group(1), bm.group(2)) if bm else 0
            segments.append(Segment(kind="break", ms=ms))
        elif match.group("rate"):
            rm = RATE_RE.match(token)
            rate = float(rm.group(1)) if rm else rate
            segments.append(Segment(kind="rate", rate=rate, value=str(rate)))
        elif match.group("emp_open"):
            in_emphasis = True
            emphasis = True
            segments.append(Segment(kind="emphasis", value="on"))
        elif match.group("emp_close"):
            in_emphasis = False
            segments.append(Segment(kind="emphasis", value="off"))
        elif match.group("wh_open"):
            in_whisper = True
            whisper = True
            segments.append(Segment(kind="whisper", value="on"))
        elif match.group("wh_close"):
            in_whisper = False
            segments.append(Segment(kind="whisper", value="off"))
        elif match.group("ellipsis"):
            segments.append(Segment(kind="break", ms=int(ellipsis_break_ms), value="ellipsis"))
        elif match.group("bracket"):
            inner = token[1:-1].strip()
            low = inner.casefold()
            if low in WHISPER_LABELS:
                whisper = True
                segments.append(Segment(kind="whisper", value=inner))
            else:
                emotions.append(inner)
                segments.append(Segment(kind="emotion", value=inner))
        else:
            push_text(token)
    push_text(working[pos:])

    # Drop empty text segments and trim leftover whitespace-only ones around tags,
    # but keep meaningful spaces.
    cleaned: List[Segment] = []
    for seg in segments:
        if seg.kind == "text" and seg.text == "":
            continue
        cleaned.append(seg)

    doc = MarkupDocument(
        original=original,
        marked=original,
        segments=cleaned,
        notes=notes,
        emotions=emotions,
        instruct=instruct,
        rate=rate,
        whisper=whisper,
        emphasis=emphasis,
    )
    return doc


def spoken_text(doc: MarkupDocument, stress: str = "acute") -> str:
    """Concatenate spoken text (no notes, no tags), with stress in the requested form."""
    parts: List[str] = []
    for seg in doc.segments:
        if seg.kind != "text":
            continue
        parts.append(seg.text)
    text = "".join(parts)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    if stress == "acute":
        return plus_to_acute(text)
    if stress == "plus":
        return acute_to_plus(text)
    return text


def compose_instruct(doc: MarkupDocument, default_instruct: Optional[str] = None) -> Optional[str]:
    bits: List[str] = []
    if default_instruct:
        bits.append(default_instruct.strip())
    if doc.emotions:
        bits.append(", ".join(doc.emotions))
    if doc.whisper:
        bits.append("шёпотом")
    if doc.emphasis:
        bits.append("с эмфазой")
    if doc.instruct:
        bits.append(doc.instruct)
    # Unique, stable order, skip empties
    seen = []
    for b in bits:
        b = b.strip()
        if b and b not in seen:
            seen.append(b)
    return "; ".join(seen) if seen else None


def plan_tts(
    text: str,
    ellipsis_break_ms: int = DEFAULT_ELLIPSIS_MS,
    default_instruct: Optional[str] = None,
    default_rate: Optional[float] = None,
) -> Dict[str, Any]:
    """Turn markup into a TTS request plan (LoRA-format stress, instruct, pauses, rate)."""
    doc = parse_markup(text, ellipsis_break_ms=ellipsis_break_ms)
    utterances: List[Dict[str, Any]] = []
    current_parts: List[str] = []
    current_rate = doc.rate if doc.rate is not None else default_rate

    def flush(silence_after_ms: int = 0) -> None:
        body = plus_to_acute("".join(current_parts))
        body = re.sub(r"\s{2,}", " ", body).strip()
        current_parts.clear()
        if not body and silence_after_ms <= 0:
            return
        utterances.append({
            "text": body,
            "text_plus": acute_to_plus(body) if body else "",
            "rate": current_rate,
            "silence_after_ms": int(silence_after_ms),
        })

    for seg in doc.segments:
        if seg.kind == "text":
            current_parts.append(seg.text)
        elif seg.kind == "rate":
            current_rate = seg.rate if seg.rate is not None else current_rate
        elif seg.kind == "break":
            flush(silence_after_ms=int(seg.ms or 0))
        else:
            continue
    flush(0)

    instruct = compose_instruct(doc, default_instruct=default_instruct)
    full_text = spoken_text(doc, stress="acute")
    return {
        "text": full_text,
        "text_plus": spoken_text(doc, stress="plus"),
        "instruct": instruct,
        "rate": doc.rate if doc.rate is not None else default_rate,
        "whisper": doc.whisper,
        "emotions": list(doc.emotions),
        "notes": list(doc.notes),
        "pauses": [
            {"index": i, "ms": u["silence_after_ms"]}
            for i, u in enumerate(utterances)
            if u["silence_after_ms"]
        ],
        "utterances": utterances,
        "ast": doc.to_dict(),
    }
