"""Command line: python3 -m fgnews {collect,recover-range,status,inventory,completeness,resolve-review} --data DIR ...

collect runs ONE bounded routine pass; recover-range runs ONE bounded explicit historical pass.
Neither schedules anything. Live use contacts data.gdeltproject.org; --provider-file supplies a saved
provider listing for the listing step (archives are still fetched from the provider).
Exit codes: 0 ok; 1 fatal run error; 2 window incomplete or unresolved items present.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .collector import Lock, collect, lines_provider
from .monitor import status
from .recovery import Policy, completeness, inventory
from .store import Store


def _now(s):
    if not s:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise SystemExit('--now must include a timezone, e.g. 2026-12-10T13:00:00Z')
    return d


def _policy_args(p):
    p.add_argument('--lookback-hours', type=int, default=72)
    p.add_argument('--max-slots', type=int, default=8)
    p.add_argument('--reserve-recent', type=int, default=4)
    p.add_argument('--settle-minutes', type=int, default=30)


def _policy(a):
    return Policy(lookback_hours=a.lookback_hours, max_slots=a.max_slots, reserve_recent=min(a.reserve_recent, a.max_slots), settle_minutes=a.settle_minutes)


def main(argv=None):
    p = argparse.ArgumentParser(prog='python3 -m fgnews')
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ('collect', 'recover-range'):
        c = sub.add_parser(name)
        c.add_argument('--data', required=True, type=Path)
        c.add_argument('--now')
        c.add_argument('--provider-file', type=Path, help='saved masterfilelist/lastupdate text (listing only)')
        c.add_argument('--time-budget', type=float, default=900)
        c.add_argument('--epoch', help='first slot this data root is responsible for (set once)')
        _policy_args(c)
        if name == 'recover-range':
            c.add_argument('start')
            c.add_argument('end')
            c.add_argument('--retry-exhausted', action='store_true')
    for name in ('status', 'inventory'):
        s = sub.add_parser(name)
        s.add_argument('--data', required=True, type=Path)
        s.add_argument('--now')
        _policy_args(s)
        if name == 'inventory':
            s.add_argument('--check-payloads', action='store_true')
    w = sub.add_parser('completeness')
    w.add_argument('--data', required=True, type=Path)
    w.add_argument('start')
    w.add_argument('end')
    r = sub.add_parser('resolve-review')
    r.add_argument('--data', required=True, type=Path)
    r.add_argument('slot')
    r.add_argument('decision', choices=('keep_original', 'reset_for_recollection'))
    r.add_argument('--note', required=True)
    a = p.parse_args(argv)
    if a.cmd in ('collect', 'recover-range'):
        prov = lines_provider(a.provider_file.read_bytes().splitlines(), name='file') if a.provider_file else None
        rng = (a.start, a.end) if a.cmd == 'recover-range' else None
        res = collect(a.data, now=_now(a.now), provider=prov, policy=_policy(a), time_budget_s=a.time_budget, epoch=a.epoch,
                      recover_range=rng, retry_exhausted=getattr(a, 'retry_exhausted', False))
        print(json.dumps({k: res.get(k) for k in ('run_id', 'mode', 'status_counts', 'totals', 'seconds', 'audit', 'fatal_error', 'stopped_for_time_budget')}, indent=1))
        return 1 if res.get('fatal_error') else 0
    if a.cmd == 'status':
        with Lock(a.data, 'status'):
            print(json.dumps(status(a.data, _now(a.now), _policy(a)), indent=1))
        return 0
    if a.cmd == 'inventory':
        with Lock(a.data, 'inventory'):
            inv = inventory(Store(a.data), _now(a.now), _policy(a), check_payloads=a.check_payloads)
        print(json.dumps(inv, indent=1))
        return 2 if not inv.get('epoch') or any(k != 'verified' and n for k,n in inv.get('state_counts', {}).items()) or inv.get('terminal_unresolved') or inv.get('needs_repair') or inv.get('never_attempted_ranges') else 0
    if a.cmd == 'resolve-review':
        with Lock(a.data, 'resolve-review'):
            print(json.dumps(Store(a.data).resolve_review(a.slot, a.decision, a.note), indent=1))
        return 0
    with Lock(a.data, 'completeness'):
        res = completeness(Store(a.data), a.start, a.end)
    print(json.dumps(res, indent=1))
    return 0 if res['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
