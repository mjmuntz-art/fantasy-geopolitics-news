"""Turn one verified GKG archive into compact, deterministic metadata rows (no article text).

A derived file is a pure function of its archive: same archive -> byte-identical file, independent
of collection order. Within-slot duplicate URLs are dropped (first record ID wins). Cross-slot repeats
of the SAME canonical URL are resolved at read time by iter_unique() (earliest slot wins), so recovering
an old slot never requires rewriting newer files. This is URL-level de-duplication only: syndicated
copies of one story at different URLs are NOT merged here (story clustering is Stage 3).

Row accounting distinguishes expected non-web GKG records (rows_nonweb) from rows that fail to parse
(rows_malformed). An archive that passes size/MD5/CRC but has no records, or whose malformed share
exceeds MAX_MALFORMED_FRACTION, raises ArchiveContentError so the slot is recorded as failed and
stays unresolved; it never qualifies as a zero-news slot.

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
from .schema import ROW_SCHEMA, row_problem
from .limits import MAX_ARCHIVE_BYTES, MAX_ARCHIVE_EXPANDED

MAX_MALFORMED_FRACTION = 0.2


class ArchiveContentError(ValueError):
    """Checksum-valid archive whose content cannot qualify (empty or mostly malformed)."""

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
    if not isinstance(archive, bytes) and Path(archive).stat().st_size > MAX_ARCHIVE_BYTES:
        raise ArchiveContentError('archive compressed size exceeds limit')
    data = archive if isinstance(archive, bytes) else Path(archive).read_bytes()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ArchiveContentError('archive compressed size exceeds limit')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = [n for n in z.namelist() if not n.endswith('/')]
        if len(members) != 1:
            raise ValueError('GKG archive must contain exactly one member')
        if z.getinfo(members[0]).file_size > MAX_ARCHIVE_EXPANDED:
            raise ArchiveContentError('archive expanded size exceeds limit')
        with z.open(members[0]) as f:
            decoded = f.read(MAX_ARCHIVE_EXPANDED + 1)
        if len(decoded) > MAX_ARCHIVE_EXPANDED:
            raise ArchiveContentError('archive expanded size exceeds limit')
        raw = decoded.decode('utf-8', errors='replace')
    stats = {'rows_total': 0, 'rows_nonweb': 0, 'rows_malformed': 0, 'rows_duplicate_url_in_slot': 0, 'rows_written': 0, 'rows_with_eligible_location': 0, 'rows_us_reference': 0}
    by_url: dict[str, dict] = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        stats['rows_total'] += 1
        row = line.split('\t')
        if len(row) >= 11 and row[2] in ('2', '3', '4', '5', '6'):
            stats['rows_nonweb'] += 1
            continue
        if len(row) < 11 or row[2] != '1':
            stats['rows_malformed'] += 1
            continue
        try:
            url, seen, host, rid, themes, loc_raw, _ = engine.parse_record(row)
            if not rid or not host:
                raise ValueError('missing record ID or host')
        except (ValueError, IndexError):
            stats['rows_malformed'] += 1
            continue
        locs, us = _locations(loc_raw)
        rec = {'v': ROW_SCHEMA, 'rid': rid, 'seen': seen, 'url': url,
               'url_sha1': hashlib.sha1(url.encode('utf-8')).hexdigest(), 'host': host,
               'title': relevance.tag(row[26], 'PAGE_TITLE') if len(row) > 26 else '',
               'themes': sorted({_short_theme(t) for t in themes}), 'locs': locs, 'us_ref': us}
        if row_problem(rec):
            stats['rows_malformed'] += 1
            continue
        prev = by_url.get(url)
        if prev is not None:
            stats['rows_duplicate_url_in_slot'] += 1
            if (rec['seen'], rec['rid']) >= (prev['seen'], prev['rid']):
                continue
        by_url[url] = rec
    if stats['rows_total'] == 0:
        raise ArchiveContentError('archive contains no records')
    if stats['rows_malformed'] > MAX_MALFORMED_FRACTION * stats['rows_total']:
        raise ArchiveContentError(f"{stats['rows_malformed']}/{stats['rows_total']} records malformed")
    rows = sorted(by_url.values(), key=lambda r: (r['seen'], r['rid']))
    stats['rows_written'] = len(rows)
    stats['rows_with_eligible_location'] = sum(bool(r['locs']) for r in rows)
    stats['rows_us_reference'] = sum(r['us_ref'] for r in rows)
    return rows, stats


def iter_unique(store, slots: list[str], *, require_complete: bool = True):
    """Yield rows across slots, keeping only the earliest occurrence of each canonical URL.

    Fails closed: with require_complete (default, authoritative reads) any slot that is not verified
    with an intact payload raises IntegrityError. Callers that explicitly want a partial view pass
    require_complete=False, which skips unverified slots; payload problems on verified slots still raise.
    URL-level only; not story-level de-duplication.
    """
    from .store import IntegrityError
    seen: set[str] = set()
    recs = store.records(sorted(slots))
    for s in sorted(slots):
        r = recs[s]
        if not r or r.get('status') != 'verified':
            if require_complete:
                raise IntegrityError(f'{s}: not verified; window incomplete')
            continue
        for row in store.read_derived(s, verify=True):
            if row['url_sha1'] in seen:
                continue
            seen.add(row['url_sha1'])
            yield s, row
