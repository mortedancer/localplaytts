from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from localplaytts.compat import utcnow, utcnow_iso
from localplaytts.jsonutil import dumps
from localplaytts.storage.repo import AppStore
from localplaytts.xai.pricing import actual_cost_usd, cost_from_usage, estimate_payload, estimate_request, usage_token_parts
from localplaytts.xai.sanitize import MARKUP_CONTRACT_PROMPT, sanitize_marked_line
from localplaytts.xai.transport import MockTransport, Transport

MODES = ("format-only", "stress", "emotion", "full", "selection-only", "expand")

TEXT_LEAVES_WARNING = (
    "Внимание: подтверждённый запрос отправит текст пьесы на серверы xAI. "
    "Без ключа и без подтверждения система остаётся полностью локальной."
)

SYSTEM_PROMPTS = {
    "format-only": (
        "You format a Russian play into JSON with scenes and lines "
        "as {character, text} plus scene titles. Do not add emotions or stress marks."
    ),
    "stress": (
        "You add Russian stress marks to dialogue using combining acute U+0301 "
        "after the stressed vowel (за́мок). Return JSON lines with id and marked_text."
    ),
    "emotion": (
        "You add emotion/instruct markup like [устало] or instruct: \"...\" "
        "and pauses. Return JSON lines with id and marked_text."
    ),
    "full": (
        "You fully mark up a Russian play for speech synthesis. Return JSON {lines: [...]} "
        "with one item per input line id (keep scene/line order). "
        "Full mode is NOT minimal: for EVERY dialogue line you must add all of the following. "
        "(1) Stress: put the combining acute U+0301 after the stressed vowel of EVERY word "
        "with two or more syllables — numerals, pronouns, prepositions and short words included "
        "(Без десяти́ час; моро́з, ви́шня, одо́брить, кото́рый, сего́дня); a word with ё needs no extra mark. "
        "Do not skip words: before answering, check each line word by word. "
        "(2) ё: write ё in every word where it belongs, never е instead of ё "
        "(ещё, всё равно, её, идёт, пойдём, принесёшь, причёска, чёрт, тёмный); keep existing ё. "
        "(3) Emotion: start the line with one emotion tag in Russian, 1–3 words, e.g. [устало], [с иронией]. "
        "(4) Pauses are REQUIRED, not optional: every line with an ellipsis or a dash inside it, or with "
        "two or more sentences, must get at least one <break:300ms>…<break:900ms> at the most natural "
        "point (after the ellipsis/dash, between sentences, before a change of thought); keep every "
        "existing <break:…>. Single short phrases may stay without a pause. "
        "Use <rate:0.9> / <emphasis>…</emphasis> / <whisper>…</whisper> where natural. "
        "Stage directions stay out of marked_text (line_type=stage, text in stage_note). "
        "If a line is attributed to the wrong character, set character_id (preferred) "
        "or character (name) to the correction."
    ),
    "selection-only": (
        "You mark up only the provided selected lines. Return JSON lines with id and marked_text. "
        "Do not rewrite unselected text."
    ),
    "expand": (
        "You supplement existing markup of a Russian play (дорасширение). "
        "Each input line may already have marked_text. "
        "Add markup only where it is sparse: intonation/emotion tags like [устало], "
        "instruct: \"...\", pauses (<break:400ms>), "
        "and stress marks (combining acute U+0301) on ambiguous words (за́мок vs замо́к). "
        "A line may carry a to-do list in `missing` (stress, yo, emotion, pause) with "
        "`unstressed_words` and `yo_words`: you MUST fix every listed item — stress every listed "
        "word (U+0301 after the stressed vowel), write ё in every listed word, add one emotion tag "
        "at the start, and add at least one <break:300ms>…<break:900ms> at the natural pause point "
        "(after an ellipsis or dash, between sentences). "
        "Do not rewrite wording and do not strip existing markup. "
        "Leave already well-marked lines unchanged (return the same marked_text). "
        "Return JSON {lines: [{id, marked_text, ...}]} using the same line ids."
    ),
}

STYLE_PROMPTS = {
    "balanced": (
        "Style: balanced. Add emotions and pauses where they feel natural; "
        "do not over-tag every clause."
    ),
    "strict": (
        "Style: strict. Make the minimum edits necessary. "
        "Do not add optional emotions or pauses."
    ),
    "rich": (
        "Style: rich. Add emotion, instruct, pause and rate tags "
        "wherever they improve a spoken performance."
    ),
}


