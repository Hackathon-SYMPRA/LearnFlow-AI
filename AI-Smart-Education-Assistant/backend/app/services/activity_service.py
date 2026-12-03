from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional
import uuid

from app.db.mongodb import get_database

logger = logging.getLogger(__name__)


def _as_utc(dt: Any) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    return None


def local_date_str(dt: Optional[datetime] = None, tz_offset_minutes: int = 0) -> str:
    """Return YYYY-MM-DD in user's local timezone (js getTimezoneOffset style: UTC - local)."""
    utc_dt = _as_utc(dt) or datetime.now(timezone.utc)
    # JavaScript getTimezoneOffset() = (UTC - local) in minutes (e.g. IST = -330)
    local_dt = utc_dt - timedelta(minutes=int(tz_offset_minutes or 0))
    return local_dt.strftime("%Y-%m-%d")


def is_task_completed(task: Dict[str, Any]) -> bool:
    if not isinstance(task, dict):
        return False
    return bool(task.get("completed")) or str(task.get("status", "")).lower() == "completed"


def task_duration_minutes(task: Dict[str, Any]) -> int:
    if not isinstance(task, dict):
        return 0
    val = task.get("duration_minutes")
    if val is None:
        val = task.get("duration", 60)
    try:
        return max(0, min(1440, int(val)))
    except (TypeError, ValueError):
        return 60


async def record_activity_event(
    user_id: str,
    event_type: str,
    *,
    resource_id: Optional[str] = None,
    duration_minutes: int = 0,
    subject: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    idempotency_key: Optional[str] = None,
    tz_offset_minutes: int = 0,
) -> Optional[Dict[str, Any]]:
    """Persist an idempotent server-verified learning event."""
    try:
        db = get_database()
        col = db["activity_events"]
        if idempotency_key:
            existing = await col.find_one({"user_id": str(user_id), "idempotency_key": idempotency_key})
            if existing:
                return existing
        now = datetime.now(timezone.utc)
        doc = {
            "_id": str(uuid.uuid4()),
            "user_id": str(user_id),
            "event_type": event_type,
            "resource_id": resource_id,
            "duration_minutes": max(0, min(240, int(duration_minutes or 0))),
            "subject": subject,
            "metadata": metadata or {},
            "idempotency_key": idempotency_key,
            "created_at": now,
            "local_date": local_date_str(now, tz_offset_minutes),
        }
        await col.insert_one(doc)
        return doc
    except Exception as exc:
        logger.warning(f"Failed to record activity event ({event_type}): {exc}")
        return None


def compute_streaks(active_dates: set[str], tz_offset_minutes: int = 0) -> Dict[str, int]:
    """Calculate current streak and longest historical streak across YYYY-MM-DD active dates."""
    if not active_dates:
        return {"current_streak": 0, "longest_streak": 0}

    parsed_days = sorted(
        {datetime.strptime(d, "%Y-%m-%d").date() for d in active_dates if len(d) == 10}
    )
    if not parsed_days:
        return {"current_streak": 0, "longest_streak": 0}

    longest = 1
    run = 1
    for i in range(1, len(parsed_days)):
        if (parsed_days[i] - parsed_days[i - 1]).days == 1:
            run += 1
            longest = max(longest, run)
        else:
            run = 1

    today = (datetime.now(timezone.utc) - timedelta(minutes=int(tz_offset_minutes or 0))).date()
    yesterday = today - timedelta(days=1)
    if parsed_days[-1] not in (today, yesterday):
        current = 0
    else:
        current = 1
        idx = len(parsed_days) - 1
        while idx > 0 and (parsed_days[idx] - parsed_days[idx - 1]).days == 1:
            current += 1
            idx -= 1

    return {"current_streak": current, "longest_streak": max(longest, current)}


async def safe_aggregate_count(collection: Any, pipeline: List[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """Run MongoDB aggregate pipeline when supported by collection (Atlas/Motor), returning None on FakeCollection."""
    agg = getattr(collection, "aggregate", None)
    if not callable(agg):
        return None
    try:
        cursor = agg(pipeline)
        return await cursor.to_list(length=1000)
    except Exception:
        return None
