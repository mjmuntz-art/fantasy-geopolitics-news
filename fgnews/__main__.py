"""Command line: python3 -m fgnews {collect,status,completeness} --data DIR ...

collect runs ONE bounded collection pass (no scheduling). Live use contacts data.gdeltproject.org;
use --provider-file with a saved provider listing for offline reproduction.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .collector import collect, lines_provider
from .monitor import status
from .recovery import Policy, completeness


def _now(s):
    if not s:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise SystemExit('--now must include a timezone, e.g. 2026-12-10T13:00:00Z')
    return d


def main(argv=None):
    p = argparse.ArgumentParser(prog='python3 -m fgnews')
    sub = p.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('collect')
    c.add_argument('--data', required=True, type=Path)
    c.add_argument('--now')
    c.add_argument('--provider-file', type=Path, help='saved masterfilelist/lastupdate text (offline)')
    c.add_argument('--lookback-hours', type=int, default=72)
    c.add_argument('--max-slots', type=int, default=8)
    c.add_argument('--settle-minutes', type=int, default=30)
    c.add_argument('--time-budget', type=float, default=900)
    s = sub.add_parser('status')
    s.add_argument('--data', required=True, type=Path)
    s.add_argument('--now')
    w = sub.add_parser('completeness')
    w.add_argument('--data', required=True, type=Path)
    w.add_argument('start')
    w.add_argument('end')
    a = p.parse_args(argv)
    if a.cmd == 'collect':
        pol = Policy(lookback_hours=a.lookback_hours, max_slots=a.max_slots, settle_minutes=a.settle_minutes)
        prov = lines_provider(a.provider_file.read_bytes().splitlines(), name='file') if a.provider_file else None
        r = collect(a.data, now=_now(a.now), provider=prov, policy=pol, time_budget_s=a.time_budget)
        print(json.dumps({k: r.get(k) for k in ('run_id', 'status_counts', 'totals', 'seconds', 'fatal_error', 'stopped_for_time_budget')}, indent=1))
        return 1 if r.get('fatal_error') else 0
    if a.cmd == 'status':
        print(json.dumps(status(a.data, _now(a.now)), indent=1))
        return 0
    r = completeness(__import__('fgnews.store', fromlist=['Store']).Store(a.data), a.start, a.end)
    print(json.dumps(r, indent=1))
    return 0 if r['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
