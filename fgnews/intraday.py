"""Publish a contiguous Chicago day prefix, never a settlement history."""
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .activity import DEFAULT_TZ, aggregate, day_slots, validate_day
from .collector import collect
from .recovery import Policy
from .slots import STEP, fmt, latest_settled_slot, stamp
from .store import Store


def snapshot(root, now, *, opener=None):
    day = now.astimezone(ZoneInfo(DEFAULT_TZ)).date().isoformat()
    slots = day_slots(day)
    policy = Policy(max_slots=len(slots), reserve_recent=0)
    last = latest_settled_slot(now, policy.settle_minutes)
    if last < slots[0]:
        return None
    store = Store(root)
    collect(root, epoch=None if store.config() else slots[0], now=now,
            recover_range=(slots[0], fmt(stamp(last) + STEP)), policy=policy,
            opener=opener, time_budget_s=4500)
    data = aggregate(store, day)
    validate_day(data)
    n = data['slots_verified']
    if not n or data['missing_slots'] != slots[n:]:
        raise ValueError('Incomplete feed. Keeping the last published snapshot.')
    return data


def publish(path, data):
    if data is None:
        return
    validate_day(data)
    if path.exists():
        previous = json.loads(path.read_text())
        validate_day(previous)
        if (data['day'], data['slots_verified']) <= (previous['day'], previous['slots_verified']):
            return
    path.write_text(json.dumps(data, sort_keys=True, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    import sys
    with tempfile.TemporaryDirectory() as tmp:
        publish(Path(sys.argv[1]), snapshot(Path(tmp), datetime.now(timezone.utc)))
