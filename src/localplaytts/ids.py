from __future__ import annotations

import uuid


def new_id(prefix: str = "") -> str:
    body = uuid.uuid4().hex
    return f"{prefix}{body}" if prefix else body
