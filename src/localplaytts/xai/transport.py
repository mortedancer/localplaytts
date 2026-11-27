from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Protocol


class ChatResponse:
    def __init__(self, json_data: Dict[str, Any], status_code: int = 200):
        self._json = json_data
        self.status_code = status_code

    def json(self) -> Dict[str, Any]:
        return self._json


class Transport(Protocol):
    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        ...


class HttpxTransport:
    """Real HTTP transport. Not used in tests. Key is passed per call, never logged."""

    def __init__(self, client: Any):
        self.client = client

    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        response = self.client.post(url, headers=headers, json=json_body, timeout=120.0)
        return ChatResponse(response.json(), status_code=response.status_code)


class MockTransport:
    """Injectable mock. Tests must use this (or another fake), never a live client."""

    def __init__(self, handler: Callable[[str, Dict[str, str], Dict[str, Any]], Dict[str, Any]]):
        self.handler = handler
        self.calls = []

    def post_chat(self, url: str, headers: Dict[str, str], json_body: Dict[str, Any]) -> ChatResponse:
        # Do not store Authorization headers — they may contain a key.
        safe_headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
        self.calls.append({"url": url, "headers": safe_headers, "json": json_body})
        payload = self.handler(url, headers, json_body)
        status = int(payload.pop("_status", 200)) if isinstance(payload, dict) else 200
        return ChatResponse(payload, status_code=status)
