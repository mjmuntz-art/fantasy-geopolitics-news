"""UTC quarter-hour slot arithmetic. Slot IDs are GDELT's YYYYMMDDHHMMSS archive stamps."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

from .legacy_bridge import acquire

STEP = timedelta(minutes=15)
stamp = acquire.stamp      # validates quarter-hour alignment
fmt = acquire.fmt
expected = acquire.expected  # [start, end) generator


def floor_slot(t: datetime) -> str:
    if t.tzinfo is None:
        raise ValueError('timezone-aware datetime required')
    t = t.astimezone(timezone.utc)
    return fmt(t.replace(minute=t.minute - t.minute % 15, second=0, microsecond=0))


def latest_settled_slot(now: datetime, settle_minutes: int = 30) -> str:
    """Newest slot old enough that GDELT should have published it (provider lag allowance)."""
    return floor_slot(now - timedelta(minutes=settle_minutes) - STEP)


def window(now: datetime, lookback_hours: int, settle_minutes: int = 30) -> list[str]:
    """All settled slots in the trailing lookback window, oldest first."""
    end = stamp(latest_settled_slot(now, settle_minutes)) + STEP
    start = end - timedelta(hours=lookback_hours)
    return list(expected(fmt(start), fmt(end)))


def day_of(slot: str) -> str:
    stamp(slot)
    return f'{slot[:4]}-{slot[4:6]}-{slot[6:8]}'


def age_hours(slot: str, now: datetime) -> float:
    return (now - stamp(slot)).total_seconds() / 3600
