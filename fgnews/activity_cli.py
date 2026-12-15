"""Command line for provisional daily news activity (not official scoring):

    python3 -m fgnews.activity_cli {activity-plan,activity-listing,activity-day,activity-rollup} ...

Kept separate from fgnews/__main__.py, which is pinned by the Stage 3 research freeze
(candidate_freeze.json), so this feature never changes frozen candidate source bytes.
Exit codes: 0 ok; 2 day written but incomplete.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import activity
from .collector import lines_provider


def _now(s):
    if not s:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise SystemExit('--now must include a timezone, e.g. 2026-12-10T13:00:00Z')
    return d


def _activity_day(a):
    prov = lines_provider(a.provider_file.read_bytes().splitlines(), name='file') if a.provider_file else None
    d, runs = activity.collect_day(a.data, a.day, a.tz, now=_now(a.now), provider=prov, time_budget_s=a.time_budget, passes=a.passes)
    path = activity.write_day(a.out, d)
    print(json.dumps({'day': a.day, 'file': str(path), 'slots_verified': d['slots_verified'], 'slots_expected': d['slots_expected'],
                      'articles_total': d['articles_total'], 'entities': len(d['entities']), 'runs': runs}, indent=1))
    return 0 if d['complete'] else 2


def main(argv=None):
    p = argparse.ArgumentParser(prog='python3 -m fgnews.activity_cli')
    sub = p.add_subparsers(dest='cmd', required=True)
    ad = sub.add_parser('activity-day', help='collect one league day and write its provisional activity')
    ad.add_argument('--data', required=True, type=Path, help='working collector root for this run')
    ad.add_argument('--day', required=True, help='local calendar day YYYY-MM-DD')
    ad.add_argument('--tz', default=activity.DEFAULT_TZ)
    ad.add_argument('--out', required=True, type=Path, help='directory for YYYY/YYYY-MM-DD.json')
    ad.add_argument('--now')
    ad.add_argument('--provider-file', type=Path)
    ad.add_argument('--time-budget', type=float, default=3000)
    ad.add_argument('--passes', type=int, default=3, help='extra passes retry transient slot failures')
    li = sub.add_parser('activity-listing', help='extract one range of days from the GDELT master file list')
    li.add_argument('--first', required=True)
    li.add_argument('--last', required=True)
    li.add_argument('--tz', default=activity.DEFAULT_TZ)
    li.add_argument('--out', required=True, type=Path)
    li.add_argument('--source', type=Path, help='saved master list instead of downloading it')
    pl = sub.add_parser('activity-plan', help='print the days still to collect as a JSON list')
    pl.add_argument('--days', required=True, type=Path)
    pl.add_argument('--first', help='default: yesterday minus --catch-up days')
    pl.add_argument('--last', help='default: yesterday in the league time zone')
    pl.add_argument('--catch-up', type=int, default=7, help='with no --first: yesterday plus this many earlier days')
    pl.add_argument('--retry-days', type=int, help='retry incomplete days only within this many days of --last')
    pl.add_argument('--max', type=int, default=120)
    pl.add_argument('--now')
    ru = sub.add_parser('activity-rollup')
    ru.add_argument('--days', required=True, type=Path)
    ru.add_argument('--out', required=True, type=Path)
    a = p.parse_args(argv)
    if a.cmd == 'activity-day':
        return _activity_day(a)
    if a.cmd == 'activity-listing':
        days = activity.days_between(a.first, a.last)
        if a.source:
            with a.source.open('rb') as f:
                keep = activity.listing_extract(f, days, a.tz)
        else:
            from .legacy_bridge import acquire
            with acquire.request(acquire.BASE + 'masterfilelist.txt', timeout=300) as f:
                keep = activity.listing_extract(f, days, a.tz)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text('\n'.join(keep) + '\n')
        print(json.dumps({'days': len(days), 'archives_listed': len(keep)}))
        return 0
    if a.cmd == 'activity-plan':
        last = a.last or activity.chicago_yesterday(_now(a.now))
        first = a.first or activity.days_between_back(last, a.catch_up)
        since = activity.days_between_back(last, a.retry_days) if a.retry_days is not None else None
        print(json.dumps(activity.plan_days(a.days, first, last, retry_since=since)[: a.max]))
        return 0
    h = activity.rollup(a.days)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix('.tmp')
    tmp.write_text(json.dumps(h, sort_keys=True, separators=(',', ':')) + '\n')
    tmp.replace(a.out)
    print(json.dumps({'days': len(h['days']), 'entities': len(h['entities']), 'bytes': a.out.stat().st_size,
                      'incomplete_days': [d for d, c in zip(h['days'], h['coverage']) if c[0] != c[1]]}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
