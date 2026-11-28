"""Cost estimates for the optional xAI module.

Rates are taken from https://docs.x.ai/developers/pricing (retrieved
2026-11-27) for grok-4.3 / grok-4.3-latest and stored in config so they
can be edited if official prices change. They are estimates, not a
billing contract.

Verified against that page on 2026-11-27 — the maintainer's figures match exactly:

  Prompt under 200k tokens:  input $1.25, cached input $0.20, output $2.50
  Prompt of 200k or more:    the WHOLE request is billed at $2.50 / $0.40 / $5.00
  Batch API:                 −20% on all token types

Reasoning tokens are billed at the output rate. Cached prompt tokens are
billed at the cached-input rate of the same tier.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any, Dict, Optional, Tuple

SOURCE_URL = "https://docs.x.ai/developers/pricing"
SOURCE_RETRIEVED = "2026-11-27"
SOURCE_MODEL = "grok-4.3"
SOURCE_MODEL_ALIAS = "grok-4.3-latest"
LONG_CONTEXT_THRESHOLD = 200_000
BATCH_DISCOUNT = 0.20

SOURCE_NOTE = (
    "Copied from %s on %s for %s (alias %s). "
    "Short context (prompt < 200k): $1.25 / $0.20 / $2.50 per 1M tokens "
    "(input / cached input / output). "
    "At or above 200k prompt tokens the whole request uses $2.50 / $0.40 / $5.00. "
    "Batch API: −20%%. Reasoning tokens billed as output. "
    "Not a guarantee of future official pricing."
    % (SOURCE_URL, SOURCE_RETRIEVED, SOURCE_MODEL, SOURCE_MODEL_ALIAS)
)

# Expected output length as a multiple of estimated input tokens, by mode.
# These multipliers are heuristic, not measured.
MODE_OUTPUT_MULTIPLIER = {
    "format-only": 1.15,
    "stress": 1.25,
    "emotion": 1.35,
    "full": 1.9,
    "selection-only": 1.3,
    "expand": 1.35,
}

SYSTEM_PROMPT_CHARS = {
    "format-only": 900,
    "stress": 1100,
    "emotion": 1200,
    "full": 2800,
    "selection-only": 1000,
    "expand": 1300,
}

# Heuristic extra reasoning tokens (as a fraction of estimated output) by effort.
# "none" adds nothing. Used only for pre-request estimates.
# pc-run-fixes #4: "low" calibrated on the live PC run 27.11 (grok-4.3-latest,
# The Cherry Orchard fragment): format-only 1385/2730 = 0.51, full 1010/2588 = 0.39.
REASONING_FRACTION = {
    "none": 0.0,
    "low": 0.45,
    "medium": 0.75,
    "high": 1.5,
}


def _grok_43_row() -> Dict[str, Any]:
    return {
        "input_per_1m_usd": 1.25,
        "cached_input_per_1m_usd": 0.20,
        "output_per_1m_usd": 2.50,
        "long_context_input_per_1m_usd": 2.50,
        "long_context_cached_input_per_1m_usd": 0.40,
        "long_context_output_per_1m_usd": 5.00,
        "long_context_threshold_tokens": LONG_CONTEXT_THRESHOLD,
        "batch_discount": BATCH_DISCOUNT,
    }


def default_price_table() -> Dict[str, Any]:
    row = _grok_43_row()
    return {
        "placeholder": False,
        "source": SOURCE_URL,
        "retrieved": SOURCE_RETRIEVED,
        "note": SOURCE_NOTE,
        "default_model": SOURCE_MODEL,
        "default_model_alias": SOURCE_MODEL_ALIAS,
        "models": {
            SOURCE_MODEL: dict(row),
            SOURCE_MODEL_ALIAS: dict(row),
        },
    }


def estimate_tokens(char_count: int, chars_per_token: float) -> int:
    if char_count <= 0:
        return 0
    cpt = chars_per_token if chars_per_token and chars_per_token > 0 else 3.0
    return int(math.ceil(char_count / cpt))


def _normalize_model(model: str) -> str:
    name = (model or SOURCE_MODEL).strip()
    if name in {SOURCE_MODEL, SOURCE_MODEL_ALIAS, ""}:
        return SOURCE_MODEL
    return name


def lookup_row(table: Optional[Dict[str, Any]], model: str) -> Dict[str, Any]:
    table = table or default_price_table()
    models = table.get("models") or {}
    key = (model or "").strip()
    row = models.get(key) or models.get(_normalize_model(key)) or models.get(table.get("default_model")) or {}
    if not row:
        row = _grok_43_row()
    return row


def lookup_rates(table: Optional[Dict[str, Any]], model: str) -> Tuple[float, float]:
    """Backward-compatible (input, output) short-context rates."""
    row = lookup_row(table, model)
    return float(row.get("input_per_1m_usd", 1.25)), float(row.get("output_per_1m_usd", 2.50))


def select_tier(prompt_tokens: int, row: Dict[str, Any]) -> Dict[str, float]:
    """If the prompt reaches the threshold, the WHOLE request uses long-context rates."""
    threshold = int(row.get("long_context_threshold_tokens") or LONG_CONTEXT_THRESHOLD)
    long_ctx = int(prompt_tokens or 0) >= threshold
    if long_ctx:
        return {
            "input": float(row.get("long_context_input_per_1m_usd", 2.50)),
            "cached": float(row.get("long_context_cached_input_per_1m_usd", 0.40)),
            "output": float(row.get("long_context_output_per_1m_usd", 5.00)),
            "long_context": True,
            "threshold": threshold,
        }
    return {
        "input": float(row.get("input_per_1m_usd", 1.25)),
        "cached": float(row.get("cached_input_per_1m_usd", 0.20)),
        "output": float(row.get("output_per_1m_usd", 2.50)),
        "long_context": False,
        "threshold": threshold,
    }


def estimate_cost_usd(
    tokens_in: int,
    tokens_out: int,
    table: Optional[Dict[str, Any]] = None,
    model: str = SOURCE_MODEL,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    batch: bool = False,
) -> float:
    """Bill cached tokens at the cached rate; reasoning tokens at the output rate.

    The long-context tier is chosen from *prompt* tokens (tokens_in). When the
    prompt is at or above the threshold, every token type uses the long rates.
    """
    row = lookup_row(table, model)
    cached = max(0, int(cached_tokens or 0))
    prompt = max(0, int(tokens_in or 0))
    billed_input = max(0, prompt - cached)
    billed_output = max(0, int(tokens_out or 0)) + max(0, int(reasoning_tokens or 0))
    tier = select_tier(prompt, row)
    cost = (
        (billed_input / 1_000_000.0) * tier["input"]
        + (cached / 1_000_000.0) * tier["cached"]
        + (billed_output / 1_000_000.0) * tier["output"]
    )
    discount = float(row.get("batch_discount") or 0.0) if batch else 0.0
    if discount:
        cost *= 1.0 - discount
    return round(cost, 6)


def estimate_request(
    char_count: int,
    mode: str,
    table: Optional[Dict[str, Any]] = None,
    model: str = SOURCE_MODEL,
    chars_per_token: float = 3.0,
    cached_tokens: int = 0,
    reasoning_effort: str = "low",
    batch: bool = False,
) -> Dict[str, Any]:
    sys_chars = SYSTEM_PROMPT_CHARS.get(mode, 1200)
    tokens_in = estimate_tokens(char_count + sys_chars, chars_per_token)
    mult = MODE_OUTPUT_MULTIPLIER.get(mode, 1.4)
    tokens_out = int(math.ceil(estimate_tokens(char_count, chars_per_token) * mult))
    effort = (reasoning_effort or "low").strip().lower()
    if effort not in REASONING_FRACTION:
        effort = "low"
    reasoning = int(math.ceil(tokens_out * REASONING_FRACTION[effort]))
    cost = estimate_cost_usd(
        tokens_in,
        tokens_out,
        table=table,
        model=model,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning,
        batch=batch,
    )
    table = table or default_price_table()
    row = lookup_row(table, model)
    tier = select_tier(tokens_in, row)
    return {
        "chars": int(char_count),
        "est_tokens_in": tokens_in,
        "est_tokens_out": tokens_out,
        "est_reasoning_tokens": reasoning,
        "est_cached_tokens": int(cached_tokens or 0),
        "est_tokens_total": tokens_in + tokens_out + reasoning,
        "est_cost_usd": cost,
        "model": model,
        "chars_per_token": chars_per_token,
        "reasoning_effort": effort,
        "batch": bool(batch),
        "long_context": bool(tier["long_context"]),
        "rates_per_1m_usd": {
            "input": tier["input"],
            "cached_input": tier["cached"],
            "output": tier["output"],
        },
        "price_table_placeholder": bool(table.get("placeholder", False)),
        "price_table_source": table.get("source"),
        "price_table_retrieved": table.get("retrieved"),
        "price_table_note": table.get("note"),
    }


def usage_token_parts(usage: Optional[Dict[str, Any]]) -> Dict[str, int]:
    """Extract prompt, cached, completion and reasoning counts from an xAI usage block.

    Reasoning tokens are billed at the output rate. xAI reports
    ``total_tokens = prompt + completion + reasoning`` with reasoning *separate*
    from ``completion_tokens``; the older heuristic
    ``completion >= reasoning ⇒ already included`` under-counted those bills.
    """
    usage = usage or {}
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or usage.get("cached_tokens") or 0)
    cdet = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
    reasoning = int(cdet.get("reasoning_tokens") or usage.get("reasoning_tokens") or 0)
    text_tokens = cdet.get("text_tokens")
    total = usage.get("total_tokens")
    if text_tokens is not None:
        billed_output = int(text_tokens) + reasoning
    elif total is not None and reasoning and int(total) == prompt + completion + reasoning:
        # xAI: reasoning is reported separately from completion_tokens.
        billed_output = completion + reasoning
    elif total is not None and int(total) == prompt + completion:
        billed_output = completion
    elif reasoning and completion >= reasoning:
        # completion already includes reasoning (OpenAI-style breakdown).
        billed_output = completion
    else:
        billed_output = completion + reasoning
    return {
        "prompt_tokens": prompt,
        "cached_tokens": max(0, cached),
        "completion_tokens": completion,
        "reasoning_tokens": max(0, reasoning),
        "billed_output_tokens": max(0, billed_output),
    }


def cost_from_usage(
    usage: Optional[Dict[str, Any]],
    table: Optional[Dict[str, Any]] = None,
    model: str = SOURCE_MODEL,
    batch: bool = False,
) -> float:
    ticks = (usage or {}).get("cost_in_usd_ticks")
    if ticks is not None:
        # xAI's own billed cost (ticks are 1e-10 USD).
        return round(int(ticks) / 1e10, 6)
    parts = usage_token_parts(usage)
    # Pass completion/reasoning such that billed_output = completion + reasoning
    # equals parts["billed_output_tokens"] (no double count).
    billed_out = parts["billed_output_tokens"]
    return estimate_cost_usd(
        parts["prompt_tokens"],
        billed_out,
        table=table,
        model=model,
        cached_tokens=parts["cached_tokens"],
        reasoning_tokens=0,
        batch=batch,
    )


def actual_cost_usd(
    prompt_tokens: int,
    completion_tokens: int,
    table: Optional[Dict[str, Any]] = None,
    model: str = SOURCE_MODEL,
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    batch: bool = False,
    usage: Optional[Dict[str, Any]] = None,
) -> float:
    if usage:
        return cost_from_usage(usage, table=table, model=model, batch=batch)
    return estimate_cost_usd(
        prompt_tokens,
        completion_tokens,
        table=table,
        model=model,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
        batch=batch,
    )


def clone_table(table: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return deepcopy(table or default_price_table())


# --- payload-based estimate (pc-run-fixes #4) -------------------------------
#
# The old estimate counted only the play text (+ a fixed "system prompt" guess);
# the import wizard even used the raw text, while the real request is a JSON
# payload with ids, original_text and marked_text, plus the real system prompt
# and the JSON schema. Live PC run: dialog $0.003, bill $0.013857 (4.6x).
#
# Token approximation, calibrated on that request (2963 prompt tokens for
# 1455 + 791 + 6350 chars of system prompt, schema and payload):
CYR_CHARS_PER_TOKEN = 2.4
OTHER_CHARS_PER_TOKEN = 3.2
MESSAGE_OVERHEAD_TOKENS = 12
# Expected output tokens per payload (user message) token, by mode. Calibrated:
# format-only 2730 / ~2262 = 1.21; full 2588 / ~2262 = 1.14 on a sparse answer —
# full is set higher because the fixed full prompt now asks for stress/yo on every line.
PAYLOAD_OUTPUT_RATIO = {
    "format-only": 1.2,
    "stress": 1.15,
    "emotion": 1.1,
    "full": 1.25,
    "selection-only": 1.2,
    "expand": 1.2,
}

_CYR_RE = None


def approx_tokens(text: str, cyr_cpt: float = CYR_CHARS_PER_TOKEN, other_cpt: float = OTHER_CHARS_PER_TOKEN) -> int:
    """Tokenizer approximation: Cyrillic and other characters tokenize differently."""
    global _CYR_RE
    if not text:
        return 0
    if _CYR_RE is None:
        import re

        _CYR_RE = re.compile("[\u0400-\u04FF]")
    cyr = len(_CYR_RE.findall(text))
    other = len(text) - cyr
    return int(math.ceil(cyr / max(0.1, cyr_cpt) + other / max(0.1, other_cpt)))


def _unsent_marked_text(user_text: str) -> str:
    """The original_text of payload lines sent without marked_text (pc-run-fixes-9 §2.6)."""
    import json as _json

    try:
        payload = _json.loads(user_text or "")
    except ValueError:
        return ""
    lines = payload.get("lines") if isinstance(payload, dict) else None
    if not isinstance(lines, list):
        return ""
    # the JSON key and quotes of the missing field count too
    return "".join('"marked_text": "%s", ' % (ln.get("original_text") or "")
                   for ln in lines if isinstance(ln, dict) and "marked_text" not in ln)


def estimate_payload(
    system_prompt: str,
    schema_json: str,
    user_text: str,
    mode: str,
    table: Optional[Dict[str, Any]] = None,
    model: str = SOURCE_MODEL,
    reasoning_effort: str = "low",
    batch: bool = False,
    cyr_cpt: float = CYR_CHARS_PER_TOKEN,
    other_cpt: float = OTHER_CHARS_PER_TOKEN,
) -> Dict[str, Any]:
    """Estimate from the exact request that will be sent (system + schema + payload)."""
    sys_t = approx_tokens(system_prompt, cyr_cpt, other_cpt)
    schema_t = approx_tokens(schema_json, cyr_cpt, other_cpt)
    user_t = approx_tokens(user_text, cyr_cpt, other_cpt)
    tokens_in = sys_t + schema_t + user_t + MESSAGE_OVERHEAD_TOKENS
    ratio = PAYLOAD_OUTPUT_RATIO.get(mode, 1.2)
    # pc-run-fixes-9 §2.6: unmarked lines are sent without a duplicate marked_text, but the answer
    # still carries marked_text for every line — the output basis counts that text once more
    # (the ratios were calibrated on the doubled payload).
    out_basis_t = user_t + approx_tokens(_unsent_marked_text(user_text), cyr_cpt, other_cpt)
    tokens_out = int(math.ceil(out_basis_t * ratio))
    effort = (reasoning_effort or "low").strip().lower()
    if effort not in REASONING_FRACTION:
        effort = "low"
    reasoning = int(math.ceil(tokens_out * REASONING_FRACTION[effort]))
    cost = estimate_cost_usd(tokens_in, tokens_out, table=table, model=model, reasoning_tokens=reasoning, batch=batch)
    table = table or default_price_table()
    row = lookup_row(table, model)
    tier = select_tier(tokens_in, row)
    return {
        "chars": len(user_text or ""),
        "est_tokens_in": tokens_in,
        "est_tokens_out": tokens_out,
        "est_reasoning_tokens": reasoning,
        "est_cached_tokens": 0,
        "est_tokens_total": tokens_in + tokens_out + reasoning,
        "est_cost_usd": cost,
        "est_breakdown": {
            "system_prompt_tokens": sys_t,
            "schema_tokens": schema_t,
            "payload_tokens": user_t,
            "overhead_tokens": MESSAGE_OVERHEAD_TOKENS,
            "output_ratio": ratio,
            "reasoning_fraction": REASONING_FRACTION[effort],
        },
        "estimate_method": "payload",
        "model": model,
        "chars_per_token": round(len((system_prompt or "") + (schema_json or "") + (user_text or "")) / max(1, tokens_in), 3),
        "reasoning_effort": effort,
        "batch": bool(batch),
        "long_context": bool(tier["long_context"]),
        "rates_per_1m_usd": {"input": tier["input"], "cached_input": tier["cached"], "output": tier["output"]},
        "price_table_placeholder": bool(table.get("placeholder", False)),
        "price_table_source": table.get("source"),
        "price_table_retrieved": table.get("retrieved"),
        "price_table_note": table.get("note"),
    }
