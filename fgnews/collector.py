"""One bounded, idempotent collection run.

plan -> provider listing for planned slots -> verified fetch (legacy acquire.fetch: size + MD5)
-> ZIP CRC + SHA-256 -> derive compact rows -> atomic writes -> manifest update -> raw archive deleted.

Guarantees:
- Verified slots are never re-downloaded or rewritten (recovery never plans them).
- A failed listing aborts the run without touching slot records (no attempts are burned).
- Raw archives exist only in a temporary work directory and are deleted after each slot.
- A lock file prevents two writers on one data root; stale locks (> 2 h) are reported, then broken.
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
from .legacy_bridge import acquire
from .recovery import Policy, plan
from .store import Store, utcnow_iso

LOCK_STALE_SECONDS = 7200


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
            return acquire.parse_manifest(f, wanted)
    provider.name = 'masterfilelist'
    return provider


def lines_provider(lines, name='file'):
    data = list(lines)

    def provider(wanted: set[str]) -> dict:
        return acquire.parse_manifest(data, wanted)
    provider.name = name
    return provider


class Lock:
    def __init__(self, root: Path, run_id: str):
        self.path = Path(root) / '.collector.lock'
        self.run_id = run_id
        self.broke_stale = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = json.loads(self.path.read_text() or '{}')
            if time.time() - info.get('t', 0) < LOCK_STALE_SECONDS:
                raise RuntimeError(f"data root locked by run {info.get('run_id')}; refusing concurrent write")
            self.broke_stale = info
            self.path.unlink()
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, 'w') as f:
            json.dump({'run_id': self.run_id, 't': time.time()}, f)
        return self

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)
        return False


def _du(root: Path, sub: str) -> int:
    p = root / sub
    return sum(f.stat().st_size for f in p.rglob('*') if f.is_file()) if p.exists() else 0


def collect(data_root: Path | str, *, now: datetime | None = None, provider=None, opener=None,
            policy: Policy = Policy(), time_budget_s: float = 900, workdir: Path | None = None,
            run_id: str | None = None) -> dict:
    root = Path(data_root)
    store = Store(root)
    now = now or datetime.now(timezone.utc)
    run_id = run_id or now.strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    counter = CountingOpener(opener or acquire.request)
    provider = provider or masterlist_provider(counter)
    t0 = time.monotonic()
    report = {'schema_version': SCHEMA_VERSION, 'run_id': run_id, 'started': utcnow_iso(), 'clock_now': now.isoformat(),
              'policy': policy.__dict__, 'provider': getattr(provider, 'name', 'custom'), 'outcomes': []}
    with Lock(root, run_id) as lock:
        if lock.broke_stale:
            report['broke_stale_lock'] = lock.broke_stale
        pl = plan(store, now, policy)
        report['plan'] = pl
        tmp = Path(tempfile.mkdtemp(prefix='fg_raw_', dir=workdir))
        try:
            try:
                listing = provider(set(pl['planned'])) if pl['planned'] else {}
            except Exception as e:  # listing failure: no slot attempts recorded
                report['fatal_error'] = f'provider listing failed: {type(e).__name__}: {e}'
                listing = None
            for slot in (pl['planned'] if listing is not None else []):
                if time.monotonic() - t0 > time_budget_s:
                    report['stopped_for_time_budget'] = True
                    break
                st = time.monotonic()
                at = now.replace(microsecond=0).isoformat()  # attempts use the run clock, so backoff is consistent
                out = {'slot': slot}
                try:
                    item = listing.get(slot)
                    if item is None:
                        store.record_attempt(slot, 'provider_missing', detail='not listed by provider', at=at)
                        out['status'] = 'provider_missing'
                    else:
                        path, origin = acquire.fetch(item, tmp, counter)
                        try:
                            data = path.read_bytes()
                            sha = hashlib.sha256(data).hexdigest()
                            rows, stats = derive_rows(data)
                            rel, dsha, dbytes = store.write_derived(slot, rows)
                            rec = store.record_attempt(slot, 'verified', detail=origin, at=at, provider_bytes=item['bytes'],
                                                       provider_md5=item['md5'], archive_sha256=sha, derived_path=rel,
                                                       derived_sha256=dsha, derived_bytes=dbytes, **stats)
                            out.update(status=rec['status'], archive_bytes=item['bytes'], derived_bytes=dbytes, **stats)
                        finally:
                            path.unlink(missing_ok=True)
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
        report['store_bytes_after'] = {d: _du(root, d) for d in ('manifests', 'derived', 'runs')}
        store.write_run(report)
    return report
