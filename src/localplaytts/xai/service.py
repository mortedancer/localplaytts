from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from localplaytts.compat import utcnow, utcnow_iso
from localplaytts.jsonutil import dumps
from localplaytts.storage.repo import AppStore
from localplaytts.xai.pricing import actual_cost_usd, cost_from_usage, estimate_payload, estimate_request, usage_token_parts
from localplaytts.xai.sanitize import MARKUP_CONTRACT_PROMPT, sanitize_marked_line
from localplaytts.xai.protect import accept_marked_text, is_non_speech, line_scope_stats, protect_payload_line
from localplaytts.paid.journal import ACTIVE, Backoff, atomic_write_json, poll_until
from localplaytts.xai.transport import MockTransport, Transport, XAIHTTPError, deferred_poll_url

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
        "Non-speech lines (stage directions, headings, and any `ЗВУК:` cue) must be "
        "returned unchanged: marked_text is the visible cue, copied verbatim. "
        "Do not blank them and do not move the cue into stage_note only. "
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


class InFlight(Exception):
    """fixes-10 J2: an identical ticket is still in flight — no second paid call."""

    def __init__(self, ticket: Dict[str, Any]):
        super().__init__("an identical xAI request is still in flight")
        self.ticket = ticket


class _ParseFailure(Exception):
    pass


CONSOLE_USAGE_URL = "https://console.x.ai/"
MSG_UNKNOWN = ("Связь с xAI оборвалась. Запрос мог быть принят и оплачен. "
               "Ответ сохранить не удалось.")
STATUS_TEXT = {
    "estimated": "оценка готова",
    "pending_confirm": "ждёт подтверждения цены",
    "queued": "в очереди на отправку",
    "sending": "отправляется в xAI",
    "submitted": "принят xAI, ждём ответ",
    "waiting": "Ответ xAI ещё готовится, ждём",
    "received": "ответ получен и сохранён, разбираем",
    "sent": "готово",
    "cached": "готово (из кэша, бесплатно)",
    "parse_error": "ответ сохранён, но не разобрался — «Разобрать заново» бесплатно",
    "transport_error_unknown": MSG_UNKNOWN,
    "expired": "xAI больше не отдаёт ответ — возможно, он был оплачен",
    "error": "ошибка",
    "rejected": "отклонено",
    "accepted": "применено",
    "partial": "готово частично",
}


def status_text(view: Dict[str, Any]) -> str:
    st = view.get("status") or ""
    text = STATUS_TEXT.get(st, st)
    if view.get("chunk_total") and view.get("transport") == "chunks":
        text = "%s · готово %d из %d" % (text, int(view.get("chunks_done") or 0), int(view.get("chunk_total") or 0))
    return text


