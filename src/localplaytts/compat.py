"""Python 3.10 compatibility helpers.

The development box may run 3.13, but the maintainer's PC is Python 3.10.11.
This package avoids 3.11+ stdlib APIs (tomllib, datetime.UTC, asyncio.timeout,
enum.StrEnum, typing.Self, ExceptionGroup, typing.NotRequired).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)
