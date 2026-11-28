"""pc-run-fixes-8 test helper: every paid run needs the price confirmed (estimate → token)."""
from __future__ import annotations

from typing import Any, Dict


def confirmed_generate(c, pid: str, body: Dict[str, Any]):
    """POST /generate the way the UI does: /generate/estimate first, then the token."""
    est = c.post("/api/v1/projects/%s/generate/estimate" % pid, json=body)
    payload = dict(body)
    if est.status_code == 200 and est.json().get("confirm_token"):
        payload["confirm_token"] = est.json()["confirm_token"]
    return c.post("/api/v1/projects/%s/generate" % pid, json=payload)