def _parse_iso(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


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
        self.worker = None  # pc-run-fixes-9: localplaytts.paid.journal.TicketWorker (set by create_app)
        self.clock: Optional[Callable[[], datetime]] = None  # tests: a simulated clock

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
            # fixes-10 J1: tickets with an unknown outcome — maybe charged, counted toward limits
            "possibly_spent_usd": self.possibly_spent(project_id),
            "possibly_spent_daily_usd": self.possibly_spent(None, day=self._limit_day()),
        }

    def possibly_spent(self, project_id: Optional[str], day: Optional[str] = None) -> float:
        projects = [project_id] if project_id else [p["id"] for p in self.store.list_projects(include_deleted=True)]
        total = 0.0
        for pid in projects:
            try:
                rows = self.store.project_db(pid).fetchall(
                    "SELECT estimated_cost, timestamp FROM xai_request_logs WHERE spend_state='possible'")
            except Exception:  # noqa: BLE001
                continue
            for r in rows:
                if day and limit_day(self.settings, now=_parse_iso(r["timestamp"])) != day:
                    continue
                total += float(r["estimated_cost"] or 0)
        return round(total, 6)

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
        chunks = self.plan_chunks(mode, text)
        if len(chunks) > 1:
            # §2.7: the total is the sum of the chunk estimates (each chunk repeats the prompt)
            parts = [self.estimate_tokens(mode, c["text"]) for c in chunks]
            est = dict(est)
            for key in ("chars", "est_tokens_in", "est_tokens_out", "est_tokens_total", "est_reasoning_tokens"):
                if key in est:
                    est[key] = int(sum(int(p.get(key) or 0) for p in parts))
            est["est_cost_usd"] = round(sum(float(p.get("est_cost_usd") or 0) for p in parts), 6)
            est["chunk_estimates"] = [
                {"index": i + 1, "lines": len(c["ids"]), "est_cost_usd": parts[i]["est_cost_usd"],
                 "est_tokens_out": parts[i].get("est_tokens_out")} for i, c in enumerate(chunks)]
        est["chunks"] = len(chunks)
        est["est_wait_s"] = self.est_wait_s(est) + (len(chunks) - 1) * 5.0
        est["wait_note"] = ("Ответ может готовиться несколько минут. Страницу можно закрыть — "
                            "ответ сохранится и появится здесь.")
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

    def est_wait_s(self, est: Dict[str, Any]) -> float:
        """Expected wait: output (+reasoning) tokens at ~60 tok/s (setting xai_est_tokens_per_s)."""
        rate = float(self.settings.get("xai_est_tokens_per_s") or 60.0)
        out = float(est.get("est_tokens_out") or 0) + float(est.get("est_reasoning_tokens") or 0)
        return round(5.0 + out / max(rate, 1.0), 1)

    def plan_chunks(self, mode: str, text: str) -> List[Dict[str, Any]]:
        """§2.7: `full` over xai_chunk_max_lines (80) lines or xai_chunk_max_est_out_tokens
        (12000) → line ranges, each with the full character list. [one item] = no split."""
        single = [{"ids": [], "text": text}]
        if mode != "full":
            return single
        try:
            payload = json.loads(text or "")
        except ValueError:
            return single
        if not isinstance(payload, dict) or not isinstance(payload.get("lines"), list):
            return single
        lines = payload["lines"]
        max_lines = max(1, int(self.settings.get("xai_chunk_max_lines") or 80))
        max_out = max(1000, int(self.settings.get("xai_chunk_max_est_out_tokens") or 12000))
        characters = payload.get("characters") or []

        def make(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
            return {"ids": [str(r.get("id") or "") for r in rows],
                    "text": dumps({"characters": characters, "lines": rows})}

        if len(lines) <= max_lines and int(self.estimate_tokens(mode, text).get("est_tokens_out") or 0) <= max_out:
            return single
        out: List[Dict[str, Any]] = []
        pending = [lines[i:i + max_lines] for i in range(0, len(lines), max_lines)]
        while pending:
            rows = pending.pop(0)
            chunk = make(rows)
            if len(rows) > 1 and int(self.estimate_tokens(mode, chunk["text"]).get("est_tokens_out") or 0) > max_out:
                half = len(rows) // 2
                pending[0:0] = [rows[:half], rows[half:]]
                continue
            out.append(chunk)
        return out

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
        return {"project": dict(zero), "session": dict(zero), "total": dict(zero), "daily": self.store.daily_usage(self._limit_day()),
                "possibly_spent_usd": 0.0, "possibly_spent_daily_usd": self.possibly_spent(None, day=self._limit_day())}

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
        maybe_p = float(usage.get("possibly_spent_usd") or 0)
        maybe_d = float(usage.get("possibly_spent_daily_usd") or 0)
        if project_limit is not None and usage["project"]["cost"] + maybe_p + extra_cost > float(project_limit):
            return "project"
        if daily_limit is not None and usage["daily"]["cost_usd"] + maybe_d + extra_cost > float(daily_limit):
            return "daily"
        return None

    def create_request(
        self,
        project_id: str,
        mode: str,
        text: str,
        selection_ids: Optional[List[str]] = None,
        confirm: bool = False,
        kind: Optional[str] = None,
        attempt: int = 1,
        retry_of: Optional[str] = None,
        force_confirm: bool = False,
        use_cache: bool = True,
        inline: bool = False,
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
        cached = self.store.find_xai_cache(project_id, input_hash, mode) if use_cache else None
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

        requires = bool(estimate["requires_confirmation"]) or bool(force_confirm)
        # fixes-10 J2: the same text while an identical ticket is still in flight → no second send
        in_flight = self._in_flight(project_id, input_hash, mode)
        if in_flight is not None:
            raise InFlight(self.ticket_view(project_id, in_flight))
        chunks = self.plan_chunks(mode, text)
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
        self.store.update_xai_log(
            project_id, log["id"], est_wait_s=estimate.get("est_wait_s"), attempt=int(attempt or 1),
            retry_of=retry_of, kind=kind or "request",
            transport="chunks" if len(chunks) > 1 else None,
            chunk_total=len(chunks) if len(chunks) > 1 else None,
        )
        if len(chunks) > 1:
            # §2.7: a long `full` scene → child tickets by line ranges, each persisted and paid
            # separately, run one after another; the parent shows «готово k из N».
            for i, chunk in enumerate(chunks):
                est_i = self.estimate_tokens(mode, chunk["text"])
                child = self.store.add_xai_log(
                    project_id, mode=mode, status=log["status"],
                    estimated_cost=est_i["est_cost_usd"], chars=est_i["chars"],
                    est_tokens_in=est_i["est_tokens_in"], est_tokens_out=est_i["est_tokens_out"],
                    model=self._model(), confirmed=False, requires_confirmation=requires,
                    confirmation_threshold=estimate["confirmation_threshold"], text_leaves_machine=True,
                    cache_hit=False, input_hash=None,
                    selection={"ids": chunk["ids"], "text": chunk["text"]}, warning=TEXT_LEAVES_WARNING,
                )
                self.store.update_xai_log(
                    project_id, child["id"], parent_ticket_id=log["id"], chunk_index=i + 1,
                    chunk_total=len(chunks), kind="chunk", attempt=int(attempt or 1),
                    est_wait_s=self.est_wait_s(est_i),
                )
        log = self.store.get_xai_log(project_id, log["id"])
        if requires and not confirm:
            raise ConfirmationRequired(self.ticket_view(project_id, log))
        return self.confirm(project_id, log["id"], inline=inline)

    # ------------------------------------------------------------------ tickets (pc-run-fixes-9)

    def ticket_dir(self, project_id: str, ticket_id: str) -> Path:
        return self.store.layout.project_dir(project_id) / "xai" / ticket_id

    def _in_flight(self, project_id: str, input_hash: str, mode: str) -> Optional[Dict[str, Any]]:
        if not input_hash:
            return None
        row = self.store.project_db(project_id).fetchone(
            "SELECT id FROM xai_request_logs WHERE input_hash=? AND mode=? AND status IN (%s) "
            "ORDER BY timestamp DESC LIMIT 1" % ",".join("?" for _ in ACTIVE),
            (input_hash, mode) + tuple(ACTIVE),
        )
        return self.store.get_xai_log(project_id, row["id"]) if row else None

    def _endpoint(self) -> Tuple[str, Dict[str, str]]:
        url = (self.settings.get("xai_base_url") or "https://api.x.ai/v1").rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        key = self.key_provider() if callable(self.key_provider) else None
        if key:
            headers["Authorization"] = "Bearer " + key
        return url, headers

    def _build_body(self, mode: str, text: str) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model": self._model(),
            "messages": [
                {"role": "system", "content": self._system_prompt(mode)},
                {"role": "user", "content": text},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": MARKUP_JSON_SCHEMA,
            },
        }
        effort = self._reasoning_effort()
        body["reasoning_effort"] = effort if effort and effort != "none" else "none"
        return body

    def _transport_mode(self) -> str:
        raw = str(self.settings.get("xai_transport_mode") or "deferred").strip().lower()
        return raw if raw in ("deferred", "stream") else "deferred"

    def _apply_mock_settings(self) -> None:
        delay = self.settings.get("xai_mock_delay_s")
        if delay is not None and isinstance(self.transport, MockTransport):
            self.transport.delay_s = float(delay)
        if isinstance(self.transport, MockTransport):
            self.transport.fail_submit = bool(self.settings.get("xai_mock_fail_submit"))

    def confirm(self, project_id: str, log_id: str, inline: bool = False) -> Dict[str, Any]:
        log = self.store.get_xai_log(project_id, log_id)
        if log["status"] == "rejected":
            raise ValueError("request was rejected")
        if log["status"] not in ("estimated", "pending_confirm"):
            # Already confirmed / in flight / finished: the same ticket, never a second paid call.
            return self.ticket_view(project_id, log)
        # Re-check limits at confirm time (possibly-spent tickets included, fixes-10 J1).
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
            return self.ticket_view(project_id, self.store.get_xai_log(project_id, log_id))
        key = self.key_provider() if callable(self.key_provider) else None
        if not key and not isinstance(self.transport, MockTransport):
            self.store.update_xai_log(
                project_id, log_id,
                status="error",
                error="ключ xAI не задан: сохраните его в data/secrets/xai_key или задайте переменную XAI_API_KEY. Запрос не отправлялся.",
                completed_at=utcnow_iso(),
            )
            return self.ticket_view(project_id, self.store.get_xai_log(project_id, log_id))
        now = utcnow_iso()
        # fixes-10 J2: atomic transition — of two concurrent confirms exactly one wins.
        if not self.store.claim_xai_log(project_id, log_id, ("estimated", "pending_confirm"), "queued",
                                        confirmed=True, confirmed_at=now):
            return self.ticket_view(project_id, self.store.get_xai_log(project_id, log_id))
        children = self.store.xai_children(project_id, log_id)
        for t in (children or [log]):
            tdir = self.ticket_dir(project_id, t["id"])
            body = self._build_body(t["mode"], (t.get("selection") or {}).get("text") or "")
            # §2.1: the request body (no headers, no key) on disk BEFORE anything is sent
            atomic_write_json(tdir / "request.json", body)
            fields = {"request_path": str((tdir / "request.json").relative_to(self.store.layout.project_dir(project_id)))}
            if children:
                self.store.claim_xai_log(project_id, t["id"], ("estimated", "pending_confirm"), "queued",
                                         confirmed=True, confirmed_at=now, **fields)
            else:
                self.store.update_xai_log(project_id, t["id"], **fields)
        self._dispatch(project_id, log_id, inline=inline)
        return self.ticket_view(project_id, self.store.get_xai_log(project_id, log_id))

    def _dispatch(self, project_id: str, ticket_id: str, inline: bool = False) -> None:
        if self.worker is None or inline:
            self.process_ticket(project_id, ticket_id, threading.Event())
        else:
            self.worker.enqueue(project_id, ticket_id)

    def process_ticket(self, project_id: str, ticket_id: str, stop: threading.Event) -> None:
        """The ticket state machine (worker thread; also used inline by the auto-expand pass)."""
        self._apply_mock_settings()
        log = self.store.get_xai_log(project_id, ticket_id)
        children = self.store.xai_children(project_id, ticket_id)
        if children:
            if log["status"] == "queued":
                self.store.update_xai_log(project_id, ticket_id, status="waiting", sent_at=utcnow_iso())
            for child in children:
                if stop.is_set():
                    return
                if child["status"] in ACTIVE:
                    self.process_ticket(project_id, child["id"], stop)
                self._update_parent(project_id, ticket_id)
            self._update_parent(project_id, ticket_id)
            return
        if log["status"] == "queued":
            self._send(project_id, log)
            log = self.store.get_xai_log(project_id, ticket_id)
        if log["status"] in ("submitted", "waiting") and log.get("xai_request_id"):
            self._poll(project_id, log, stop)
            log = self.store.get_xai_log(project_id, ticket_id)
        if log["status"] == "received":
            self.finish_from_raw(project_id, ticket_id)
        if log.get("parent_ticket_id"):
            self._update_parent(project_id, log["parent_ticket_id"])

    def _send(self, project_id: str, log: Dict[str, Any]) -> None:
        tid = log["id"]
        tdir = self.ticket_dir(project_id, tid)
        try:
            body = json.loads((tdir / "request.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = self._build_body(log["mode"], (log.get("selection") or {}).get("text") or "")
        url, headers = self._endpoint()
        mode = self._transport_mode()
        use_stream = mode == "stream" and hasattr(self.transport, "stream_chat")
        use_deferred = not use_stream and hasattr(self.transport, "submit_deferred")
        transport_name = "stream" if use_stream else ("deferred" if use_deferred else "sync")
        # the paid call happens only for the caller that moved queued → sending
        if not self.store.claim_xai_log(project_id, tid, ("queued",), "sending", sent_at=utcnow_iso(), transport=transport_name):
            return
        raw_path = tdir / "raw.json"
        rel_raw = str(raw_path.relative_to(self.store.layout.project_dir(project_id)))
        try:
            if use_deferred:
                rid = self.transport.submit_deferred(url, headers, body)
                # rule 2: the request id and `submitted` in one UPDATE, committed before the first poll
                self.store.update_xai_log(project_id, tid, status="submitted", xai_request_id=rid)
                return
            if use_stream:
                beat = lambda: self.store.update_xai_log(project_id, tid, last_poll_at=utcnow_iso(), status="waiting")  # noqa: E731
                payload = self.transport.stream_chat(url, headers, body, tdir / "raw.stream.jsonl", beat)
                atomic_write_json(raw_path, payload)
            else:
                response = self.transport.post_chat(url, headers, body)
                payload = response.json()
                if response.status_code >= 400:
                    raise XAIHTTPError(response.status_code, payload)
                atomic_write_json(raw_path, payload)
        except XAIHTTPError as exc:
            # A definite HTTP answer: xAI did not take the request (nothing to fetch later).
            self.store.update_xai_log(
                project_id, tid, status="error", error=_http_status_error(exc.status_code, exc.payload),
                completed_at=utcnow_iso())
            return
        except Exception as exc:  # noqa: BLE001
            # §2.5: the connection broke before a request id — the call MAY have been accepted
            # and paid. Never resent automatically; counted as «possibly spent» (J1).
            self.store.update_xai_log(
                project_id, tid, status="transport_error_unknown", spend_state="possible",
                error="%s (%s)" % (MSG_UNKNOWN, _safe_transport_error(exc)), completed_at=utcnow_iso())
            return
        self.store.update_xai_log(project_id, tid, status="received", raw_path=rel_raw, last_poll_at=utcnow_iso())

    def _poll(self, project_id: str, log: Dict[str, Any], stop: threading.Event) -> None:
        tid = log["id"]
        rid = log["xai_request_id"]
        tdir = self.ticket_dir(project_id, tid)
        raw_path = tdir / "raw.json"
        rel_raw = str(raw_path.relative_to(self.store.layout.project_dir(project_id)))
        url, _ = self._endpoint()
        poll_url = deferred_poll_url(url, rid)
        sent = _parse_iso(log.get("sent_at")) or self.now()
        ttl = timedelta(hours=float(self.settings.get("xai_deferred_ttl_h") or 24))
        backoff = Backoff(first=float(self.settings.get("xai_poll_first_s") or 0.0),
                          initial=float(self.settings.get("xai_poll_initial_s") or 2.0),
                          maximum=float(self.settings.get("xai_poll_max_s") or 30.0))
        state = {"404": 0}

        def poll() -> Optional[str]:
            _, headers = self._endpoint()  # the key is read per poll, never stored
            code = self.transport.poll_deferred(poll_url, headers, raw_path)
            self.store.project_db(project_id).execute(
                "UPDATE xai_request_logs SET last_poll_at=?, poll_count=COALESCE(poll_count,0)+1, "
                "status=CASE WHEN status='submitted' THEN 'waiting' ELSE status END WHERE id=?",
                (utcnow_iso(), tid))
            if code == 200:
                return "received"
            if code in (404, 410):
                state["404"] += 1
                return "gone" if state["404"] >= 3 else None
            return None

        def on_err(exc: BaseException) -> None:
            self.store.project_db(project_id).execute(
                "UPDATE xai_request_logs SET last_poll_at=?, poll_count=COALESCE(poll_count,0)+1, "
                "status=CASE WHEN status='submitted' THEN 'waiting' ELSE status END WHERE id=?",
                (utcnow_iso(), tid))

        outcome = poll_until(poll, stop=stop, backoff=backoff,
                             deadline_passed=lambda: self.now() - sent > ttl, on_network_error=on_err)
        if outcome == "received":
            self.store.update_xai_log(project_id, tid, status="received", raw_path=rel_raw)
        elif outcome in ("expired", "gone"):
            self.store.update_xai_log(
                project_id, tid, status="expired", spend_state="possible", completed_at=utcnow_iso(),
                error="xAI больше не отдаёт этот ответ (прошло 24 ч или он уже был забран). "
                      "Запрос мог быть оплачен — проверьте console.x.ai → Usage.")

    def finish_from_raw(self, project_id: str, ticket_id: str, reparse: bool = False) -> Dict[str, Any]:
        """fixes-10 J3: raw on disk → usage/cost recorded → only then JSON, diff, coverage.

        Makes no network call. An exception in diff/coverage → ``parse_error`` (usage already
        counted); ``/reparse`` runs this again from the same raw.json.
        """
        log = self.store.get_xai_log(project_id, ticket_id)
        pdir = self.store.layout.project_dir(project_id)
        raw_path = pdir / (log.get("raw_path") or str((self.ticket_dir(project_id, ticket_id) / "raw.json").relative_to(pdir)))
        try:
            raw_text = raw_path.read_text(encoding="utf-8")
        except OSError as exc:
            return self.store.update_xai_log(project_id, ticket_id, status="parse_error",
                                             error="сохранённый ответ xAI не найден: %s" % exc)
        try:
            payload = json.loads(raw_text)
        except ValueError:
            payload = None
        usage_block = (payload or {}).get("usage") if isinstance(payload, dict) else None
        if not log.get("usage_json") and log.get("spend_state") is None:
            if usage_block:
                parts = usage_token_parts(usage_block)
                total_tokens = int(usage_block.get("total_tokens") or (parts["prompt_tokens"] + parts["completion_tokens"] + parts["reasoning_tokens"]))
                cost = cost_from_usage(usage_block, table=self._table(), model=self._model(), batch=self._batch())
                self.store.update_xai_log(
                    project_id, ticket_id, usage_json=usage_block, prompt_tokens=parts["prompt_tokens"],
                    completion_tokens=parts["completion_tokens"], total_tokens=total_tokens, actual_cost=cost)
                self.store.bump_xai_usage(project_id, total_tokens, cost, self._limit_day())
            else:
                # A 200 without usage (HTML from a proxy, cut body): paid, amount unknown.
                self.store.update_xai_log(project_id, ticket_id, spend_state="possible")
        content: Any = ""
        if isinstance(payload, dict):
            try:
                content = payload["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                content = dumps(payload)
        else:
            content = raw_text
        try:
            parsed = _try_parse_json(content) if isinstance(content, str) else content
            if not _is_markup_payload(parsed):
                excerpt = (content if isinstance(content, str) else dumps(content))[:400]
                raise _ParseFailure("модель вернула невалидный JSON: %s" % excerpt)
            log_now = self.store.get_xai_log(project_id, ticket_id)
            selection = log_now.get("selection") or {}
            result = {"raw_text": content, "parsed": parsed, "diff": self._build_diff(project_id, selection, parsed)}
            if log_now.get("mode") in {"full", "expand"}:
                self._attach_coverage(project_id, log_now, result)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc) if isinstance(exc, _ParseFailure) else "ошибка разбора ответа xAI: %s" % _safe_transport_error(exc)
            return self.store.update_xai_log(
                project_id, ticket_id, status="parse_error", error=msg[:600], confirmed=True,
                result={"raw_text": content if isinstance(content, str) else dumps(content), "parsed": None, "diff": []},
                completed_at=utcnow_iso())
        return self.store.update_xai_log(
            project_id, ticket_id, status="sent", error=None, confirmed=True, result=result, completed_at=utcnow_iso())

    def reparse(self, project_id: str, ticket_id: str) -> Dict[str, Any]:
        log = self.store.get_xai_log(project_id, ticket_id)
        if log["status"] not in ("parse_error", "sent", "received"):
            raise ValueError("разобрать заново можно только полученный ответ (статус %s)" % log["status"])
        self.finish_from_raw(project_id, ticket_id, reparse=True)
        if log.get("parent_ticket_id"):
            self._update_parent(project_id, log["parent_ticket_id"])
        return self.ticket_view(project_id, self.store.get_xai_log(project_id, ticket_id))

    def check(self, project_id: str, ticket_id: str) -> Dict[str, Any]:
        """«Проверить ответ»: poll again (free) when a request id exists; else point to console.x.ai."""
        log = self.store.get_xai_log(project_id, ticket_id)
        if log.get("xai_request_id") and log["status"] in ("transport_error_unknown", "expired", "submitted", "waiting"):
            self.store.update_xai_log(project_id, ticket_id, status="waiting", error=None, completed_at=None)
            self._dispatch(project_id, ticket_id)
            return dict(self.ticket_view(project_id, self.store.get_xai_log(project_id, ticket_id)), console_url=None)
        return dict(self.ticket_view(project_id, log), console_url=CONSOLE_USAGE_URL)

    def retry(self, project_id: str, ticket_id: str, confirm: bool = False) -> Dict[str, Any]:
        """«Повторить (≈$X, нужно подтверждение)»: a NEW ticket (attempt+1) through the price dialog."""
        log = self.store.get_xai_log(project_id, ticket_id)
        if log["status"] in ACTIVE:
            raise InFlight(self.ticket_view(project_id, log))
        sel = log.get("selection") or {}
        return self.create_request(
            project_id, log["mode"], sel.get("text") or "", sel.get("ids") or None, confirm=confirm,
            attempt=int(log.get("attempt") or 1) + 1, retry_of=ticket_id, force_confirm=True, use_cache=False)

    def settle(self, project_id: str, ticket_id: str, charged_usd: float) -> Dict[str, Any]:
        """fixes-10 J1: the user checked console.x.ai — the possible spend becomes the real one."""
        log = self.store.get_xai_log(project_id, ticket_id)
        if log.get("spend_state") != "possible":
            raise ValueError("у этого запроса нет «возможной траты»")
        charged = max(0.0, float(charged_usd))
        self.store.update_xai_log(project_id, ticket_id, spend_state="settled", actual_cost=charged, settled_at=utcnow_iso())
        if charged > 0:
            self.store.bump_xai_usage(project_id, 0, charged, self._limit_day())
        return self.ticket_view(project_id, self.store.get_xai_log(project_id, ticket_id))

    def _update_parent(self, project_id: str, parent_id: str) -> None:
        from localplaytts.xai.coverage import coverage_of_diff, coverage_warning, thresholds

        parent = self.store.get_xai_log(project_id, parent_id)
        if parent["status"] in ("accepted", "rejected"):
            return
        children = self.store.xai_children(project_id, parent_id)
        done = [c for c in children if c["status"] in ("sent", "cached", "accepted", "partial")]
        failed = [c for c in children if c["status"] not in ACTIVE and c not in done]
        pending = [c for c in children if c["status"] in ACTIVE]
        tokens = sum(int(c.get("total_tokens") or 0) for c in children)
        cost = sum(float(c.get("actual_cost") or 0) for c in children)
        fields: Dict[str, Any] = {
            "prompt_tokens": sum(int(c.get("prompt_tokens") or 0) for c in children),
            "completion_tokens": sum(int(c.get("completion_tokens") or 0) for c in children),
            "total_tokens": tokens, "actual_cost": round(cost, 6) if (done or failed) else None,
            "last_poll_at": utcnow_iso(),
        }
        if pending:
            fields["status"] = "waiting"
        else:
            diff: List[Dict[str, Any]] = []
            for c in done:
                diff.extend(((c.get("result") or {}).get("diff")) or [])
            limits = thresholds(self.settings)
            cov = coverage_of_diff(diff)
            result = {
                "diff": diff, "coverage": cov, "coverage_thresholds": limits,
                "coverage_warning": coverage_warning(cov, limits) if parent.get("mode") == "full" else None,
                "chunks": [{"id": c["id"], "index": c.get("chunk_index"), "status": c["status"], "error": c.get("error")} for c in children],
            }
            fields.update(result=result, completed_at=utcnow_iso())
            if not failed:
                fields["status"] = "sent"
            elif done:
                fields["status"] = "partial"
                fields["error"] = "готово %d из %d частей; не получилось: %s" % (
                    len(done), len(children), ", ".join(str(c.get("chunk_index")) for c in failed))
            else:
                fields["status"] = "error"
                fields["error"] = "ни одна часть не готова: %s" % ((failed[0].get("error") or "")[:300])
        self.store.update_xai_log(project_id, parent_id, **fields)

    def ticket_view(self, project_id: str, log: Dict[str, Any]) -> Dict[str, Any]:
        """The ticket for the API/UI: progress, elapsed time, chunks k/N, a Russian status line."""
        view = dict(log)
        view["project_id"] = project_id
        start = _parse_iso(log.get("sent_at")) or _parse_iso(log.get("confirmed_at"))
        end = _parse_iso(log.get("completed_at")) if log.get("status") not in ACTIVE else None
        view["elapsed_s"] = round(((end or self.now()) - start).total_seconds(), 1) if start else None
        view["active"] = log.get("status") in ACTIVE
        view["raw_saved"] = bool(log.get("raw_path"))
        view["possibly_spent_usd"] = float(log.get("estimated_cost") or 0) if log.get("spend_state") == "possible" else 0.0
        if log.get("transport") == "chunks":
            children = self.store.xai_children(project_id, log["id"])
            view["chunks_done"] = sum(1 for c in children if c["status"] in ("sent", "cached", "accepted", "partial"))
            view["chunks_failed"] = sum(1 for c in children if c["status"] not in ACTIVE and c["status"] not in ("sent", "cached", "accepted", "partial"))
            view["chunk_total"] = len(children)
            view["children"] = [
                {"id": c["id"], "chunk_index": c.get("chunk_index"), "status": c["status"],
                 "possibly_spent_usd": float(c.get("estimated_cost") or 0) if c.get("spend_state") == "possible" else 0.0}
                for c in children]
            view["possibly_spent_usd"] = sum(ch["possibly_spent_usd"] for ch in view["children"])
            current = next((c for c in children if c["status"] in ACTIVE), None)
            view["chunk_index"] = (current or {}).get("chunk_index") or (len(children) if children else None)
        view["status_text"] = status_text(view)
        return view

    def now(self) -> datetime:
        return self.clock() if self.clock else datetime.now(timezone.utc)

    def resume(self) -> List[str]:
        """Startup: every unfinished ticket continues (§2.2 rule 4). Never resends a paid call."""
        resumed: List[str] = []
        for proj in self.store.list_projects(include_deleted=False):
            pid = proj["id"]
            try:
                tickets = self.store.list_xai_tickets(pid, ACTIVE)
            except Exception:  # noqa: BLE001
                continue
            for t in tickets:
                if t["status"] == "sending" and not t.get("xai_request_id") and t.get("transport") != "chunks":
                    # it died between POST and the answer: the call may have been accepted
                    self.store.update_xai_log(
                        pid, t["id"], status="transport_error_unknown", spend_state="possible",
                        error=MSG_UNKNOWN + " (API перезапущен во время отправки)", completed_at=utcnow_iso())
                    if t.get("parent_ticket_id"):
                        self._update_parent(pid, t["parent_ticket_id"])
                    continue
                if t["status"] == "sending":
                    self.store.update_xai_log(pid, t["id"], status="submitted")
            for t in self.store.list_xai_tickets(pid, ACTIVE):
                parent = t.get("parent_ticket_id")
                if parent:
                    try:
                        if self.store.get_xai_log(pid, parent)["status"] in ACTIVE:
                            continue  # the parent's run continues it
                    except KeyError:
                        pass
                resumed.append(t["id"])
                self._dispatch(pid, t["id"])
        return resumed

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
            # pc9 §2.5 / fixes-10: a separate ticket that waits for ITS OWN price confirmation —
            # never sent by itself.
            pending = None
            if not est.get("limit_block"):
                try:
                    self.create_request(project_id, "expand", text, sparse, confirm=False, kind="auto_expand", force_confirm=True)
                except ConfirmationRequired as cr:
                    pending = cr.log
                except Exception:  # noqa: BLE001
                    pending = None
            result["coverage_warning"] = warning + " Автодорасширение не запущено: нужна отдельная оценка цены ($%.4f)." % est["est_cost_usd"]
            if pending:
                result["expand_pending_id"] = pending.get("id")
            return
        try:
            # below the threshold (as before): one separate ticket, run right here, never retried
            second = self.create_request(project_id, "expand", text, sparse, confirm=True, kind="auto_expand", inline=True)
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
            current = None
            try:
                current = self.store.get_line(project_id, line_id)
            except KeyError:
                current = None
            original_text = (current or {}).get("original_text") or item.get("original") or ""
            marked = accept_marked_text(
                original_text, item.get("proposed"),
                line_type=line_type or (current or {}).get("line_type"),
                stage_note=item.get("stage_note"),
            )
            if marked is None:
                continue
            if not str(marked).strip() and (original_text or "").strip() and is_non_speech(
                line_type or (current or {}).get("line_type"), original_text
            ):
                marked = original_text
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
            current_type = (current or {}).get("line_type")
            protected = is_non_speech(current_type, original_text) or is_non_speech(sanitized.line_type, original_text)
            if protected:
                from localplaytts.xai.protect import restore_non_speech_text
                proposed = restore_non_speech_text(
                    original_text, sanitized.marked_text, sanitized.stage_note, current_type or sanitized.line_type)
                sanitized.text_changed = False
                sanitized.rejected = False
            entry_for_char = dict(entry)
            if sanitized.character and not (entry_for_char.get("character") or entry_for_char.get("character_id")):
                entry_for_char["character"] = sanitized.character
            new_cid = self._resolve_character_id(project_id, entry_for_char, current)
            old_cid = (current or {}).get("character_id")
            char_changed = bool((new_cid and new_cid != old_cid) or (
                sanitized.character and not old_cid
            ))
            splits = entry.get("splits") if isinstance(entry.get("splits"), list) else []
            changed = False if protected else (
                (original != proposed) or char_changed or bool(splits) or sanitized.rejected)
            item = {
                "line_id": line_id,
                "original": original,
                "proposed": proposed,
                "changed": changed,
                "protected": protected,
                "character_id": new_cid,
                "original_character_id": old_cid,
                "character_changed": char_changed,
                "proposed_character": sanitized.character,
                "proposed_line_type": sanitized.line_type if not protected else (current_type or sanitized.line_type),
                "stage_note": sanitized.stage_note,
                "warnings": [] if protected else sanitized.warnings,
                "unknown_tags": sanitized.unknown_tags,
                "text_changed": False if protected else sanitized.text_changed,
                "rejected": False if protected else sanitized.rejected,
                "applyable": (not sanitized.rejected) and not protected,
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
