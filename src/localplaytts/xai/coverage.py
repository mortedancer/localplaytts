"""Markup coverage of an xAI answer (pc-run-fixes #5).

Live PC run: «Полная» авторазметка changed 6 of 20 lines — 2 emotions, 0 stress
marks, 0 ё. This module measures, per dialogue line of the proposed diff, which
markup features are present, so a sparse answer is visible (warning) and can
trigger a second «дорасширение» pass.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

ACUTE = "\u0301"
_EMOTION_RE = re.compile(r"\[[^\]:\n]{1,40}\]")
_PAUSE_RE = re.compile(r"<\s*break\s*:[^>]*>", re.IGNORECASE)
_VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")
_WORD_RE = re.compile(r"[А-Яа-яЁё\u0301]+")

FEATURES = ("stress", "yo", "emotion", "pause")
# Defaults; overridable via settings xai_full_min_<feature>_pct (0..1).
# pc-run-fixes-2 #5: pauses and ё got thresholds too (PC run: 0 new <break>, pauses 10%,
# ё 25%). Both are measured over the lines that NEED them (see line_features), so a
# one-word reply without a dramatic pause or a ё-word is never counted against the answer.
DEFAULT_THRESHOLDS = {"stress": 0.8, "emotion": 0.5, "pause": 0.6, "yo": 0.9}

# Unambiguous words that must be written with ё (е-form, lowercase). Ambiguous pairs
# (все/всё, узнает/узнаёт, слезы/слёзы) are deliberately absent.
YO_WORDS = frozenset("""
еще ее нее нем-то черт черта чертов чертовски пришел ушел нашел вошел пошел шел зашел
вышел дошел подошел прошел перешел придет пойдет пойдем пойдемте идет идешь идем начнет
начнешь поймешь поймет принесешь принесет живет живешь ждет ждешь зовет берет берешь
несет ведет везет поет пьет врет плывет темный темная темное черный черная черное желтый
легкий легкая тяжелый тяжелая веселый веселая зеленый теплый теплая счет лед мед елка
прическа прическу прическе самолет полет подает отдает дает даешь встает встаешь устает
уплывет найдет найдешь взойдет сочтет ребенок ребенка ребенку ребенком
""".split())
_YO_PHRASES = (re.compile(r"(?<![а-яё])все\s+равно(?![а-яё])"),)
# A pause point INSIDE the line (an ellipsis at the very end needs no <break>).
_PAUSE_CUE_RE = re.compile(r"(\.\.\.|…)\s*[^\s.…]|\s[—–-]\s+\S|[.!?][»\"]?\s+\S")
_TAG_RE = re.compile(r"<[^>]*>|\[[^\]]*\]")


def _syllables(word: str) -> int:
    return sum(1 for ch in word if ch in _VOWELS)


def _plain(text: str) -> str:
    return _TAG_RE.sub(" ", (text or "").replace(ACUTE, ""))


def missing_yo_words(text: str) -> List[str]:
    """Words of the line that must have ё but are written with е."""
    plain = _plain(text).lower()
    out = [w for w in re.findall(r"[а-яё-]+", plain) if w.strip("-") in YO_WORDS]
    for rx in _YO_PHRASES:
        out.extend(m.group(0) for m in rx.finditer(plain))
    return out


def unstressed_words(text: str) -> List[str]:
    """Words of 2+ syllables with neither an acute nor ё (the expand pass must stress them)."""
    words = _WORD_RE.findall(_TAG_RE.sub(" ", text or ""))
    return [w for w in words if _syllables(w.replace(ACUTE, "")) >= 2
            and ACUTE not in w and "ё" not in w and "Ё" not in w]


def line_features(text: str) -> Dict[str, bool]:
    text = text or ""
    words = _WORD_RE.findall(_TAG_RE.sub(" ", text))
    multi = [w for w in words if _syllables(w.replace(ACUTE, "")) >= 2]
    stressed = [w for w in multi if ACUTE in w or "ё" in w or "Ё" in w]
    plain = _plain(text)
    has_yo = "ё" in text or "Ё" in text
    yo_missing = bool(missing_yo_words(text))
    has_pause = bool(_PAUSE_RE.search(text))
    return {
        # pc-run-fixes-2 #5: «Без десяти час» — every 2+ syllable word must carry stress;
        # a long line may miss one word in ten.
        "stress": bool(multi) and len(stressed) >= len(multi) - len(multi) // 10,
        "yo": has_yo and not yo_missing if (has_yo or yo_missing) else False,
        "emotion": bool(_EMOTION_RE.search(text)),
        "pause": has_pause,
        "has_multisyllable": bool(multi),
        # The line needs ё (it has one, or a ё-word is written with е).
        "yo_needed": has_yo or yo_missing,
        # The line has a natural pause point: ellipsis, dash, or two+ sentences.
        "pause_needed": has_pause or bool(_PAUSE_CUE_RE.search(plain.strip())),
    }


def missing_features(text: str) -> Dict[str, Any]:
    """What the line still lacks — sent to «Дорасширение» as an explicit to-do."""
    f = line_features(text)
    missing = []
    if f["has_multisyllable"] and not f["stress"]:
        missing.append("stress")
    if f["yo_needed"] and not f["yo"]:
        missing.append("yo")
    if not f["emotion"]:
        missing.append("emotion")
    if f["pause_needed"] and not f["pause"]:
        missing.append("pause")
    out: Dict[str, Any] = {"missing": missing}
    if "stress" in missing:
        out["unstressed_words"] = unstressed_words(text)[:30]
    if "yo" in missing:
        out["yo_words"] = missing_yo_words(text)
    return out


def coverage_of_diff(diff: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Share of dialogue lines with each feature, over the proposed texts.

    stress is measured over lines with a 2+ syllable word, yo over lines that need ё,
    pause over lines with a natural pause point, emotion over all dialogue lines.
    A line is «sparse» (goes to «Дорасширение») when it misses any feature it needs.
    """
    total = 0
    bases = {f: 0 for f in FEATURES}
    counts = {f: 0 for f in FEATURES}
    sparse: List[str] = []
    for item in diff or []:
        if item.get("rejected"):
            continue
        kind = item.get("proposed_line_type") or "dialogue"
        text = item.get("proposed") or ""
        if kind != "dialogue" or not text.strip():
            continue
        total += 1
        feats = line_features(text)
        need = {
            "stress": feats["has_multisyllable"],
            "yo": feats["yo_needed"],
            "emotion": True,
            "pause": feats["pause_needed"],
        }
        lacking = False
        for f in FEATURES:
            if not need[f]:
                continue
            bases[f] += 1
            if feats[f]:
                counts[f] += 1
            else:
                lacking = True
        if lacking and item.get("line_id"):
            sparse.append(item["line_id"])
    pct = {}
    for f in FEATURES:
        # Nothing needs the feature -> fully covered (no false «ё 0%» alarms).
        pct[f] = round(counts[f] / bases[f], 3) if bases[f] else (1.0 if total else 0.0)
    return {"lines": total, "counts": counts, "bases": bases, "pct": pct, "sparse_line_ids": sparse}


def thresholds(settings: Optional[Dict[str, Any]]) -> Dict[str, float]:
    out = dict(DEFAULT_THRESHOLDS)
    for f in FEATURES:
        raw = (settings or {}).get("xai_full_min_%s_pct" % f)
        if raw is not None:
            try:
                out[f] = float(raw)
            except (TypeError, ValueError):
                pass
    return out


LABELS_RU = {"stress": "ударения", "yo": "ё", "emotion": "эмоции", "pause": "паузы"}


def coverage_warning(cov: Dict[str, Any], limits: Dict[str, float]) -> Optional[str]:
    if not cov.get("lines"):
        return None
    low = [f for f, lim in limits.items() if cov["pct"].get(f, 0.0) < lim]
    if not low:
        return None
    parts = ["%s %d%%" % (LABELS_RU[f], round(100 * cov["pct"].get(f, 0.0))) for f in FEATURES]
    return (
        "Разметка неполная: %s реплик. Ниже порога: %s. "
        "Запустите «Дорасширение» для слабых строк или примите как есть."
        % (", ".join(parts), ", ".join(LABELS_RU[f] for f in low))
    )
