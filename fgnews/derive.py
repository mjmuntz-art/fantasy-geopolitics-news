"""Turn one verified GKG archive into compact, deterministic metadata rows (no article text).

A derived file is a pure function of its archive: same archive -> byte-identical file, independent
of collection order. Within-slot duplicate URLs are dropped (first record ID wins). Cross-slot repeats
are resolved at read time by iter_unique() (earliest slot wins), so recovering an old slot never
requires rewriting newer files.

Row schema v1 (keys sorted on write):
  v        schema version
  rid      GKG record ID
  seen     provider observation time (UTC ISO; not a publication time)
  url      canonical URL (tracking parameters removed)
  url_sha1 SHA-1 of url, for cheap cross-slot de-duplication
  host     source hostname
  title    PAGE_TITLE metadata (publisher headline; not article text)
  themes   sorted unique GKG themes; World Bank themes shortened to WB_<id>
  locs     {eligible entity ID: [mention count, first character offset or -1]}
  us_ref   true if the United States appears (reference only; never an eligible entity)
"""
from __future__ import annotations
import hashlib
import io
import zipfile
from collections import defaultdict
from pathlib import Path

from .legacy_bridge import engine, geo_audit, optional_entities, relevance

ROW_SCHEMA = 1
US = 'country:US'
ELIGIBLE = frozenset(r['entity_id'] for r in optional_entities.draft_pool(optional_entities.OPTIONAL))
assert US not in ELIGIBLE


def _short_theme(t: str) -> str:
    if t.startswith('WB_'):
        parts = t.split('_')
        return '_'.join(parts[:2]) if len(parts) > 1 and parts[1].isdigit() else t
    return t


def _locations(raw: str) -> tuple[dict, bool]:
    """Per eligible entity: [mention count, first offset or -1]. Each tag is passed individually through
    the unchanged legacy mappers (geo_audit.mentions for the base registry, optional_attribution for
    DC / Puerto Rico / Taiwan), so attribution rules stay identical to V0.5.2."""
    per = defaultdict(list)
    us = False
    for tag in raw.split(';'):
        if not tag:
            continue
        for m in geo_audit.mentions(tag):
            e = m.get('entity')
            if e == US:
                us = True
            elif e in ELIGIBLE:
                per[e].append(m['offset'])
        for e in optional_entities.optional_attribution(tag):
            if e in ELIGIBLE:
                off = next((m['offset'] for m in geo_audit.mentions(tag)), None)
                per[e].append(off)
    out = {}
    for e, offs in sorted(per.items()):
        real = [o for o in offs if o is not None and o >= 0]
        out[e] = [len(offs), min(real) if real else -1]
    return out, us


def derive_rows(archive: Path | bytes) -> tuple[list[dict], dict]:
    data = archive if isinstance(archive, bytes) else Path(archive).read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = [n for n in z.namelist() if not n.endswith('/')]
        if len(members) != 1:
            raise ValueError('GKG archive must contain exactly one member')
        if z.testzip() is not None:
            raise ValueError('ZIP CRC failed')
        raw = z.read(members[0]).decode('utf-8', errors='replace')
    stats = {'rows_total': 0, 'rows_rejected': 0, 'rows_duplicate_url_in_slot': 0, 'rows_written': 0, 'rows_with_eligible_location': 0, 'rows_us_reference': 0}
    by_url: dict[str, dict] = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        stats['rows_total'] += 1
        row = line.split('\t')
        try:
            url, seen, host, rid, themes, loc_raw, _ = engine.parse_record(row)
        except (ValueError, IndexError):
            stats['rows_rejected'] += 1
            continue
        locs, us = _locations(loc_raw)
        rec = {'v': ROW_SCHEMA, 'rid': rid, 'seen': seen, 'url': url,
               'url_sha1': hashlib.sha1(url.encode('utf-8')).hexdigest(), 'host': host,
               'title': relevance.tag(row[26], 'PAGE_TITLE') if len(row) > 26 else '',
               'themes': sorted({_short_theme(t) for t in themes}), 'locs': locs, 'us_ref': us}
        prev = by_url.get(url)
        if prev is not None:
            stats['rows_duplicate_url_in_slot'] += 1
            if (rec['seen'], rec['rid']) >= (prev['seen'], prev['rid']):
                continue
        by_url[url] = rec
    rows = sorted(by_url.values(), key=lambda r: (r['seen'], r['rid']))
    stats['rows_written'] = len(rows)
    stats['rows_with_eligible_location'] = sum(bool(r['locs']) for r in rows)
    stats['rows_us_reference'] = sum(r['us_ref'] for r in rows)
    return rows, stats


def iter_unique(store, slots: list[str]):
    """Yield rows across slots, keeping only the earliest occurrence of each URL.

    Deterministic regardless of the order slots were collected. Unverified slots are skipped and
    reported by the caller via recovery.completeness(); they are never treated as empty.
    """
    seen: set[str] = set()
    recs = store.records(sorted(slots))
    for s in sorted(slots):
        r = recs[s]
        if not r or r.get('status') != 'verified':
            continue
        for row in store.read_derived(s):
            if row['url_sha1'] in seen:
                continue
            seen.add(row['url_sha1'])
            yield s, row
