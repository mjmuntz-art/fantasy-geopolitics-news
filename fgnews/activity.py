"""Provisional daily news activity per entity — NOT official scoring.

Owner-approved 2026-12-15 so students have preseason history before the January draft.
For one league-calendar day (America/Chicago by default) it counts, per eligible entity:

  articles  distinct article URLs whose GDELT locations include the entity
  lead      of those, articles where the entity is the most-mentioned eligible place (ties count)

Only these compact aggregates leave the runner: no URLs, titles or article text. The derived
rows they come from are reproducible from GDELT's public archives, so this history can be
re-scored later with the qualified Architecture D scorer.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import gzip
import hashlib
import io
import zlib

from .store import MAX_PAYLOAD_BYTES, MAX_PAYLOAD_EXPANDED, VERIFIED_REQUIRED, IntegrityError, row_problem
from .slots import STEP, fmt
from .store import Store

SCHEMA = 1
KIND = 'provisional_news_activity'
DEFAULT_TZ = 'America/Chicago'


def _day(value: str) -> date:
    d = date.fromisoformat(value)
    if d.isoformat() != value:
        raise ValueError('day must be YYYY-MM-DD')
    return d


def day_bounds(day: str, tz: str = DEFAULT_TZ) -> tuple[datetime, datetime]:
    """UTC [start, end) of a local calendar day; 23 or 25 hours on daylight-saving changes."""
    z = ZoneInfo(tz)
    d = _day(day)
    start = datetime.combine(d, time(0), z).astimezone(timezone.utc)
    end = datetime.combine(d + timedelta(days=1), time(0), z).astimezone(timezone.utc)
    return start, end


def day_slots(day: str, tz: str = DEFAULT_TZ) -> list[str]:
    """Quarter-hour GDELT slot IDs whose start falls inside the local day."""
    start, end = day_bounds(day, tz)
    out, t = [], start
    while t < end:
        out.append(fmt(t))
        t += STEP
    return out


def lead_entities(locs: dict) -> list[str]:
    if not locs:
        return []
    top = max(v[0] for v in locs.values())
    return sorted(e for e, v in locs.items() if v[0] == top)


def _payload_rows(store, slot: str, rec: dict) -> list[dict]:
    """Verified rows of one slot, split on b'\\n' only.

    Rows are written one JSON object per '\\n'-terminated line with ensure_ascii=False, so a field may
    legitimately contain U+2028, U+0085 or other characters that str.splitlines() treats as line breaks.
    The frozen Stage 3 reader splits on those and reports such slots as undecodable; this reader applies
    the same checks (record layout, checksum, size limits, row count, row schema) without that split.
    """
    missing = [k for k in VERIFIED_REQUIRED if rec.get(k) in (None, '')]
    if missing:
        raise IntegrityError(f'{slot}: verified record missing fields: ' + ','.join(missing))
    p = store.derived_path(slot)
    if rec['derived_path'] != p.relative_to(store.root).as_posix():
        raise IntegrityError(f'{slot}: recorded payload path differs from layout')
    try:
        if p.stat().st_size > MAX_PAYLOAD_BYTES:
            raise IntegrityError(f'{slot}: payload compressed size exceeds limit')
        data = p.read_bytes()
    except OSError:
        raise IntegrityError(f'{slot}: payload unreadable') from None
    if hashlib.sha256(data).hexdigest() != rec['derived_sha256'] or len(data) != rec['derived_bytes']:
        raise IntegrityError(f'{slot}: payload checksum or size mismatch')
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(MAX_PAYLOAD_EXPANDED + 1)
        if len(raw) > MAX_PAYLOAD_EXPANDED:
            raise IntegrityError(f'{slot}: payload expanded size exceeds limit')
        rows = [json.loads(line.decode('utf-8')) for line in raw.split(b'\n') if line.strip()]
    except (OSError, EOFError, zlib.error, UnicodeDecodeError, ValueError) as e:
        if isinstance(e, IntegrityError):
            raise
        raise IntegrityError(f'{slot}: payload not decodable') from None
    if len(rows) != rec['rows_written']:
        raise IntegrityError(f'{slot}: payload row count mismatch')
    for r in rows:
        prob = row_problem(r)
        if prob:
            raise IntegrityError(f'{slot}: payload schema invalid: ' + prob)
    return rows


def _unique_rows(store, slots):
    """Each distinct article once across verified slots (same order and rule as derive.iter_unique)."""
    seen: set[str] = set()
    recs = store.records(sorted(slots))
    for s in sorted(slots):
        r = recs[s]
        if not r or r.get('status') != 'verified':
            continue
        for row in _payload_rows(store, s, r):
            if row['url_sha1'] in seen:
                continue
            seen.add(row['url_sha1'])
            yield s, row


def aggregate(store, day: str, tz: str = DEFAULT_TZ) -> dict:
    """Aggregate one local day from verified slots. Missing slots are reported, never invented."""
    slots = day_slots(day, tz)
    recs = store.records(slots)
    verified = [s for s in slots if recs[s] and recs[s].get('status') == 'verified']
    counts: dict[str, list[int]] = {}
    total = 0
    for _, row in _unique_rows(store, slots):
        total += 1
        locs = row['locs']
        for e in locs:
            counts.setdefault(e, [0, 0])[0] += 1
        for e in lead_entities(locs):
            counts[e][1] += 1
    return {'schema': SCHEMA, 'kind': KIND, 'official': False, 'tz': tz, 'day': day,
            'slots_expected': len(slots), 'slots_verified': len(verified), 'complete': len(verified) == len(slots),
            'missing_slots': [s for s in slots if s not in verified],
            'articles_total': total, 'entities': dict(sorted(counts.items()))}


def _count(x) -> bool:
    return type(x) is int and x >= 0


def validate_day(d: dict) -> None:
    """Strict check of one day file: exact slot IDs for the day, draftable entity IDs only, consistent counts."""
    from .schema import ELIGIBLE
    keys = {'schema', 'kind', 'official', 'tz', 'day', 'slots_expected', 'slots_verified', 'complete',
            'missing_slots', 'articles_total', 'entities'}
    if not isinstance(d, dict) or set(d) != keys or d['schema'] != SCHEMA or d['kind'] != KIND or d['official'] is not False:
        raise ValueError('not a provisional activity day file')
    if not isinstance(d['tz'], str) or not isinstance(d['day'], str):
        raise ValueError('invalid day or time zone')
    try:
        slots = day_slots(d['day'], d['tz'])
    except (ValueError, KeyError) as exc:
        raise ValueError(f'invalid day or time zone: {exc}') from None
    if not all(_count(d[k]) for k in ('slots_expected', 'slots_verified', 'articles_total')) or type(d['complete']) is not bool:
        raise ValueError('invalid counts')
    if d['slots_expected'] != len(slots) or d['slots_verified'] > d['slots_expected']:
        raise ValueError('slot counts do not match this day')
    missing = d['missing_slots']
    if (not isinstance(missing, list) or not all(isinstance(s, str) for s in missing) or missing != sorted(set(missing))
            or not set(missing) <= set(slots)):
        raise ValueError('missing_slots must be sorted, unique slot IDs from this day')
    if len(missing) != d['slots_expected'] - d['slots_verified'] or d['complete'] != (not missing):
        raise ValueError('coverage fields disagree')
    ents = d['entities']
    if not isinstance(ents, dict):
        raise ValueError('invalid entity table')
    bad = sorted(set(ents) - ELIGIBLE)
    if bad:
        raise ValueError(f'not draftable entity IDs: {bad[:5]}')
    for e, v in ents.items():
        if not (isinstance(v, list) and len(v) == 2 and all(_count(x) for x in v) and 0 < v[0] and v[1] <= v[0]):
            raise ValueError(f'invalid counts for {e!r}')
        if v[0] > d['articles_total']:
            raise ValueError(f'{e}: more articles than the day total')

def write_day(out_dir: Path | str, d: dict) -> Path:
    validate_day(d)
    p = Path(out_dir) / d['day'][:4] / f"{d['day']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(d, sort_keys=True, separators=(',', ':')) + '\n')
    tmp.replace(p)
    return p


def rollup(day_dir: Path | str) -> dict:
    """Combine day files into one compact, column-aligned history for the website.

    days[i] is a sorted day; coverage[i] = [slots_verified, slots_expected, articles_total];
    entities[id][i] = [articles, lead] on days[i] ([0, 0] when absent). Incomplete days stay
    visible through coverage, so a provider gap never reads as a quiet news day.
    """
    files = []
    for p in sorted(Path(day_dir).glob('*/*.json')):
        d = json.loads(p.read_text())
        validate_day(d)
        if p.stem != d['day']:
            raise ValueError(f'{p.name} holds {d["day"]}')
        files.append(d)
    tzs = {d['tz'] for d in files}
    if len(tzs) > 1:
        raise ValueError('day files use different time zones')
    days = [d['day'] for d in files]
    ids = sorted({e for d in files for e in d['entities']})
    return {'schema': SCHEMA, 'kind': KIND + '_history', 'official': False, 'tz': tzs.pop() if tzs else DEFAULT_TZ,
            'note': 'Provisional news activity from GDELT location metadata. Not official points; will be re-scored.',
            'fields': {'coverage': ['slots_verified', 'slots_expected', 'articles_total'], 'entity': ['articles', 'lead']},
            'days': days,
            'coverage': [[d['slots_verified'], d['slots_expected'], d['articles_total']] for d in files],
            'entities': {e: [d['entities'].get(e, [0, 0]) for d in files] for e in ids}}

def collect_day(data_root, day: str, tz: str = DEFAULT_TZ, *, now: datetime | None = None, provider=None, opener=None,
                time_budget_s: float = 3000, passes: int = 3, workdir=None) -> tuple[dict, list]:
    """Collect every quarter-hour slot of one local day with bounded passes, then aggregate it."""
    from .collector import collect
    from .recovery import Policy
    _, end = day_bounds(day, tz)
    slots = day_slots(day, tz)
    pol = Policy(max_slots=len(slots) + 4, reserve_recent=0)
    store = Store(data_root)
    epoch = None if store.config() else slots[0]
    runs = []
    for i in range(max(1, passes)):
        res = collect(data_root, now=now, provider=provider, opener=opener, policy=pol, time_budget_s=time_budget_s,
                      epoch=epoch, recover_range=(slots[0], fmt(end)), retry_exhausted=i > 0, workdir=workdir)
        epoch = None
        runs.append({k: res.get(k) for k in ('status_counts', 'seconds', 'fatal_error', 'stopped_for_time_budget')})
        done = all((store.get(s) or {}).get('status') == 'verified' for s in slots)
        if res.get('fatal_error') or done:
            break
    return aggregate(store, day, tz), runs


def days_between(first: str, last: str) -> list[str]:
    a, b = _day(first), _day(last)
    if b < a:
        raise ValueError('last day is before first day')
    return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def listing_extract(lines, days: list[str], tz: str = DEFAULT_TZ) -> list[str]:
    """Keep only the GKG manifest lines for the given local days (one pass over the master list)."""
    from .legacy_bridge import acquire
    wanted = {s for d in days for s in day_slots(d, tz)}
    keep = []
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode('ascii', 'replace')
        p = line.split()
        if len(p) == 3:
            m = acquire.PAT.fullmatch(p[2].rsplit('/', 1)[-1])
            if m and m[1] in wanted:
                keep.append(line.strip())
    return keep


def plan_days(day_dir: Path | str, first: str, last: str, *, retry_incomplete: bool = True,
              retry_since: str | None = None) -> list[str]:
    """Days in [first, last] with no file yet, plus incomplete days (only from retry_since on, if given).

    Bounding the retries keeps a permanent provider gap from being re-collected every night.
    """
    out = []
    for d in days_between(first, last):
        p = Path(day_dir) / d[:4] / f'{d}.json'
        if not p.exists():
            out.append(d)
        elif retry_incomplete and (retry_since is None or d >= retry_since):
            try:
                if not json.loads(p.read_text())['complete']:
                    out.append(d)
            except (ValueError, KeyError):
                out.append(d)
    return out


def chicago_yesterday(now: datetime | None = None, tz: str = DEFAULT_TZ) -> str:
    now = now or datetime.now(timezone.utc)
    return (now.astimezone(ZoneInfo(tz)).date() - timedelta(days=1)).isoformat()


def days_between_back(last: str, n: int) -> str:
    return (_day(last) - timedelta(days=max(0, n))).isoformat()