def _hash_input(mode: str, model: str, body: str, selection: Optional[Sequence[str]], extra: Optional[Dict[str, Any]] = None) -> str:
    payload = dumps({
        "mode": mode,
        "model": model,
        "body": body,
        "selection": list(selection or []),
        "extra": extra or {},
    })
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


MARKUP_JSON_SCHEMA = {
    "name": "play_markup",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "lines": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "original_text": {"type": "string"},
                        "marked_text": {"type": "string"},
                        "character_id": {"type": "string"},
                        "character": {"type": ["string", "null"]},
                        "line_type": {"type": "string", "enum": ["dialogue", "stage", "pause"]},
                        "stage_note": {"type": "string"},
                        "splits": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "offset": {"type": "integer"},
                                    "text": {"type": "string"},
                                },
                                "additionalProperties": True,
                            },
                        },
                    },
                    "required": ["id", "marked_text", "character", "line_type"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["lines"],
        "additionalProperties": False,
    },
}


def limit_day(settings: Optional[Dict[str, Any]] = None, tz_name: Optional[str] = None, now: Optional[datetime] = None) -> str:
    """Local calendar day used for the daily xAI spend cap.

    Default timezone is Europe/Moscow (UTC+3). Override with settings
    ``xai_timezone`` or env ``LOCALPLAYTTS_TZ``. UTC is not used, because
    the Moscow day would otherwise reset at 03:00 local time.
    """
    name = (
        tz_name
        or (settings or {}).get("xai_timezone")
        or os.environ.get("LOCALPLAYTTS_TZ")
        or "Europe/Moscow"
    )
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(str(name))
    except Exception:
        tz = timezone(timedelta(hours=3))
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(tz).date().isoformat()


def _utc_day() -> str:
    # Back-compat alias; daily limits must use limit_day().
    return limit_day()


class LimitExceeded(Exception):
    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


class ConfirmationRequired(Exception):
    def __init__(self, log: Dict[str, Any]):
        super().__init__("confirmation required before sending text to xAI")
        self.log = log


