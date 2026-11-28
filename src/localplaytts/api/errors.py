"""Localized HTTP errors with a stable code and a locale-aware message."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException

from localplaytts.i18n import t


def http_detail(code: str, extra: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
    body: Dict[str, Any] = {"code": code, "message": t(code, **kwargs)}
    if extra:
        body.update(extra)
    return body


def http_error(status: int, code: str, extra: Optional[Dict[str, Any]] = None, **kwargs: Any) -> HTTPException:
    return HTTPException(status_code=status, detail=http_detail(code, extra=extra, **kwargs))
