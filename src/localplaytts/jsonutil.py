from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Union

JSONDict = Dict[str, Any]


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def loads(value: Any, default: Any = None) -> Any:
    if value is None:
        return default if default is not None else None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    text = str(value).strip()
    if not text:
        return default if default is not None else None
    try:
        return json.loads(text)
    except ValueError:
        return default if default is not None else None


def loads_dict(value: Any) -> Dict[str, Any]:
    data = loads(value, default={})
    return data if isinstance(data, dict) else {}


def loads_list(value: Any) -> List[Any]:
    data = loads(value, default=[])
    return data if isinstance(data, list) else []
