"""Missed-window detection, bounded recovery planning, unresolved inventory and fail-closed completeness.

Rules (all parameters explicit, validated and tested):
- The data root has a persisted collection epoch (collector.json). Nothing before it is expected; every
  settled slot from the epoch onward is expected, forever, not just within the lookback window.
- Routine runs plan within the trailing lookback window. Each run executes the newest due slots FIRST
  (reserve_recent), then fills the remaining capacity oldest-first, so a time budget cannot starve fresh
  data and backlogs still clear.
- Slots older than the lookback are never silently forgotten: inventory() reports every unresolved or
  never-attempted slot since the epoch, and recovery of them is an explicit, bounded range request
  (plan_range), never automatic.
- Failures back off exponentially (15 min, 30, 60 ... capped) and become 'exhausted' after max_attempts.
  Exhausted slots are terminal-unresolved and only retried by an explicit range request with
  retry_exhausted=True.
- Slots absent from the provider listing are rechecked (at most hourly) until final_after_hours old,
  then reported as provider gaps (terminal-unresolved). How scoring treats gaps is an owner decision.
- Verified slots whose payload fails verification are 'needs_repair': re-collected under the
  no-overwrite rules in collector.py (identical archive and identical derived bytes required).
- review_required slots are never auto-retried; they need Store.resolve_review().
"""
from __future__ import annotations
from dataclasses import dataclass, fields
from datetime import datetime, timedelta

from .slots import STEP, age_hours, expected, fmt, latest_settled_slot, stamp, window

TERMINAL = ('exhausted', 'repair_exhausted', 'provider_gap', 'review_required')


@dataclass(frozen=True)
class Policy:
    lookback_hours: int = 72
    settle_minutes: int = 30
    max_slots: int = 8
    reserve_recent: int = 4
    max_attempts: int = 6
    final_after_hours: int = 72
    backoff_cap_minutes: int = 360
    provider_recheck_minutes: int = 60
    audit_hours: int = 24
    max_audit_slots: int = 96

    def __post_init__(self):
        for f in fields(self):
            v = getattr(self, f.name)
            if type(v) is not int or v < 0:
                raise ValueError(f'policy {f.name} must be a non-negative integer')
        if self.lookback_hours < 1 or self.max_attempts < 1 or self.final_after_hours < 1 or self.backoff_cap_minutes < 15:
            raise ValueError('lookback_hours, max_attempts, final_after_hours must be >= 1; backoff cap >= 15 min')
        if self.reserve_recent > self.max_slots:
            raise ValueError('reserve_recent cannot exceed max_slots')


def _last_attempt(rec: dict) -> datetime | None:
    a = rec.get('attempts') or []
    return datetime.fromisoformat(a[-1]['at']) if a else None


def classify(slot: str, rec: dict | None, now: datetime, p: Policy, payload_problem: str | None = None) -> str:
    """One of: verified, needs_repair, repair_exhausted, due, waiting_backoff, exhausted, provider_gap, review_required."""
    if rec is None:
        return 'due'
    st = rec.get('status')
    if st == 'verified':
        if not payload_problem:
            return 'verified'
        trailing = 0  # failed repair attempts since the last successful verification
        for a in reversed(rec.get('attempts') or []):
            if a['outcome'] == 'verified':
                break
            trailing += a['outcome'] in ('failed', 'provider_missing')
        if trailing >= p.max_attempts:
            return 'repair_exhausted'
        if trailing:
            last = _last_attempt(rec)
            wait = timedelta(minutes=min(15 * 2 ** min(trailing - 1, 20), p.backoff_cap_minutes))
            if last is not None and now - last < wait:
                return 'repair_waiting_backoff'
        return 'needs_repair'
    if st == 'review_required':
        return 'review_required'
    if st == 'provider_missing':
        if age_hours(slot, now) >= p.final_after_hours:
            return 'provider_gap'
        last = _last_attempt(rec)
        return 'due' if last is None or now - last >= timedelta(minutes=p.provider_recheck_minutes) else 'waiting_backoff'
    if st == 'failed':
        n = rec.get('attempt_count', 0)
        if n >= p.max_attempts:
            return 'exhausted'
        last = _last_attempt(rec)
        wait = timedelta(minutes=min(15 * 2 ** max(0, n - 1), p.backoff_cap_minutes))
        return 'due' if last is None or now - last >= wait else 'waiting_backoff'
    raise ValueError(f'unknown status {st!r} for {slot}')


def _epoch(store) -> str | None:
    c = store.config()
    return c['epoch'] if c else None


def _states(store, slots, now, p, check_payload=True):
    recs = store.records(slots)
    out = {}
    for s in slots:
        r = recs[s]
        prob = store.verify_payload(s, r) if (check_payload and r and r.get('status') == 'verified') else None
        out[s] = classify(s, r, now, p, prob)
    return out, recs


def _order(due: list[str], reserve: int, cap: int) -> list[str]:
    """Execution order: newest `reserve` due slots newest-first, then the rest oldest-first."""
    recent = sorted(due, reverse=True)[:reserve]
    rest = [s for s in sorted(due) if s not in recent]
    return (recent + rest)[:cap]


