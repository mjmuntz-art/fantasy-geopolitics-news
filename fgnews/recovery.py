"""Missed-window detection and bounded recovery planning.

Rules (all parameters explicit and tested):
- Only settled slots (older than the provider-lag allowance) are expected.
- Never-attempted slots and retryable failures are planned. Each run reserves room for the newest
  slots, then fills the remaining capacity oldest-first, so backlogs clear without starving fresh data.
- Failures back off exponentially (15 min, 30, 60 ... capped at 6 h) and stop after max_attempts.
  Exhausted slots stay visible as unresolved; they are never counted as zero news.
- Slots absent from the provider listing are rechecked until they are final_after_hours old, then
  reported as provider gaps. A window containing a provider gap is not complete; how such
  windows are scored is an owner policy decision, not made here.
- review_required slots (provider metadata or archive changed after verification) are never auto-retried.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta

from .slots import age_hours, expected, stamp, window


@dataclass(frozen=True)
class Policy:
    lookback_hours: int = 72
    settle_minutes: int = 30
    max_slots: int = 8
    reserve_recent: int = 4
    max_attempts: int = 6
    final_after_hours: int = 72
    backoff_cap_minutes: int = 360


def _last_attempt(rec: dict) -> datetime | None:
    a = rec.get('attempts') or []
    return datetime.fromisoformat(a[-1]['at']) if a else None


def classify(slot: str, rec: dict | None, now: datetime, p: Policy) -> str:
    """Return one of: verified, due, waiting_backoff, exhausted, provider_gap, review_required."""
    if rec is None:
        return 'due'
    st = rec.get('status')
    if st == 'verified':
        return 'verified'
    if st == 'review_required':
        return 'review_required'
    if st == 'provider_missing':
        if age_hours(slot, now) >= p.final_after_hours:
            return 'provider_gap'
        last = _last_attempt(rec)
        return 'due' if last is None or now - last >= timedelta(minutes=60) else 'waiting_backoff'
    if st == 'failed':
        n = rec.get('attempt_count', 0)
        if n >= p.max_attempts:
            return 'exhausted'
        last = _last_attempt(rec)
        wait = timedelta(minutes=min(15 * 2 ** max(0, n - 1), p.backoff_cap_minutes))
        return 'due' if last is None or now - last >= wait else 'waiting_backoff'
    raise ValueError(f'unknown status {st!r} for {slot}')


def plan(store, now: datetime, p: Policy = Policy()) -> dict:
    slots = window(now, p.lookback_hours, p.settle_minutes)
    recs = store.records(slots)
    states = {s: classify(s, recs[s], now, p) for s in slots}
    due = [s for s in slots if states[s] == 'due']
    recent = due[-p.reserve_recent:] if p.reserve_recent else []
    rest = [s for s in due if s not in recent]
    chosen = sorted(recent + rest[: max(0, p.max_slots - len(recent))])[: p.max_slots]
    counts: dict[str, int] = {}
    for v in states.values():
        counts[v] = counts.get(v, 0) + 1
    return {'window_start': slots[0] if slots else None, 'window_end_exclusive_after': slots[-1] if slots else None,
            'expected': len(slots), 'state_counts': counts, 'planned': chosen,
            'backlog_after_run': max(0, len(due) - len(chosen)),
            'unresolved': [s for s in slots if states[s] in ('exhausted', 'review_required')],
            'provider_gaps': [s for s in slots if states[s] == 'provider_gap']}


def completeness(store, start: str, end: str) -> dict:
    """Coverage of a scoring window [start, end). Complete only if every slot is verified."""
    slots = list(expected(start, end))
    recs = store.records(slots)
    by = {'verified': [], 'failed': [], 'provider_missing': [], 'review_required': [], 'not_attempted': []}
    for s in slots:
        r = recs[s]
        by['not_attempted' if r is None else r['status']].append(s)
    return {'start': start, 'end_exclusive': end, 'expected': len(slots), 'verified': len(by['verified']),
            'complete': len(by['verified']) == len(slots) and bool(slots),
            'missing': {k: v for k, v in by.items() if k != 'verified' and v},
            'note': 'Incomplete windows are unresolved, never zero-news windows.'}
