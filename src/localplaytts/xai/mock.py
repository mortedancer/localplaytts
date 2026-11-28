"""xAI transport factory and deterministic mock/replay handlers.

``LOCALPLAYTTS_XAI_TRANSPORT`` values:
- unset / ``http`` / ``live`` — real ``HttpxTransport`` (production default);
- ``mock`` — deterministic local handler, no network;
- ``replay`` — recorded fixture at ``LOCALPLAYTTS_XAI_REPLAY_PATH``;
- ``off`` — no transport (confirm records status=error).

Mock and replay never perform a network call and never log the API key.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from localplaytts.xai.transport import MockTransport, Transport


_VOWELS = "АЕЁИОУЫЭЮЯаеёиоуыэюяAEIOUYaeiouy"


def _add_first_stress(text: str) -> str:
    if "\u0301" in text:
        return text
    for i, ch in enumerate(text):
        if ch in _VOWELS:
            return text[: i + 1] + "\u0301" + text[i + 1 :]
    return text


def _parse_user_lines(user: str) -> List[Dict[str, Any]]:
    text = (user or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("lines"), list):
        return [ln for ln in payload["lines"] if isinstance(ln, dict)]
    if isinstance(payload, list):
        return [ln for ln in payload if isinstance(ln, dict)]
    lines: List[Dict[str, Any]] = []
    for raw in text.splitlines():
        row = raw.strip()
        if not row:
            continue
        if "\t" in row:
            lid, rest = row.split("\t", 1)
            lines.append({"id": lid.strip(), "original_text": rest, "marked_text": rest})
        else:
            lines.append({"id": "", "original_text": row, "marked_text": row})
    return lines


def _is_sparse(marked: str, original: str) -> bool:
    marked = marked or ""
    original = original or ""
    if not marked or marked.strip() == original.strip():
        return True
    has_tag = bool(re.search(r"\[[^\]]+\]|instruct:|<break", marked, re.I))
    has_stress = "\u0301" in marked or "+" in marked
    return not (has_tag and has_stress)


def deterministic_markup_handler(url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> Dict[str, Any]:
    """Produce a stable, valid JSON markup response from the user payload."""
    messages = json_body.get("messages") or []
    user = ""
    system = ""
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "system":
            system = str(msg.get("content") or "")
        elif msg.get("role") == "user":
            user = str(msg.get("content") or "")
    lines = _parse_user_lines(user)
    want_split = "propose splits" in system.lower() or "splits:" in system
    max_chars = 400
    m = re.search(r"longer than (\d+) characters", system, re.I)
    if m:
        max_chars = int(m.group(1))
    out: List[Dict[str, Any]] = []
    for i, ln in enumerate(lines):
        lid = ln.get("id") or ln.get("line_id") or ""
        original = str(ln.get("original_text") or ln.get("text") or "")
        marked = str(ln.get("marked_text") or original)
        proposed = marked
        if _is_sparse(marked, original):
            tag = "[устало] " if i % 2 else "[спокойно] "
            if not re.search(r"\[[^\]]+\]", proposed):
                proposed = tag + proposed
            proposed = _add_first_stress(proposed)
        item: Dict[str, Any] = {
            "id": lid,
            "original_text": original,
            "marked_text": proposed,
        }
        if ln.get("character_id"):
            item["character_id"] = ln.get("character_id")
        if want_split and len(original) > max_chars:
            mid = original.rfind(" ", 0, max_chars)
            if mid < 1:
                mid = max_chars
            item["splits"] = [
                {"offset": 0, "text": proposed[: mid + (len(proposed) - len(original))] if False else proposed[:mid].rstrip()},
                {"offset": mid, "text": original[mid:].lstrip()},
            ]
            # Keep first chunk's marked text as the supplemented prefix.
            item["splits"][0]["text"] = proposed[: mid + (len(proposed) - len(original))] if len(proposed) >= mid else proposed
            item["splits"][0]["text"] = item["splits"][0]["text"].rstrip()
        out.append(item)
    body = json.dumps({"lines": out}, ensure_ascii=False)
    return {
        "id": "mock",
        "choices": [{"message": {"role": "assistant", "content": body}}],
        "usage": {"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120},
    }


def _line_ids_from_request(json_body: Dict[str, Any]) -> List[str]:
    messages = (json_body or {}).get("messages") or []
    user = ""
    for message in messages:
        if isinstance(message, dict) and message.get("role") == "user":
            user = message.get("content") or ""
    return [ln.get("id") or ln.get("line_id") for ln in _parse_user_lines(user) if ln.get("id") or ln.get("line_id")]


def _remap_response_line_ids(response: Dict[str, Any], json_body: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a recorded xAI response and rewrite line ids to match the current request.

    Live fixtures keep the ids from the original project; a new import mints new ids.
    Mapping is by order. The key is never present in these fixtures.
    """
    resp = json.loads(json.dumps(response))
    req_ids = _line_ids_from_request(json_body)
    if not req_ids:
        return resp
    try:
        choice = resp["choices"][0]["message"]
        content = choice.get("content")
        parsed = json.loads(content) if isinstance(content, str) else content
        lines = parsed.get("lines") if isinstance(parsed, dict) else parsed
        if not isinstance(lines, list):
            return resp
        for i, item in enumerate(lines):
            if isinstance(item, dict) and i < len(req_ids):
                item["id"] = req_ids[i]
        if isinstance(content, str):
            choice["content"] = json.dumps(parsed, ensure_ascii=False)
        else:
            choice["content"] = parsed
    except (KeyError, IndexError, TypeError, ValueError):
        return resp
    return resp