def plan(store, now: datetime, p: Policy = Policy()) -> dict:
    slots = window(now, p.lookback_hours, p.settle_minutes)
    ep = _epoch(store)
    if ep:
        slots = [s for s in slots if s >= ep]
    states, recs = _states(store, slots, now, p)
    due = [s for s in slots if states[s] in ('due', 'needs_repair')]
    chosen = _order(due, p.reserve_recent, p.max_slots)
    verified_recent = [s for s in reversed(slots) if states[s] == 'verified' and age_hours(s, now) <= p.audit_hours][: p.max_audit_slots]
    counts: dict[str, int] = {}
    for v in states.values():
        counts[v] = counts.get(v, 0) + 1
    return {'epoch': ep, 'window_first': slots[0] if slots else None, 'window_last': slots[-1] if slots else None,
            'expected': len(slots), 'state_counts': counts, 'planned': chosen,
            'repairs_planned': [s for s in chosen if states[s] == 'needs_repair'],
            'audit': sorted(verified_recent),
            'backlog_after_run': max(0, len(due) - len(chosen)),
            'unresolved': [s for s in slots if states[s] in TERMINAL]}


def plan_range(store, now: datetime, start: str, end: str, p: Policy = Policy(), *, retry_exhausted: bool = False) -> dict:
    """Explicit, bounded historical recovery for [start, end) (e.g. after an outage longer than lookback)."""
    settled_end = stamp(latest_settled_slot(now, p.settle_minutes)) + STEP
    if stamp(end) > settled_end:
        raise ValueError('range end is not yet settled')
    ep = _epoch(store)
    slots = [s for s in expected(start, end) if not ep or s >= ep]
    states, recs = _states(store, slots, now, p)
    ok = ('due', 'needs_repair') + (('exhausted', 'repair_exhausted', 'provider_gap') if retry_exhausted else ())
    due = [s for s in slots if states[s] in ok]
    chosen = sorted(due)[: p.max_slots]
    return {'range': [start, end], 'expected': len(slots), 'planned': chosen, 'backlog_after_run': len(due) - len(chosen),
            'repairs_planned': [s for s in chosen if states[s] in ('needs_repair', 'repair_exhausted')], 'retry_exhausted': retry_exhausted, 'audit': []}


def _ranges(slots: list[str]) -> list[list[str]]:
    out = []
    for s in slots:
        if out and stamp(s) == stamp(out[-1][1]) + STEP:
            out[-1][1] = s
        else:
            out.append([s, s])
    return out


def inventory(store, now: datetime, p: Policy = Policy(), *, check_payloads: bool = False) -> dict:
    """Persistent view from the epoch to the latest settled slot, independent of the lookback window.

    check_payloads=False verifies manifests only (fast); scoring gates must use completeness(), which
    always verifies payloads.
    """
    ep = _epoch(store)
    if not ep:
        return {'epoch': None, 'note': 'no epoch set; nothing collected yet'}
    end = fmt(stamp(latest_settled_slot(now, p.settle_minutes)) + STEP)
    if ep >= end:
        return {'epoch': ep, 'expected': 0}
    slots = list(expected(ep, end))
    states, recs = _states(store, slots, now, p, check_payloads)
    never = [s for s in slots if recs[s] is None]
    counts: dict[str, int] = {}
    for v in states.values():
        counts[v] = counts.get(v, 0) + 1
    recovered = [s for s in slots if states[s] == 'verified' and any(a['outcome'] != 'verified' for a in recs[s].get('attempts', []))]
    outside = {s for s in slots if age_hours(s, now) > p.lookback_hours}
    return {'epoch': ep, 'through_slot': slots[-1], 'expected': len(slots), 'state_counts': counts,
            'never_attempted_ranges': _ranges(never),
            'never_attempted_outside_lookback': sum(1 for s in never if s in outside),
            'terminal_unresolved': {k: [s for s in slots if states[s] == k] for k in TERMINAL if any(states[s] == k for s in slots)},
            'needs_repair': [s for s in slots if states[s] == 'needs_repair'],
            'recovered_after_failure': len(recovered),
            'payloads_checked': check_payloads}


def completeness(store, start: str, end: str) -> dict:
    """Coverage of a scoring window [start, end). Fails closed.

    Complete only if every slot is verified AND its payload verifies (exists, checksum, decodes,
    schema, row count). Malformed manifests make the window incomplete, never an exception that a caller
    could mistake for success.
    """
    slots = list(expected(start, end))
    buckets = {'verified': [], 'payload_invalid': [], 'failed': [], 'provider_missing': [], 'review_required': [], 'not_attempted': [], 'manifest_invalid': []}
    problems = {}
    try:
        recs = store.records(slots)
    except (ValueError, OSError) as e:
        return {'start': start, 'end_exclusive': end, 'expected': len(slots), 'verified': 0, 'complete': False,
                'missing': {'manifest_invalid': slots}, 'problems': {'manifest': str(e)},
                'note': 'Incomplete windows are unresolved, never zero-news windows.'}
    for s in slots:
        r = recs[s]
        if r is None:
            buckets['not_attempted'].append(s)
        elif r['status'] == 'verified':
            prob = store.verify_payload(s, r)
            if prob:
                buckets['payload_invalid'].append(s)
                problems[s] = prob
            else:
                buckets['verified'].append(s)
        else:
            buckets[r['status']].append(s)
    return {'start': start, 'end_exclusive': end, 'expected': len(slots), 'verified': len(buckets['verified']),
            'complete': len(buckets['verified']) == len(slots) and bool(slots),
            'missing': {k: v for k, v in buckets.items() if k != 'verified' and v}, 'problems': problems,
            'note': 'Incomplete windows are unresolved, never zero-news windows.'}
