"""Unusable xAI answers: degeneration detector, per-part token cap, localized failure texts.

Incident 2026-11-28 (ticket 2c411c8d…, part 15/36, request ff85077f…): xAI finished at once but the
model degenerated — after the first line, ``"splits": [`` followed by thousands of spaces, the JSON
never closed. Everything here is pure (no I/O) so it is easy to test.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional

from localplaytts.i18n import t as i18n_t

#: a run of this many whitespace characters never occurs in a valid markup answer
#: (pretty-printed JSON indents by a few spaces); the incident had 4000+ in a row.
DEGEN_WHITESPACE_RUN = 120
#: any single non-space character repeated this many times in a row (e.g. ``"""""…``)
DEGEN_CHAR_RUN = 400
#: the same whitespace-separated token repeated this many times in a row
DEGEN_TOKEN_RUN = 60

#: per-part ``max_completion_tokens`` (xAI: caps VISIBLE output only, reasoning is not counted):
#: ``clamp(ceil(est_tokens_out * FACTOR) + SLACK, FLOOR, CAP)``. est_tokens_out is calibrated
#: within ±25 % of the real bill (tests/test_xai_estimate_calibration.py), so ×2 leaves room
#: for a fat answer while a runaway generation is cut after about two times the expected size.
MAX_COMPLETION_FACTOR = 2.0
MAX_COMPLETION_SLACK = 1024
MAX_COMPLETION_FLOOR = 4096
MAX_COMPLETION_CAP = 32768

_WS_RUN = re.compile(r"\s{%d,}" % DEGEN_WHITESPACE_RUN)
_CHAR_RUN = re.compile(r"(\S)\1{%d,}" % (DEGEN_CHAR_RUN - 1))


def max_completion_tokens(est_tokens_out: Any) -> int:
    try:
        est = max(0.0, float(est_tokens_out or 0))
    except (TypeError, ValueError):
        est = 0.0
    value = int(math.ceil(est * MAX_COMPLETION_FACTOR)) + MAX_COMPLETION_SLACK
    return max(MAX_COMPLETION_FLOOR, min(MAX_COMPLETION_CAP, value))


def detect_degeneration(content: Any) -> Optional[str]:
    """``'whitespace' | 'char_run' | 'token_run' | None`` for the model's answer text."""
    if not isinstance(content, str) or len(content) < DEGEN_WHITESPACE_RUN:
        return None
    if _WS_RUN.search(content):
        return "whitespace"
    if _CHAR_RUN.search(content):
        return "char_run"
    run, prev = 0, None
    for tok in content.split():
        if tok == prev:
            run += 1
            if run >= DEGEN_TOKEN_RUN:
                return "token_run"
        else:
            prev, run = tok, 1
    return None


# ---------------------------------------------------------------- localized failure texts (en default + ru)

# localized failure texts live in the i18n catalogs (en default + ru), keys xai.degen.*
REASON_CODES = ("degenerate", "truncated", "invalid_json", "missing_ids")


def _fmt(template: str, params: Dict[str, Any]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(params.get(m.group(1), "")), template)


def failure_text(failure: Dict[str, Any], lang: str) -> str:
    """The human text of ``result.failure`` = ``{code, params, tail}`` in ``en`` or ``ru`` (catalog keys ``xai.degen.*``)."""
    lang = "ru" if lang == "ru" else "en"
    code = failure.get("code") or "invalid_json"
    if code not in REASON_CODES:
        code = "invalid_json"
    params = failure.get("params") or {}
    reason = _fmt(i18n_t("xai.degen.reason." + code, lang), params)
    tail_code = failure.get("tail") or ""
    tail = i18n_t("xai.degen.tail." + tail_code, lang) if tail_code else ""
    head = i18n_t("xai.degen.head", lang).replace("{reason}", reason)
    return (head + " " + tail).strip()
