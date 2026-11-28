"""Hard offline guard for Runpod (tests, e2e servers, box runners): no live call, ever.

``LOCALPLAYTTS_RUNPOD_OFFLINE=1`` (set by tests/conftest.py, the Playwright webServers and the
box runners) means:

* the Runpod backend always uses MockRunpodTransport and the api_base is forced to a
  localhost address (:data:`MOCK_API_BASE`), whatever the settings say;
* the real HTTP transport refuses any non-loopback URL (:class:`RunpodBlockedError`);
* the process-wide socket guard (:func:`install_socket_guard`, installed by create_app() and
  by the pytest session) makes every DNS lookup / connection to ``*.runpod.ai`` / ``*.runpod.io``
  raise — whatever HTTP client is used — and records the attempt in :data:`attempts`
  (pytest fails the test that made one);
* RUNPOD_* variables from ``.env`` are not loaded (``__main__.load_dotenv``) and the env key
  RUNPOD_API_KEY is ignored.
"""
from __future__ import annotations

import os
import re
import socket
import threading
from typing import List
from urllib.parse import urlsplit

OFFLINE_ENV = "LOCALPLAYTTS_RUNPOD_OFFLINE"
MOCK_API_BASE = "http://127.0.0.1:9/v2"  # discard port; the mock transport never opens it
BLOCKED_HOST_RE = re.compile(r"(^|\.)runpod\.(ai|io|net)\.?$", re.IGNORECASE)
LOOPBACK = {"127.0.0.1", "localhost", "::1", ""}

#: every blocked attempt (host or URL), newest last
attempts: List[str] = []
_lock = threading.Lock()
_installed = False


class RunpodBlockedError(OSError):
    """An outbound Runpod call was attempted while offline (tests / e2e / box runners)."""


# --- pc-run-fixes-9: the same hard guard for xAI -------------------------------------------------
#: ``LOCALPLAYTTS_XAI_OFFLINE=1`` (tests/conftest.py, the Playwright runners): every DNS lookup /
#: connection to ``*.x.ai`` raises and is recorded in :data:`xai_attempts`; the real xAI HTTP
#: transport refuses any non-loopback URL.
XAI_OFFLINE_ENV = "LOCALPLAYTTS_XAI_OFFLINE"
XAI_HOST_RE = re.compile(r"(^|\.)x\.ai\.?$", re.IGNORECASE)
xai_attempts: List[str] = []


class XAIBlockedError(OSError):
    """An outbound xAI call was attempted while offline (tests / e2e / box runners)."""


def xai_offline() -> bool:
    return (os.environ.get(XAI_OFFLINE_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def is_xai_host(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return isinstance(host, str) and bool(XAI_HOST_RE.search(host.strip()))


def _xai_blocked(host: object) -> bool:
    if is_xai_host(host) and xai_offline():
        with _lock:
            xai_attempts.append(str(host))
        return True
    return False


def check_xai_url(url: str) -> None:
    """While xAI is offline: raise for any non-loopback URL (api.x.ai included)."""
    host = (urlsplit(url).hostname or "").lower()
    if xai_offline() and host not in LOOPBACK:
        with _lock:
            xai_attempts.append(url)
        raise XAIBlockedError("xAI offline guard: outbound call to %s blocked (%s=1)" % (host, XAI_OFFLINE_ENV))


def offline() -> bool:
    return (os.environ.get(OFFLINE_ENV) or "").strip().lower() in ("1", "true", "yes", "on")


def _record(what: str) -> None:
    with _lock:
        attempts.append(what)


def is_blocked_host(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return isinstance(host, str) and bool(BLOCKED_HOST_RE.search(host.strip()))


def check_url(url: str) -> None:
    """While offline: raise for any non-loopback URL (api.runpod.ai included)."""
    host = (urlsplit(url).hostname or "").lower()
    if offline() and host not in LOOPBACK:
        _record(url)
        raise RunpodBlockedError("Runpod offline guard: outbound call to %s blocked (%s=1)" % (host, OFFLINE_ENV))


def install_socket_guard() -> None:
    """Block DNS/connect to *.runpod.ai|io|net (and *.x.ai while xAI is offline) in this process
    (any HTTP client). Idempotent."""
    global _installed
    with _lock:
        if _installed:
            return
        _installed = True
    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection

    def guarded_getaddrinfo(host, *args, **kwargs):
        if _xai_blocked(host):
            raise XAIBlockedError("xAI offline guard: DNS lookup of %s blocked" % host)
        if is_blocked_host(host):
            _record(str(host))
            raise RunpodBlockedError("Runpod offline guard: DNS lookup of %s blocked" % host)
        return real_getaddrinfo(host, *args, **kwargs)

    def guarded_create_connection(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) and address else ""
        if _xai_blocked(host):
            raise XAIBlockedError("xAI offline guard: connection to %s blocked" % host)
        if is_blocked_host(host):
            _record(str(host))
            raise RunpodBlockedError("Runpod offline guard: connection to %s blocked" % host)
        return real_create_connection(address, *args, **kwargs)

    socket.getaddrinfo = guarded_getaddrinfo
    socket.create_connection = guarded_create_connection


def is_runpod_env_key(key: str) -> bool:
    return key.startswith("RUNPOD_") or key.startswith("LOCALPLAYTTS_RUNPOD_ENDPOINT")
