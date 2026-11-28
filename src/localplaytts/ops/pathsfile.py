"""Tolerant parser for D:\\models\\LOCALPLAYTTS_PATHS.txt (KEY=path lines)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

# Aliases accepted on the left-hand side, mapped to canonical env-style keys.
ALIASES = {
    "qwen_customvoice_path": "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
    "qwen_customvoice": "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
    "customvoice": "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
    "qwen_base_path": "LOCALPLAYTTS_QWEN_BASE",
    "qwen_base": "LOCALPLAYTTS_QWEN_BASE",
    "base": "LOCALPLAYTTS_QWEN_BASE",
    "qwen_voicedesign_path": "LOCALPLAYTTS_QWEN_VOICEDESIGN",
    "qwen_voicedesign": "LOCALPLAYTTS_QWEN_VOICEDESIGN",
    "voicedesign": "LOCALPLAYTTS_QWEN_VOICEDESIGN",
    "qwen_stress_lora_path": "LOCALPLAYTTS_STRESS_LORA",
    "stress_lora": "LOCALPLAYTTS_STRESS_LORA",
    "lora": "LOCALPLAYTTS_STRESS_LORA",
    "ruaccent_workdir": "LOCALPLAYTTS_RUACCENT_WORKDIR",
    "ruaccent": "LOCALPLAYTTS_RUACCENT_WORKDIR",
}

SECRET_HINTS = ("key", "token", "secret", "password", "authorization")

_LINE = re.compile(
    r"^\s*(?:export\s+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*[=:]\s*(?P<val>.*)$"
)


def canonical_key(raw: str) -> str:
    key = (raw or "").strip()
    lower = key.lower()
    if lower in ALIASES:
        return ALIASES[lower]
    if key.startswith("LOCALPLAYTTS_"):
        return key
    # Allow already-canonical keys written in mixed case.
    upper = key.upper()
    if upper.startswith("LOCALPLAYTTS_"):
        return upper
    return ALIASES.get(lower, key)


def is_secret_key(key: str) -> bool:
    low = (key or "").lower()
    return any(h in low for h in SECRET_HINTS)


def unescape_path(value: str) -> str:
    """Strip quotes and collapse JSON-escaped backslashes in a path value."""
    text = (value or "").strip()
    if not text:
        return ""
    if text.startswith("export "):
        text = text[7:].strip()
    # Inline comment only when preceded by a space (Windows paths have no ' #').
    if " #" in text:
        text = text.split(" #", 1)[0].rstrip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1]
    # Collapse escaped backslash pairs: F:\\GitHub -> F:\GitHub (repeat).
    prev = None
    while prev != text and "\\\\" in text:
        prev = text
        text = text.replace("\\\\", "\\")
    return text.strip()


def parse_paths_text(text: str) -> Tuple[Dict[str, str], List[str]]:
    """Parse KEY=path contents. Returns (mapping, warnings). Never raises on junk."""
    mapping: Dict[str, str] = {}
    warnings: List[str] = []
    if text and text[0] == "\ufeff":
        text = text[1:]
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        match = _LINE.match(raw)
        if not match:
            warnings.append("строка %s пропущена (ожидалось KEY=path)" % lineno)
            continue
        key = canonical_key(match.group("key"))
        value = unescape_path(match.group("val"))
        if not key:
            warnings.append("строка %s пропущена (пустой ключ)" % lineno)
            continue
        mapping[key] = value
    return mapping, warnings


def parse_paths_file(path: Path) -> Tuple[Dict[str, str], List[str]]:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1251")
    return parse_paths_text(text)


def iter_known_model_keys() -> Iterable[str]:
    return (
        "LOCALPLAYTTS_QWEN_CUSTOMVOICE",
        "LOCALPLAYTTS_QWEN_BASE",
        "LOCALPLAYTTS_QWEN_VOICEDESIGN",
        "LOCALPLAYTTS_STRESS_LORA",
        "LOCALPLAYTTS_RUACCENT_WORKDIR",
    )