class XAIService:
    """Optional auto-markup client with mandatory cost accounting.

    The HTTP transport is injectable. Tests must pass a mock transport.
    This class never prints or returns the API key.
    """

    def __init__(
        self,
        store: AppStore,
        settings: Dict[str, Any],
        transport: Optional[Transport] = None,
        key_provider: Optional[Any] = None,
    ):
        self.store = store
        self.settings = settings
        self.transport = transport
        self.key_provider = key_provider  # callable returning Optional[str]

    def _model(self) -> str:
        return self.settings.get("xai_model") or "grok-4.3-latest"

    def _table(self) -> Dict[str, Any]:
        return self.settings.get("xai_price_table")

    def _reasoning_effort(self) -> str:
        raw = str(self.settings.get("xai_reasoning_effort") or "low").strip().lower()
        return raw if raw in {"none", "low", "medium", "high"} else "low"

    def _batch(self) -> bool:
        return bool(self.settings.get("xai_batch"))

    def _threshold(self) -> float:
        return float(self.settings.get("xai_confirm_threshold_usd") or 0.05)

    def _token_threshold(self) -> int:
        return int(self.settings.get("xai_confirm_threshold_tokens") or 8000)

    def _chars_per_token(self) -> float:
        return float(self.settings.get("xai_chars_per_token") or 3.0)

    def _style(self) -> str:
        raw = str(self.settings.get("xai_system_prompt_style") or "balanced").strip().lower()
        return raw if raw in STYLE_PROMPTS else "balanced"

    def _split_enabled(self) -> bool:
        return bool(self.settings.get("xai_expand_split_long_lines"))

    def _split_max_chars(self) -> int:
        raw = self.settings.get("xai_expand_split_max_chars")
        if raw is None:
            raw = self.settings.get("chunk_line_chars") or 400
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            return 400

    def _limit_day(self) -> str:
        return limit_day(self.settings)

    def _system_prompt(self, mode: str) -> str:
        base = SYSTEM_PROMPTS.get(mode, SYSTEM_PROMPTS["full"])
        style = STYLE_PROMPTS[self._style()]
        if mode in {"full", "expand"}:
            # pc-run-fixes #5: the style only tunes emotion/pause density, never stress/ё coverage.
            style += " The style never reduces stress marks or ё: those are required on every dialogue line."
        parts = [
            base,
            style,
            MARKUP_CONTRACT_PROMPT,
            "Require strict JSON matching the provided schema. Do not wrap the JSON in markdown fences.",
        ]
        if mode == "expand":
            if self._split_enabled():
                parts.append(
                    "If a line is longer than %d characters, also propose splits as "
                    "splits: [{offset, text}, ...] keeping the original line id on the first chunk "
                    "and preserving order. Offsets are into original_text."
                    % self._split_max_chars()
                )
            else:
                parts.append(
                    "Do not split or rewrite line boundaries. "
                    "Keep one output item per input line id."
                )
        return "\n".join(parts)

    def usage_snapshot(self, project_id: str) -> Dict[str, Any]:
        project = self.store.get_project(project_id)
        daily = self.store.daily_usage(self._limit_day())
        return {
            "project": {
                "tokens": int(project.get("xai_token_usage_total") or 0),
                "cost": float(project.get("xai_cost_total") or 0),
            },
            "session": {
                "tokens": int(project.get("session_token_usage") or 0),
                "cost": float(project.get("session_cost_usd") or 0),
            },
            "total": {
                "tokens": int(project.get("xai_token_usage_total") or 0),
                "cost": float(project.get("xai_cost_total") or 0),
            },
            "daily": daily,
        }

    def estimate(
        self,
        project_id: str,
        mode: str,
        text: str,
        selection_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if mode not in MODES:
            raise ValueError("unknown xAI mode: %s (expected %s)" % (mode, ", ".join(MODES)))
        est = self.estimate_tokens(mode, text)
        usage = self.usage_snapshot(project_id) if project_id else self._empty_usage()
        threshold_usd = self._threshold()
        threshold_tokens = self._token_threshold()
        total_tokens = int(est.get("est_tokens_total") or (est["est_tokens_in"] + est["est_tokens_out"]))
        requires = (total_tokens >= threshold_tokens) or (est["est_cost_usd"] >= threshold_usd)
        reasons = []
        if total_tokens >= threshold_tokens:
            reasons.append("tokens")
        if est["est_cost_usd"] >= threshold_usd:
            reasons.append("usd")
        warnings = [TEXT_LEAVES_WARNING]
        limit_warning = self._limit_warning(usage, est["est_cost_usd"])
        if limit_warning:
            warnings.append(limit_warning)
        return {
            **est,
            "mode": mode,
            "selection_ids": selection_ids or [],
            "requires_confirmation": requires,
            "confirmation_threshold": threshold_usd,
            "confirmation_threshold_usd": threshold_usd,
            "confirmation_threshold_tokens": threshold_tokens,
            "confirmation_reasons": reasons,
            "text_leaves_machine": True,
            "warnings": warnings,
            "spent": usage,
            "limit_block": self._limit_block(usage, est["est_cost_usd"]),
        }

    def request_schema_json(self) -> str:
        return json.dumps({"type": "json_schema", "json_schema": MARKUP_JSON_SCHEMA}, ensure_ascii=False)

    def estimate_tokens(self, mode: str, text: str) -> Dict[str, Any]:
        """pc-run-fixes #4: estimate the exact request (real system prompt + schema + payload)."""
        return estimate_payload(
            self._system_prompt(mode),
            self.request_schema_json(),
            text or "",
            mode,
            table=self._table(),
            model=self._model(),
            reasoning_effort=self._reasoning_effort(),
            batch=self._batch(),
            cyr_cpt=float(self.settings.get("xai_cyr_chars_per_token") or 2.4),
            other_cpt=float(self.settings.get("xai_other_chars_per_token") or 3.2),
        )

    def _empty_usage(self) -> Dict[str, Any]:
        zero = {"tokens": 0, "cost": 0.0}
        return {"project": dict(zero), "session": dict(zero), "total": dict(zero), "daily": self.store.daily_usage(self._limit_day())}

    def _limit_warning(self, usage: Dict[str, Any], extra_cost: float) -> Optional[str]:
        ratio = float(self.settings.get("xai_near_limit_ratio") or 0.8)
        project_limit = self.settings.get("xai_project_limit_usd")
        daily_limit = self.settings.get("xai_daily_limit_usd")
        messages = []
        if project_limit:
            projected = usage["project"]["cost"] + extra_cost
            if projected >= float(project_limit) * ratio:
                messages.append(
                    "Project xAI spend is approaching the limit "
                    "(%.4f + %.4f of %.4f USD)."
                    % (usage["project"]["cost"], extra_cost, float(project_limit))
                )
        if daily_limit:
            projected = usage["daily"]["cost_usd"] + extra_cost
            if projected >= float(daily_limit) * ratio:
                messages.append(
                    "Daily xAI spend is approaching the limit "
                    "(%.4f + %.4f of %.4f USD)."
                    % (usage["daily"]["cost_usd"], extra_cost, float(daily_limit))
                )
        return " ".join(messages) if messages else None

    def _limit_block(self, usage: Dict[str, Any], extra_cost: float) -> Optional[str]:
        project_limit = self.settings.get("xai_project_limit_usd")
        daily_limit = self.settings.get("xai_daily_limit_usd")
        if project_limit is not None and usage["project"]["cost"] + extra_cost > float(project_limit):
            return "project"
        if daily_limit is not None and usage["daily"]["cost_usd"] + extra_cost > float(daily_limit):
            return "daily"
        return None

    def create_request(
        self,
        project_id: str,
        mode: str,
        text: str,
        selection_ids: Optional[List[str]] = None,
        confirm: bool = False,
    ) -> Dict[str, Any]:
        estimate = self.estimate(project_id, mode, text, selection_ids)
        if estimate.get("limit_block"):
            raise LimitExceeded(
                "xAI %s limit would be exceeded" % estimate["limit_block"],
                kind=estimate["limit_block"],
            )
        extra = {
            "reasoning_effort": self._reasoning_effort(),
            "batch": self._batch(),
            "style": self._style(),
            "split_long_lines": self._split_enabled(),
        }
        input_hash = _hash_input(mode, self._model(), text, selection_ids, extra)
        cached = self.store.find_xai_cache(project_id, input_hash, mode)
        if cached and cached.get("result"):
            log = self.store.add_xai_log(
                project_id,
                mode=mode,
                status="cached",
                prompt_tokens=0,
                completion_tokens=0,
                estimated_cost=0.0,
                actual_cost=0.0,
                chars=estimate["chars"],
                est_tokens_in=estimate["est_tokens_in"],
                est_tokens_out=estimate["est_tokens_out"],
                total_tokens=0,
                model=self._model(),
                confirmed=False,
                requires_confirmation=False,
                confirmation_threshold=estimate["confirmation_threshold"],
                text_leaves_machine=False,
                cache_hit=True,
                input_hash=input_hash,
                selection={"ids": selection_ids or [], "text": text},
                warning="Identical request served from the local cache; text was not sent to xAI.",
                result=cached.get("result"),
                completed_at=utcnow_iso(),
            )
            return log

        requires = bool(estimate["requires_confirmation"])
        log = self.store.add_xai_log(
            project_id,
            mode=mode,
            status="pending_confirm" if (requires and not confirm) else "estimated",
            estimated_cost=estimate["est_cost_usd"],
            chars=estimate["chars"],
            est_tokens_in=estimate["est_tokens_in"],
            est_tokens_out=estimate["est_tokens_out"],
            model=self._model(),
            confirmed=False,
            requires_confirmation=requires,
            confirmation_threshold=estimate["confirmation_threshold"],
            text_leaves_machine=True,
            cache_hit=False,
            input_hash=input_hash,
            selection={"ids": selection_ids or [], "text": text},
            warning=TEXT_LEAVES_WARNING,
        )
        if requires and not confirm:
            raise ConfirmationRequired(log)
        return self.confirm(project_id, log["id"])

    def confirm(self, project_id: str, log_id: str) -> Dict[str, Any]:
        log = self.store.get_xai_log(project_id, log_id)
        if log["status"] in ("sent", "cached", "accepted", "partial"):
            return log
        if log["status"] == "rejected":
            raise ValueError("request was rejected")
        # Re-check limits at confirm time.
        estimate_cost = float(log.get("estimated_cost") or 0)
        usage = self.usage_snapshot(project_id)
        block = self._limit_block(usage, estimate_cost)
        if block:
            raise LimitExceeded("xAI %s limit would be exceeded" % block, kind=block)
        if self.transport is None:
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error="Нет транспорта xAI: задайте HTTP-клиент или LOCALPLAYTTS_XAI_TRANSPORT=mock|http. Запрос не отправлялся.",
                completed_at=utcnow_iso(),
            )
            return self.store.get_xai_log(project_id, log_id)
        selection = log.get("selection") or {}
        text = selection.get("text") or ""
        body = {
            "model": self._model(),
            "messages": [
                {"role": "system", "content": self._system_prompt(log["mode"])},
                {"role": "user", "content": text},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": MARKUP_JSON_SCHEMA,
            },
        }
        effort = self._reasoning_effort()
        if effort and effort != "none":
            body["reasoning_effort"] = effort
        else:
            body["reasoning_effort"] = "none"
        url = (self.settings.get("xai_base_url") or "https://api.x.ai/v1").rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        key = self.key_provider() if callable(self.key_provider) else None
        if key:
            headers["Authorization"] = "Bearer " + key
        elif not isinstance(self.transport, MockTransport):
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error="ключ xAI не задан: сохраните его в data/secrets/xai_key или задайте переменную XAI_API_KEY. Запрос не отправлялся.",
                completed_at=utcnow_iso(),
            )
            return self.store.get_xai_log(project_id, log_id)
        try:
            response = self.transport.post_chat(url, headers, body)
        except Exception as exc:
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error=_safe_transport_error(exc),
                completed_at=utcnow_iso(),
                confirmed=True,
                confirmed_at=utcnow_iso(),
            )
            return self.store.get_xai_log(project_id, log_id)
        payload = response.json()
        if response.status_code >= 400:
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error=_http_status_error(response.status_code, payload),
                completed_at=utcnow_iso(),
                confirmed=True,
                confirmed_at=utcnow_iso(),
            )
            return self.store.get_xai_log(project_id, log_id)
        usage_block = payload.get("usage") or {}
        parts = usage_token_parts(usage_block)
        prompt_tokens = parts["prompt_tokens"]
        completion_tokens = parts["completion_tokens"]
        total_tokens = int(usage_block.get("total_tokens") or (prompt_tokens + completion_tokens + parts["reasoning_tokens"]))
        cost = cost_from_usage(usage_block, table=self._table(), model=self._model(), batch=self._batch())
        content = ""
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            content = dumps(payload)
        parsed = _try_parse_json(content) if isinstance(content, str) else content
        if not _is_markup_payload(parsed):
            excerpt = (content if isinstance(content, str) else dumps(content))[:400]
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error="модель вернула невалидный JSON: %s" % excerpt,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                actual_cost=cost,
                confirmed=True,
                confirmed_at=utcnow_iso(),
                result={"raw_text": content, "parsed": None, "diff": []},
                completed_at=utcnow_iso(),
            )
            self.store.bump_xai_usage(project_id, total_tokens, cost, self._limit_day())
            return self.store.get_xai_log(project_id, log_id)
        result = {"raw_text": content, "parsed": parsed, "diff": self._build_diff(project_id, selection, parsed)}
        log_now = self.store.get_xai_log(project_id, log_id)
        if log_now.get("mode") in {"full", "expand"}:
            self._attach_coverage(project_id, log_now, result)
        self.store.update_xai_log(
            project_id, log_id,
            status="sent",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            actual_cost=cost,
            confirmed=True,
            confirmed_at=utcnow_iso(),
            result=result,
            completed_at=utcnow_iso(),
        )
        self.store.bump_xai_usage(project_id, total_tokens, cost, self._limit_day())
        return self.store.get_xai_log(project_id, log_id)

    def _attach_coverage(self, project_id: str, log: Dict[str, Any], result: Dict[str, Any]) -> None:
        """pc-run-fixes #5: measure stress/ё/emotion/pause coverage; warn or run «дорасширение».

        The optional automatic second pass (setting ``xai_full_auto_expand``, OFF by
        default) is a second paid call: it only runs when its own estimate needs no
        confirmation and stays within the limits; otherwise only the warning is shown.
        """
        from localplaytts.xai.coverage import coverage_of_diff, coverage_warning, thresholds

        limits = thresholds(self.settings)
        cov = coverage_of_diff(result.get("diff") or [])
        result["coverage"] = cov
        result["coverage_thresholds"] = limits
        warning = coverage_warning(cov, limits)
        result["coverage_warning"] = warning
        if not warning or log.get("mode") != "full" or not self.settings.get("xai_full_auto_expand"):
            return
        sparse = cov.get("sparse_line_ids") or []
        if not sparse:
            return
        by_id = {d.get("line_id"): d for d in result.get("diff") or []}
        chars = {}
        try:
            chars = {c["id"]: c.get("name") for c in self.store.list_characters(project_id)}
        except Exception:
            pass
        from localplaytts.xai.coverage import missing_features

        payload = []
        for lid in sparse:
            item = by_id.get(lid) or {}
            try:
                line = self.store.get_line(project_id, lid)
            except KeyError:
                continue
            marked = item.get("proposed") or line.get("marked_text") or ""
            entry = {
                "id": lid,
                "character": chars.get(item.get("character_id") or line.get("character_id") or ""),
                "original_text": line.get("original_text") or "",
                "marked_text": marked,
            }
            # pc-run-fixes-2 #5: tell the expand pass exactly what each line lacks.
            entry.update(missing_features(marked))
            payload.append(entry)
        if not payload:
            return
        text = dumps({"lines": payload})
        est = self.estimate(project_id, "expand", text, sparse)
        if est.get("requires_confirmation") or est.get("limit_block"):
            result["coverage_warning"] = warning + " Автодорасширение не запущено: нужна отдельная оценка цены ($%.4f)." % est["est_cost_usd"]
            return
        try:
            second = self.create_request(project_id, "expand", text, sparse, confirm=True)
        except Exception as exc:  # noqa: BLE001
            result["coverage_warning"] = warning + " Автодорасширение не удалось: %s" % _safe_transport_error(exc)
            return
        result["expand_log_id"] = second.get("id")
        exp_diff = ((second.get("result") or {}).get("diff")) or []
        merged = 0
        for item in exp_diff:
            lid = item.get("line_id")
            if lid in by_id and not item.get("rejected") and item.get("proposed"):
                base = by_id[lid]
                base["proposed"] = item["proposed"]
                base["changed"] = base.get("original") != item["proposed"] or base.get("character_changed")
                base.setdefault("warnings", [])
                merged += 1
        result["expand_merged"] = merged
        cov2 = coverage_of_diff(result.get("diff") or [])
        result["coverage_before_expand"] = cov
        result["coverage"] = cov2
        result["coverage_warning"] = coverage_warning(cov2, limits)

    def reject(self, project_id: str, log_id: str) -> Dict[str, Any]:
        return self.store.update_xai_log(
            project_id, log_id, status="rejected", completed_at=utcnow_iso()
        )

    def accept(
        self,
        project_id: str,
        log_id: str,
        mode: str = "all",
        line_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        log = self.store.get_xai_log(project_id, log_id)
        result = log.get("result") or {}
        diff = result.get("diff") or []
        wanted = set(line_ids or [])
        applied = []
        allow_splits = self._split_enabled() and log.get("mode") == "expand"
        for item in diff:
            if mode == "partial" and item.get("line_id") not in wanted:
                continue
            line_id = item.get("line_id")
            if not line_id:
                continue
            new_cid = item.get("character_id") or self._resolve_or_create_character(
                project_id, item.get("proposed_character") or item.get("character")
            )
            line_type = item.get("proposed_line_type") or item.get("line_type")
            if item.get("rejected") or item.get("text_changed"):
                # Keep the original wording; still apply a resolved role / type.
                patch: Dict[str, Any] = {}
                if new_cid:
                    patch["character_id"] = new_cid
                if line_type:
                    patch["line_type"] = line_type
                if patch:
                    self.store.update_line(project_id, line_id, patch)
                continue
            marked = item.get("proposed")
            if marked is None:
                continue
            patch: Dict[str, Any] = {
                "marked_text": marked,
                "markup_source": "xai",
                "status": "marked",
            }
            if new_cid:
                patch["character_id"] = new_cid
            elif line_type == "stage_direction":
                patch["character_id"] = None
            if line_type:
                patch["line_type"] = line_type
            splits = item.get("splits") or []
            if allow_splits and splits:
                self._apply_splits(project_id, line_id, splits, marked, new_cid, log_id)
            else:
                self.store.update_line(project_id, line_id, patch)
                self.store.add_markup_version(
                    project_id, line_id, source="xai", marked_text=marked, xai_request_id=log_id
                )
            applied.append(line_id)
        status = "accepted" if mode == "all" else "partial"
        result = dict(result)
        result["applied_line_ids"] = applied
        return self.store.update_xai_log(project_id, log_id, status=status, result=result)

    def _apply_splits(
        self,
        project_id: str,
        line_id: str,
        splits: List[Dict[str, Any]],
        fallback_marked: str,
        character_id: Optional[str],
        log_id: str,
    ) -> None:
        """Apply split proposals using the same rules as POST .../lines/{id}/split."""
        line = self.store.get_line(project_id, line_id)
        text = line["original_text"]
        parts = []
        for entry in splits:
            if isinstance(entry, str):
                parts.append({"offset": None, "text": entry})
            elif isinstance(entry, dict):
                parts.append(entry)
        if len(parts) < 2:
            marked = fallback_marked or text
            patch: Dict[str, Any] = {"marked_text": marked, "markup_source": "xai", "status": "marked"}
            if character_id:
                patch["character_id"] = character_id
            self.store.update_line(project_id, line_id, patch)
            self.store.add_markup_version(
                project_id, line_id, source="xai", marked_text=marked, xai_request_id=log_id
            )
            return
        # Prefer explicit offsets; otherwise cut sequentially by proposed texts.
        offsets: List[int] = []
        for i, part in enumerate(parts[1:], start=1):
            off = part.get("offset")
            if isinstance(off, int) and 0 < off < len(text):
                offsets.append(off)
            else:
                # accumulate length of previous texts
                acc = sum(len(str(p.get("text") or "")) for p in parts[:i])
                if 0 < acc < len(text):
                    offsets.append(acc)
        current_id = line_id
        # Apply from the right so earlier offsets stay valid.
        for off in sorted({o for o in offsets if 0 < o < len(text)}, reverse=True):
            current = self.store.get_line(project_id, current_id)
            cur_text = current["original_text"]
            # After previous right-splits, current_id is the leftmost (original) line
            # whose text starts at 0 of the original; offsets into original stay valid
            # as long as we always split the original line_id.
            if off >= len(cur_text):
                continue
            left, right = cur_text[:off].rstrip(), cur_text[off:].lstrip()
            self.store.update_line(project_id, current_id, {
                "original_text": left,
                "marked_text": left,
                "markup_source": "xai",
                "status": "marked",
            })
            created = self.store.add_line(
                project_id,
                scene_id=current["scene_id"],
                original_text=right,
                character_id=character_id or current.get("character_id"),
                marked_text=right,
                params=current.get("params") or {},
                markup_source="xai",
                line_type=current.get("line_type") or "dialogue",
                order=int(current["order"]) + 1,
            )
            for other in self.store.list_lines(project_id, scene_id=current["scene_id"]):
                if other["id"] not in (current_id, created["id"]) and other["order"] >= created["order"]:
                    self.store.update_line(project_id, other["id"], {"order": other["order"] + 1})
        # Assign marked texts from the proposal, left-to-right.
        family = [ln for ln in self.store.list_lines(project_id, scene_id=line["scene_id"])]
        # The original line plus the ones just created sit in order at/after the original order.
        family = sorted(family, key=lambda ln: ln["order"])
        # Find the chain starting at the (possibly shortened) original line.
        start_order = self.store.get_line(project_id, line_id)["order"]
        chain = [ln for ln in family if ln["order"] >= start_order][: len(parts)]
        for ln, part in zip(chain, parts):
            marked = str(part.get("text") or ln.get("marked_text") or ln.get("original_text") or "")
            patch = {"marked_text": marked, "markup_source": "xai", "status": "marked"}
            if character_id:
                patch["character_id"] = character_id
            self.store.update_line(project_id, ln["id"], patch)
            self.store.add_markup_version(
                project_id, ln["id"], source="xai", marked_text=marked, xai_request_id=log_id
            )

    def export_csv(self, project_id: str) -> str:
        logs = self.store.list_xai_logs(project_id)
        buf = io.StringIO()
        fields = [
            "id", "project_id", "timestamp", "mode",
            "prompt_tokens", "completion_tokens",
            "estimated_cost", "actual_cost", "status",
        ]
        writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for log in logs:
            writer.writerow({k: log.get(k) for k in fields})
        return buf.getvalue()

    def _resolve_character_id(self, project_id: str, entry: Dict[str, Any], current: Optional[Dict[str, Any]]) -> Optional[str]:
        cid = entry.get("character_id")
        if cid:
            try:
                self.store.get_character(project_id, cid)
                return cid
            except KeyError:
                pass
        name = (entry.get("character") or entry.get("character_name") or "").strip()
        if not name:
            return None
        for ch in self.store.list_characters(project_id):
            if (ch.get("name") or "").strip().casefold() == name.casefold():
                return ch["id"]
        return None

    def _resolve_or_create_character(self, project_id: str, name: Optional[str]) -> Optional[str]:
        name = (name or "").strip()
        if not name:
            return None
        entry = {"character": name}
        cid = self._resolve_character_id(project_id, entry, None)
        if cid:
            return cid
        created = self.store.add_character(project_id, name=name)
        return created["id"]

    def _build_diff(
        self, project_id: str, selection: Dict[str, Any], parsed: Any
    ) -> List[Dict[str, Any]]:
        items = []
        lines_payload = []
        if isinstance(parsed, dict):
            if isinstance(parsed.get("lines"), list):
                lines_payload = parsed["lines"]
            elif isinstance(parsed.get("scenes"), list):
                for sc in parsed["scenes"]:
                    lines_payload.extend(sc.get("lines") or [])
        elif isinstance(parsed, list):
            lines_payload = parsed
        known_names: List[str] = []
        own_by_char_id: Dict[str, List[str]] = {}
        try:
            for ch in self.store.list_characters(project_id):
                known_names.append(ch.get("name") or "")
                known_names.extend(str(a) for a in (ch.get("aliases") or []))
                own_by_char_id[ch.get("id")] = [ch.get("name") or ""] + [str(a) for a in (ch.get("aliases") or [])]
        except Exception:
            pass
        known_names = [n for n in known_names if n]
        for entry in lines_payload:
            if not isinstance(entry, dict):
                continue
            line_id = entry.get("id") or entry.get("line_id")
            if not line_id:
                continue
            try:
                current = self.store.get_line(project_id, line_id)
                original = current.get("marked_text") or current.get("original_text")
                original_text = current.get("original_text") or ""
            except KeyError:
                original = None
                original_text = entry.get("original_text") or ""
                current = None
            sanitized = sanitize_marked_line(
                entry.get("marked_text") or entry.get("text"),
                original_text=original_text,
                character=entry.get("character") or entry.get("character_name"),
                line_type=entry.get("line_type") or entry.get("proposed_line_type"),
                stage_note=entry.get("stage_note"),
                known_names=known_names,
                # pc-run-fixes-2 #2: the stored speaker's own name/aliases; another
                # character's name at the start is a vocative, not a cue.
                speaker_aliases=own_by_char_id.get((current or {}).get("character_id")) or None,
            )
            proposed = sanitized.marked_text
            entry_for_char = dict(entry)
            if sanitized.character and not (entry_for_char.get("character") or entry_for_char.get("character_id")):
                entry_for_char["character"] = sanitized.character
            new_cid = self._resolve_character_id(project_id, entry_for_char, current)
            old_cid = (current or {}).get("character_id")
            char_changed = bool((new_cid and new_cid != old_cid) or (
                sanitized.character and not old_cid
            ))
            splits = entry.get("splits") if isinstance(entry.get("splits"), list) else []
            item = {
                "line_id": line_id,
                "original": original,
                "proposed": proposed,
                "changed": (original != proposed) or char_changed or bool(splits) or sanitized.rejected,
                "character_id": new_cid,
                "original_character_id": old_cid,
                "character_changed": char_changed,
                "proposed_character": sanitized.character,
                "proposed_line_type": sanitized.line_type,
                "stage_note": sanitized.stage_note,
                "warnings": sanitized.warnings,
                "unknown_tags": sanitized.unknown_tags,
                "text_changed": sanitized.text_changed,
                "rejected": sanitized.rejected,
                "applyable": not sanitized.rejected,
                "splits": splits,
            }
            items.append(item)
        return items


def _is_markup_payload(parsed: Any) -> bool:
    if parsed is None:
        return False
    if isinstance(parsed, list):
        return True
    if isinstance(parsed, dict):
        if isinstance(parsed.get("lines"), list) or isinstance(parsed.get("scenes"), list):
            return True
        # empty but valid object without lines is treated as garbage
        return False
    return False


def _try_parse_json(content: str) -> Any:
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                return None
        return None



def _redact_secrets(text: str) -> str:
    out = text or ""
    out = re.sub(r"(?i)(bearer\s+)\S+", r"\1***", out)
    out = re.sub(r"(?i)(api[_-]?key\s*[=:]\s*)\S+", r"\1***", out)
    out = re.sub(r"xai-[A-Za-z0-9_\-]{8,}", "xai-***", out)
    return out


def _safe_transport_error(exc: BaseException) -> str:
    message = _redact_secrets("%s: %s" % (exc.__class__.__name__, exc))
    return "ошибка транспорта xAI: %s" % message[:400]


def _http_status_error(status_code: int, payload: Any) -> str:
    excerpt = ""
    if isinstance(payload, dict):
        excerpt = str(payload.get("error") or payload.get("message") or payload)[:240]
    elif payload is not None:
        excerpt = str(payload)[:240]
    excerpt = _redact_secrets(excerpt)
    if excerpt:
        return "транспорт xAI вернул HTTP %s: %s" % (status_code, excerpt)
    return "транспорт xAI вернул HTTP %s" % status_code
