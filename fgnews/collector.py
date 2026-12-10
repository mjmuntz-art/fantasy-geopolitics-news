"""One bounded, idempotent collection run (routine window or explicit historical range).

plan -> provider listing (planned + audit slots) -> metadata-only audit of recently verified slots ->
verified fetch (legacy acquire.fetch: size + MD5, declared-length cap) -> ZIP CRC + SHA-256 -> derive
-> payload write -> manifest update -> raw archive deleted.

Guarantees:
- Verified slots are never re-downloaded routinely. The audit compares the provider's current size/MD5
  listing for recently verified slots with the recorded values; a change flags review_required (sticky)
  without touching the original payload.
- Repairs (verified slot whose payload fails verification) never blindly overwrite: the archive must
  match the recorded archive SHA-256 and the re-derived payload must match the recorded derived SHA-256.
  Only then is the damaged file moved to quarantine/ and the original bytes restored. Any mismatch flags
  review_required and preserves everything.
- New slots: the payload is written before the manifest record. An interruption between the two leaves
  an orphan payload but no verified record, so the slot stays unresolved and is safely redone (the
  re-derived payload is byte-identical).
- A failed listing aborts the run without touching slot records (no attempts are burned).
- Raw archives exist only in a temporary work directory and are deleted after each slot.
- An OS advisory lock (fcntl.flock) makes one data root single-writer across processes on one machine;
  the OS releases it if the process dies, so there is no age-based lock breaking. It does not coordinate
  separate cloud runners: the Stage 4 workflow must add an Actions concurrency group.
- A run stops starting new slots when its time budget is spent; unfinished slots stay due.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION
from .derive import derive_rows
from .limits import MAX_ARCHIVE_BYTES, MAX_PAYLOAD_BYTES, MAX_MANIFEST_BYTES, MAX_MANIFEST_LINE
from .legacy_bridge import acquire
from .recovery import Policy, plan, plan_range
from .slots import window
from .store import Store, encode_rows, utcnow_iso

try:
    import fcntl
except ImportError:  # pragma: no cover - collector targets Linux/macOS runners
    fcntl = None


class LockBusy(RuntimeError):
    pass


class CountingOpener:
    """Wrap an opener to measure bytes transferred (for runtime and cost monitoring)."""

    def __init__(self, opener=acquire.request):
        self.opener = opener
        self.bytes = 0
        self.requests = 0

    def __call__(self, url, *a, **k):
        self.requests += 1
        resp = self.opener(url, *a, **k)
        outer = self

        class _Wrap:
            def __enter__(self_inner):
                self_inner.r = resp.__enter__() if hasattr(resp, '__enter__') else resp
                return self_inner

            def __exit__(self_inner, *exc):
                return resp.__exit__(*exc) if hasattr(resp, '__exit__') else False

            def read(self_inner, n=-1):
                b = self_inner.r.read(n)
                outer.bytes += len(b)
                return b

            def __iter__(self_inner):
                for line in self_inner.r:
                    outer.bytes += len(line)
                    yield line

        return _Wrap()


def masterlist_provider(opener):
    def provider(wanted: set[str]) -> dict:
        with opener(acquire.BASE + 'masterfilelist.txt') as f:
            total = 0
            def bounded_lines():
                nonlocal total
                for line in f:
                    total += len(line)
                    if len(line) > MAX_MANIFEST_LINE or total > MAX_MANIFEST_BYTES:
                        raise ValueError('provider listing exceeds research limits')
                    yield line
            return acquire.parse_manifest(bounded_lines(), wanted)
    provider.name = 'masterfilelist'
    return provider


def lines_provider(lines, name='file'):
    data = list(lines)

    def provider(wanted: set[str]) -> dict:
        return acquire.parse_manifest(data, wanted)
    provider.name = name
    return provider


class Lock:
    """Ownership-safe single-writer lock: an OS advisory flock held on an open file descriptor.

    Never unlinks the lock file (unlinking would let a second process lock a different inode).
    The lock disappears with the holding process, so no stale-age heuristics are needed.
    """

    def __init__(self, root: Path, run_id: str):
        self.path = Path(root) / '.collector.lock'
        self.run_id = run_id
        self.fd = None

    def __enter__(self):
        if fcntl is None:
            raise RuntimeError('fcntl advisory locks unavailable on this platform; run on Linux/macOS')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise LockBusy('data root locked by another live collector process; refusing concurrent write')
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({'run_id': self.run_id, 'pid': os.getpid(), 't': time.time()}).encode())
        self.fd = fd
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
        return False


def _du(root: Path, sub: str) -> int:
    p = root / sub
    return sum(f.stat().st_size for f in p.rglob('*') if f.is_file()) if p.exists() else 0


def _audit(store, listing, slots, at):
    out = {'checked': 0, 'unchanged': 0, 'acknowledged': [], 'flagged_review': [], 'not_listed': []}
    recs = store.records(slots)
    for s in slots:
        r, item = recs[s], listing.get(s)
        if not r or r['status'] != 'verified':
            continue
        out['checked'] += 1
        if item is None:
            out['not_listed'].append(s)  # provider no longer lists it: report, do not alter verified data
        elif (item['bytes'], item['md5']) != (r.get('provider_bytes'), r.get('provider_md5')):
            if r.get('acknowledged_listing') == {'bytes': item['bytes'], 'md5': item['md5']}:
                out['acknowledged'].append(s)
            else:
                store.flag_provider_change(s, item, at=at)
                out['flagged_review'].append(s)
        else:
            out['unchanged'] += 1
    return out


def _collect_slot(store, slot, item, tmp, counter, at, repair: bool):
    rec = store.get(slot)
    if type(item['bytes']) is not int or not 0 < item['bytes'] <= MAX_ARCHIVE_BYTES:
        raise ValueError('declared archive size exceeds research limits')
    path, origin = acquire.fetch(item, tmp, counter)
    try:
        data = path.read_bytes()
    finally:
        path.unlink(missing_ok=True)
    sha = hashlib.sha256(data).hexdigest()
    rows, stats = derive_rows(data)
    payload = encode_rows(rows)
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError('derived payload size exceeds research limits')
    dsha = hashlib.sha256(payload).hexdigest()
    if repair:
        if (item['bytes'], item['md5']) != (rec.get('provider_bytes'), rec.get('provider_md5')) or sha != rec.get('archive_sha256'):
            store.record_attempt(slot, 'review_required', detail='repair blocked: archive differs from verified record', at=at,
                                 provider_bytes=item['bytes'], provider_md5=item['md5'], archive_sha256=sha)
            return {'status': 'review_required', 'reason': 'repair_archive_mismatch'}
        if dsha != rec.get('derived_sha256'):
            store.record_attempt(slot, 'review_required', detail='repair blocked: re-derived payload differs from recorded checksum', at=at,
                                 derived_sha256=dsha)
            return {'status': 'review_required', 'reason': 'repair_derived_mismatch'}
        q = store.quarantine(slot)
        store.write_payload(slot, payload)
        store.record_attempt(slot, 'verified', detail='repaired from identical archive' + (f'; damaged copy at {q.relative_to(store.root).as_posix()}' if q else ''), at=at)
        return {'status': 'verified', 'repaired': True, 'archive_bytes': item['bytes'], 'derived_bytes': len(payload)}
    rel, dsha, dbytes = store.write_payload(slot, payload)  # payload first; manifest marks it authoritative
    rec = store.record_attempt(slot, 'verified', detail=origin, at=at, provider_bytes=item['bytes'], provider_md5=item['md5'],
                               archive_sha256=sha, derived_path=rel, derived_sha256=dsha, derived_bytes=dbytes, **stats)
    return {'status': rec['status'], 'archive_bytes': item['bytes'], 'derived_bytes': dbytes, **stats}


def collect(data_root: Path | str, *, now: datetime | None = None, provider=None, opener=None,
            policy: Policy = Policy(), time_budget_s: float = 900, workdir: Path | None = None,
            run_id: str | None = None, epoch: str | None = None, recover_range: tuple[str, str] | None = None,
            retry_exhausted: bool = False) -> dict:
    root = Path(data_root)
    store = Store(root)
    now = now or datetime.now(timezone.utc)
    run_id = run_id or now.strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    counter = CountingOpener(opener or acquire.request)
    provider = provider or masterlist_provider(counter)
    t0 = time.monotonic()
    report = {'schema_version': SCHEMA_VERSION, 'run_id': run_id, 'started': utcnow_iso(), 'clock_now': now.isoformat(),
              'policy': policy.__dict__, 'provider': getattr(provider, 'name', 'custom'),
              'mode': 'range' if recover_range else 'routine', 'outcomes': []}
    with Lock(root, run_id):
        if store.config() is None:
            first = window(now, policy.lookback_hours, policy.settle_minutes)
            store.set_epoch(epoch or first[0])
            report['epoch_initialized'] = store.config()['epoch']
        elif epoch and epoch != store.config()['epoch']:
            raise ValueError('requested epoch differs from the persisted epoch')
        pl = plan_range(store, now, *recover_range, policy, retry_exhausted=retry_exhausted) if recover_range else plan(store, now, policy)
        report['plan'] = pl
        repairs = set(pl['repairs_planned'])
        tmp = Path(tempfile.mkdtemp(prefix='fg_raw_', dir=workdir))
        try:
            wanted = set(pl['planned']) | set(pl['audit'])
            try:
                listing = provider(wanted) if wanted else {}
            except Exception as e:  # listing failure: no slot attempts recorded
                report['fatal_error'] = f'provider listing failed: {type(e).__name__}: {e}'
                listing = None
            at = now.replace(microsecond=0).isoformat()  # attempts use the run clock, so backoff is consistent
            if listing is not None and pl['audit']:
                report['audit'] = _audit(store, listing, pl['audit'], at)
            for slot in (pl['planned'] if listing is not None else []):
                if time.monotonic() - t0 > time_budget_s:
                    report['stopped_for_time_budget'] = True
                    break
                st = time.monotonic()
                out = {'slot': slot}
                try:
                    item = listing.get(slot)
                    if item is None:
                        store.record_attempt(slot, 'provider_missing', detail='not listed by provider', at=at)
                        out['status'] = 'provider_missing'
                    else:
                        out.update(_collect_slot(store, slot, item, tmp, counter, at, slot in repairs))
                except Exception as e:
                    store.record_attempt(slot, 'failed', detail=f'{type(e).__name__}: {e}', at=at)
                    out.update(status='failed', error=f'{type(e).__name__}: {e}'[:300])
                out['seconds'] = round(time.monotonic() - st, 3)
                report['outcomes'].append(out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        report['finished'] = utcnow_iso()
        report['seconds'] = round(time.monotonic() - t0, 3)
        report['network'] = {'requests': counter.requests, 'bytes_received': counter.bytes}
        report['totals'] = {k: sum(o.get(k, 0) for o in report['outcomes']) for k in ('archive_bytes', 'derived_bytes', 'rows_written')}
        report['status_counts'] = {s: sum(o['status'] == s for o in report['outcomes']) for s in ('verified', 'failed', 'provider_missing', 'review_required')}
        report['store_bytes_after'] = {d: _du(root, d) for d in ('manifests', 'derived', 'quarantine', 'runs')}
        store.write_run(report)
    return report
