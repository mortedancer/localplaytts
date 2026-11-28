"""xAI transports (pc-run-fixes-9: every call is a persisted ticket).

Protocol used by the ticket worker (``localplaytts.xai.tickets``):

* ``submit_deferred(url, headers, body) -> request_id`` — POST /v1/chat/completions with
  ``"deferred": true``; xAI answers at once with ``{"request_id": ...}``. This is the ONLY paid
  call of a ticket.
* ``poll_deferred(url, headers, raw_path) -> status`` — GET /v1/chat/deferred-completion/{id}:
  202 = still being generated (free), 200 = the completion: the body is streamed to
  ``raw_path + ".tmp"``, fsynced and renamed to ``raw_path`` BEFORE anything parses it
  (the result can be fetched exactly once).
* ``stream_chat(url, headers, body, jsonl_path, heartbeat) -> completion dict`` — fallback
  (setting ``xai_transport_mode=stream``): SSE with a 900 s read timeout *between chunks*; every
  chunk is appended to ``raw.stream.jsonl`` as it arrives.
* ``post_chat`` — legacy synchronous call, kept for injected test fakes only.

There is no short timeout anywhere: the old hard-coded 120 s (incident 28.11.2026, a paid
950-line answer lost to ``ReadTimeout``) is gone. The key is passed per call and never logged.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, Optional, Protocol, Tuple

#: SSE fallback: connect / read-between-chunks / write / pool (seconds)
STREAM_TIMEOUTS = {"connect": 30.0, "read": 900.0, "write": 120.0, "pool": 30.0}
#: submit / poll: short connect, long read — never below 600 s
SUBMIT_TIMEOUTS = {"connect": 30.0, "read": 600.0, "write": 120.0, "pool": 30.0}


class ChatResponse:
    def __init__(self, json_data: Dict[str, Any], status_code: int = 200):
        self._json = json_data
        self.status_code = status_code

    def json(self) -> Dict[str, Any]:
        return self._json


class XAIHTTPError(Exception):
    """xAI answered with an HTTP error status (a definite answer — the request was not taken)."""

    def __init__(self, status_code: int, payload: Any = None):
        super().__init__("HTTP %s" % status_code)
        self.status_code = int(status_code)
        self.payload = payload


class StreamGapTimeout(Exception):
    """No SSE chunk for longer than the read timeout."""


class Transport(Protocol):
    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        ...


from localplaytts.paid.journal import atomic_write_chunks  # noqa: E402  (tmp → fsync → rename)


def deferred_poll_url(chat_url: str, request_id: str) -> str:
    base = chat_url.rsplit("/chat/completions", 1)[0]
    return "%s/chat/deferred-completion/%s" % (base, request_id)


def consume_sse(lines: Iterable[str], jsonl_path: Path, heartbeat: Optional[Callable[[], None]] = None,
                clock: Callable[[], float] = time.monotonic, read_timeout_s: float = STREAM_TIMEOUTS["read"]) -> Dict[str, Any]:
    """Rebuild a chat.completion from SSE ``data:`` lines; append each chunk to ``jsonl_path``.

    ``read_timeout_s`` counts the gap between chunks (like httpx's read timeout); a fake
    iterator with an injected ``clock`` exercises it in tests.
    """
    jsonl_path = Path(jsonl_path)
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    content: list = []
    usage: Dict[str, Any] = {}
    last_id = None
    model = None
    last = clock()
    with open(jsonl_path, "a", encoding="utf-8") as fh:
        for raw in lines:
            now = clock()
            if now - last > read_timeout_s:
                raise StreamGapTimeout("no xAI stream data for %.0f s" % (now - last))
            last = now
            line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            fh.write(data + "\n")
            fh.flush()
            os.fsync(fh.fileno())
            if heartbeat:
                heartbeat()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            last_id = obj.get("id") or last_id
            model = obj.get("model") or model
            for ch in obj.get("choices") or []:
                delta = ch.get("delta") or {}
                if delta.get("content"):
                    content.append(delta["content"])
            if obj.get("usage"):
                usage = obj["usage"]
    return {
        "id": last_id, "model": model, "object": "chat.completion",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "".join(content)}}],
        "usage": usage,
    }


class HttpxTransport:
    """Real HTTP transport. Not used in tests (the offline guard blocks *.x.ai). Key passed per
    call, never logged. No short timeouts: submit/poll read 600 s, stream 900 s between chunks."""

    def __init__(self, client: Any):
        self.client = client

    @staticmethod
    def _timeout(spec: Dict[str, float]):
        import httpx
        return httpx.Timeout(connect=spec["connect"], read=spec["read"], write=spec["write"], pool=spec["pool"])

    @staticmethod
    def _guard(url: str) -> None:
        from localplaytts.tts import runpod_guard
        runpod_guard.check_xai_url(url)

    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        self._guard(url)
        response = self.client.post(url, headers=headers, json=json_body, timeout=self._timeout(STREAM_TIMEOUTS))
        return ChatResponse(response.json(), status_code=response.status_code)

    def submit_deferred(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> str:
        self._guard(url)
        body = dict(json_body, deferred=True)
        response = self.client.post(url, headers=headers, json=body, timeout=self._timeout(SUBMIT_TIMEOUTS))
        try:
            payload = response.json()
        except ValueError:
            payload = response.text[:400]
        if response.status_code >= 400:
            raise XAIHTTPError(response.status_code, payload)
        rid = isinstance(payload, dict) and payload.get("request_id")
        if not rid:
            raise XAIHTTPError(response.status_code, "the xAI response has no request_id")
        return str(rid)

    def poll_deferred(self, url: str, headers: Dict[str, str], raw_path: Path) -> int:
        self._guard(url)
        self.last_poll_body = ""
        with self.client.stream("GET", url, headers=headers, timeout=self._timeout(SUBMIT_TIMEOUTS)) as response:
            if response.status_code == 200:
                atomic_write_chunks(Path(raw_path), response.iter_bytes())
                return 200
            response.read()
            body = response.text or ""
            self.last_poll_body = body[:400]
            if 200 < response.status_code < 300 and '"choices"' in body:
                # defensive (xai-degen-fix): a 2xx other than 200 that already carries the completion
                atomic_write_chunks(Path(raw_path), [response.content])
                return 200
            return int(response.status_code)

    def stream_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any], jsonl_path: Path,
                    heartbeat: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
        self._guard(url)
        body = dict(json_body, stream=True, stream_options={"include_usage": True})
        with self.client.stream("POST", url, headers=headers, json=body, timeout=self._timeout(STREAM_TIMEOUTS)) as response:
            if response.status_code >= 400:
                response.read()
                raise XAIHTTPError(response.status_code, response.text[:400])
            return consume_sse(response.iter_lines(), jsonl_path, heartbeat)


class MockTransport:
    """Injectable mock. Tests must use this (or another fake), never a live client.

    It speaks the deferred protocol too: ``submit_deferred`` runs the handler (one paid call,
    recorded in ``calls``) and keeps the answer; ``poll_deferred`` answers 202 until
    ``delay_s`` (clock) or ``ready_after_polls`` is reached, then 200 with the stored answer.
    ``fail_polls`` raises a network error on the first N polls. ``stream_chat`` replays the
    answer as SSE chunks.
    """

    def __init__(self, handler: Callable[[str, Dict[str, str], Dict[str, Any]], Dict[str, Any]],
                 delay_s: float = 0.0, ready_after_polls: int = 0, fail_polls: int = 0,
                 clock: Callable[[], float] = time.monotonic):
        self.handler = handler
        self.calls = []
        self.polls = 0
        self.delay_s = float(delay_s)
        self.ready_after_polls = int(ready_after_polls)
        self.fail_polls = int(fail_polls)
        self.clock = clock
        # e2e only: every deferred submit "loses" its answer (read error after the POST).
        self.fail_submit = False
        # tests: every poll answers this HTTP status (e.g. 400) and ``last_poll_body``
        self.poll_status: Optional[int] = None
        self.last_poll_body = ""
        self._pending: Dict[str, Tuple[float, Dict[str, Any], int]] = {}
        self._fetched: set = set()

    def _record(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> None:
        # Do not store Authorization headers — they may contain a key.
        safe_headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
        self.calls.append({"url": url, "headers": safe_headers, "json": json_body})

    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        self._record(url, headers, json_body)
        payload = self.handler(url, headers, json_body)
        status = int(payload.pop("_status", 200)) if isinstance(payload, dict) else 200
        return ChatResponse(payload, status_code=status)

    def submit_deferred(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> str:
        self._record(url, headers, json_body)
        if self.fail_submit:
            raise ConnectionResetError("mock: connection reset after the POST (outcome unknown)")
        payload = self.handler(url, headers, json_body)
        status = int(payload.pop("_status", 200)) if isinstance(payload, dict) else 200
        if status >= 400:
            raise XAIHTTPError(status, payload)
        rid = "mock-req-%d" % len(self.calls)
        self._pending[rid] = (self.clock(), payload, 0)
        return rid

    def poll_deferred(self, url: str, headers: Dict[str, str], raw_path: Path) -> int:
        self.polls += 1
        if self.fail_polls > 0:
            self.fail_polls -= 1
            import httpx
            raise httpx.ReadError("mock: connection reset while polling")
        if self.poll_status is not None:
            return int(self.poll_status)
        rid = url.rstrip("/").rsplit("/", 1)[-1]
        if rid in self._fetched:
            return 404  # xAI: a deferred result can be fetched exactly once
        if rid not in self._pending:
            return 404
        started, payload, n = self._pending[rid]
        n += 1
        self._pending[rid] = (started, payload, n)
        if n <= self.ready_after_polls or self.clock() - started < self.delay_s:
            return 202
        body = payload if isinstance(payload, (bytes, str)) else json.dumps(payload, ensure_ascii=False)
        atomic_write_chunks(Path(raw_path), [body.encode("utf-8") if isinstance(body, str) else body])
        self._fetched.add(rid)
        del self._pending[rid]
        return 200

    def stream_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any], jsonl_path: Path,
                    heartbeat: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
        self._record(url, headers, json_body)
        payload = self.handler(url, headers, json_body)
        status = int(payload.pop("_status", 200)) if isinstance(payload, dict) else 200
        if status >= 400:
            raise XAIHTTPError(status, payload)
        return consume_sse(sse_lines_from_completion(payload), jsonl_path, heartbeat)


def sse_lines_from_completion(payload: Dict[str, Any], piece: int = 400) -> Iterator[str]:
    """Split a chat.completion into SSE ``data:`` lines (mock / tests)."""
    try:
        content = payload["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        content = ""
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    for i in range(0, max(len(content), 1), piece):
        yield "data: " + json.dumps({"id": payload.get("id"), "choices": [{"index": 0, "delta": {"content": content[i:i + piece]}}]}, ensure_ascii=False)
    yield "data: " + json.dumps({"id": payload.get("id"), "choices": [], "usage": payload.get("usage") or {}})
    yield "data: [DONE]"
