"""Session / day spend from XAIRequestLog rows. No paid xAI calls."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("Europe/Moscow")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=3))


def day_start(now: Optional[datetime] = None) -> datetime:
    current = now or datetime.now(LOCAL_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=LOCAL_TZ)
    local = current.astimezone(LOCAL_TZ)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def parse_ts(raw: Any) -> Optional[datetime]:
    if raw is None or raw == "":
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def log_cost(log: Dict[str, Any]) -> float:
    if log.get("transport") == "chunks":
        return 0.0  # pc9: a chunked parent — its children carry the cost
    actual = log.get("actual_cost")
    if actual is not None:
        try:
            return float(actual)
        except (TypeError, ValueError):
            pass
    est = log.get("estimated_cost")
    try:
        return float(est or 0)
    except (TypeError, ValueError):
        return 0.0


def session_spend(logs: Iterable[Dict[str, Any]], since: Optional[datetime] = None) -> Dict[str, Any]:
    start = since or day_start()
    total = 0.0
    count = 0
    for log in logs:
        ts = parse_ts(log.get("timestamp") or log.get("created_at"))
        if ts is not None and ts < start:
            continue
        # Logs with no timestamp are treated as belonging to the current day.
        total += log_cost(log)
        count += 1
    return {
        "session_spent_usd": round(total, 6),
        "period": "day",
        "since": start.isoformat(),
        "count": count,
    }


def collect_logs(store: Any, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if project_id:
        return list(store.list_xai_logs(project_id))
    rows: List[Dict[str, Any]] = []
    for project in store.list_projects():
        rows.extend(store.list_xai_logs(project["id"]))
    return rows
