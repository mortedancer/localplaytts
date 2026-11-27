"""Shared constants for the process manager."""
from __future__ import annotations

from typing import Dict, FrozenSet, Tuple

# Service name -> default port. Preview is "web".
DEFAULT_PORTS: Dict[str, int] = {
    "api": 4120,
    # pc-run-fixes-2 #3: 4173 is held by a foreign vite on the PC (and is forbidden
    # below), so preview defaults to 4174 — where it already runs there.
    "web": 4174,
    "dev": 4100,
}

DEFAULT_HOST = "127.0.0.1"

# pc-run-fixes #6: ports where our services are known to run on the PC besides the
# default/saved one (4173 is held by a foreign node there, so web runs on 4174).
# Used only to FIND our own process for stop/restart when the pid file is missing.
FALLBACK_PORTS: Dict[str, Tuple[int, ...]] = {
    "api": (4120,),
    "web": (4174,),
    "dev": (4100,),
}

# Never bind, probe-kill, or offer these ports. 4173 (pc-run-fixes-2 #3): a foreign
# vite preview lives there on the PC; `restart web` must never stop it.
FORBIDDEN_PORTS: FrozenSet[int] = frozenset({4173, 8787, 5090, 3181, 3182, 3183})
FORBIDDEN_PORT_HINT = "4173, 8787, 5090, 3181–3183"

SERVICES: Tuple[str, ...] = ("api", "web", "dev")
TARGETS: Tuple[str, ...] = SERVICES + ("all",)

# Env vars that may set a service port. API also honours the existing LOCALPLAYTTS_PORT.
PORT_ENV = {
    "api": ("LOCALPLAYTTS_API_PORT", "LOCALPLAYTTS_PORT"),
    "web": ("LOCALPLAYTTS_WEB_PORT", "LOCALPLAYTTS_PREVIEW_PORT"),
    "dev": ("LOCALPLAYTTS_DEV_PORT",),
}

HOST_ENV = "LOCALPLAYTTS_HOST"
VAR_DIR_ENV = "LOCALPLAYTTS_VAR_DIR"
PATHS_FILE_ENV = "LOCALPLAYTTS_PATHS_FILE"
API_URL_ENV = "LOCALPLAYTTS_API_URL"

# Default location of the key=path file on the Windows PC.
WINDOWS_PATHS_FILE = r"D:\models\LOCALPLAYTTS_PATHS.txt"

SECRET_KEY_NAMES = frozenset({
    "XAI_KEY",
    "LOCALPLAYTTS_XAI_KEY",
    "OPENAI_API_KEY",
    "API_KEY",
    "AUTHORIZATION",
    "TOKEN",
    "SECRET",
    "PASSWORD",
})