def _response_line_count(response: Dict[str, Any]) -> Optional[int]:
    try:
        content = response["choices"][0]["message"]["content"]
        parsed = json.loads(content) if isinstance(content, str) else content
        lines = parsed.get("lines") if isinstance(parsed, dict) else parsed
        if isinstance(lines, list):
            return len(lines)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return None


def _replay_payload(raw: Any, json_body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    source = None
    if "response" in raw and isinstance(raw.get("response"), dict) and "choices" in raw["response"]:
        source = raw["response"]
    elif "choices" in raw:
        source = raw
    if source is None:
        return None
    req_ids = _line_ids_from_request(json_body)
    fixture_n = _response_line_count(source)
    # A recorded live response is only reused when the request has the same
    # number of lines; otherwise fall back to the deterministic mock so a
    # shared e2e server can serve both the 20-line fixture and shorter texts.
    if fixture_n is not None and len(req_ids) != fixture_n:
        return None
    return _remap_response_line_ids(source, json_body)


def _replay_handler(path: Path):
    raw = json.loads(path.read_text(encoding="utf-8"))

    def handler(url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> Dict[str, Any]:
        payload = _replay_payload(raw, json_body)
        if payload is not None:
            return payload
        if isinstance(raw, list):
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                needle = entry.get("match")
                if needle and needle not in json.dumps(json_body, ensure_ascii=False):
                    continue
                inner = entry.get("response") or entry
                remapped = _replay_payload(inner, json_body)
                return remapped if remapped is not None else json.loads(json.dumps(inner))
        return deterministic_markup_handler(url, headers, json_body)

    return handler


def transport_from_env() -> Optional[Transport]:
    """Build the xAI transport from ``LOCALPLAYTTS_XAI_TRANSPORT``.

    Default (unset, ``http``, ``live``) is a real HTTP client so the production
    app no longer raises ``RuntimeError`` on every confirm. Tests must pass an
    explicit transport or set the flag to ``mock`` / ``replay`` / ``off``.
    Replay never opens a network client; a missing fixture file falls back to
    the deterministic mock.
    """
    flag = (os.environ.get("LOCALPLAYTTS_XAI_TRANSPORT") or "http").strip().lower()
    if flag in {"off", "none", "disabled"}:
        return None
    if flag in {"mock", "replay"}:
        raw_path = (os.environ.get("LOCALPLAYTTS_XAI_REPLAY_PATH") or "").strip()
        if raw_path:
            path = Path(raw_path)
            if path.is_file():
                # Replay when the request matches the fixture; otherwise the
                # deterministic mock. Never opens a network client.
                return MockTransport(_replay_handler(path))
        return MockTransport(deterministic_markup_handler)
    # Production default: real HTTP client. Do not construct this under tests
    # unless the caller asked for http/live explicitly.
    import httpx
    from localplaytts.xai.transport import HttpxTransport
    # pc-run-fixes-9: no short timeout (incident 28.11: a paid 950-line answer lost after 120 s).
    # Every call passes its own httpx.Timeout (submit/poll read 600 s, SSE 900 s between chunks);
    # LOCALPLAYTTS_XAI_TIMEOUT can only raise the client default, never below 600 s.
    from localplaytts.xai.transport import SUBMIT_TIMEOUTS
    read = max(600.0, float(os.environ.get("LOCALPLAYTTS_XAI_TIMEOUT") or 600))
    return HttpxTransport(httpx.Client(timeout=httpx.Timeout(connect=SUBMIT_TIMEOUTS["connect"], read=read,
                                                             write=SUBMIT_TIMEOUTS["write"], pool=SUBMIT_TIMEOUTS["pool"])))
