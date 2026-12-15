"""Command line: python3 -m fgnews {collect,recover-range,status,inventory,completeness,resolve-review,activity-day,activity-rollup} ...

collect runs ONE bounded routine pass; recover-range runs ONE bounded explicit historical pass.
Neither schedules anything. activity-day collects one league-calendar day and writes provisional
per-entity news activity (not official scoring); activity-rollup combines day files for the website. Live use contacts data.gdeltproject.org; --provider-file supplies a saved
provider listing for the listing step (archives are still fetched from the provider).
Exit codes: 0 ok; 1 fatal run error; 2 window incomplete or unresolved items present.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import activity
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
    ad = sub.add_parser('activity-day')
    ad.add_argument('--data', required=True, type=Path, help='working collector root for this run')
    ad.add_argument('--day', required=True, help='local calendar day YYYY-MM-DD')
    ad.add_argument('--tz', default=activity.DEFAULT_TZ)
    ad.add_argument('--out', required=True, type=Path, help='directory for YYYY/YYYY-MM-DD.json')
    ad.add_argument('--now')
    ad.add_argument('--provider-file', type=Path)
    ad.add_argument('--time-budget', type=float, default=3000)
    ad.add_argument('--passes', type=int, default=3, help='extra passes retry transient slot failures')
    li = sub.add_parser('activity-listing', help='extract one range of days from the GDELT master file list')
    li.add_argument('--first', required=True); li.add_argument('--last', required=True)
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
    if a.cmd == 'activity-rollup':
        h = activity.rollup(a.days)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        tmp = a.out.with_suffix('.tmp'); tmp.write_text(json.dumps(h, sort_keys=True, separators=(',', ':')) + '\n'); tmp.replace(a.out)
        print(json.dumps({'days': len(h['days']), 'entities': len(h['entities']), 'bytes': a.out.stat().st_size,
                          'incomplete_days': [d for d, c in zip(h['days'], h['coverage']) if c[0] != c[1]]}))
        return 0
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


def _activity_day(a):
    prov = lines_provider(a.provider_file.read_bytes().splitlines(), name='file') if a.provider_file else None
    d, runs = activity.collect_day(a.data, a.day, a.tz, now=_now(a.now), provider=prov, time_budget_s=a.time_budget, passes=a.passes)
    path = activity.write_day(a.out, d)
    print(json.dumps({'day': a.day, 'file': str(path), 'slots_verified': d['slots_verified'], 'slots_expected': d['slots_expected'],
                      'articles_total': d['articles_total'], 'entities': len(d['entities']), 'runs': runs}, indent=1))
    return 0 if d['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
