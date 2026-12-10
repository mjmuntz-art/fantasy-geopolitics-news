"""Durable collection store: per-day slot manifests, compact derived rows and run reports.

Layout under a data root (a checkout of the collector-data branch, a release-bundle staging dir,
or a temp dir in tests). Every file is written atomically with deterministic bytes so that
re-running the same work produces no diff.

    manifests/YYYY-MM-DD.json            slot records for one UTC day
    derived/YYYY/MM/DD/<slot>.jsonl.gz   compact metadata rows (no article text)
    runs/YYYY-MM-DD/<run_id>.json        run reports (timings, bytes, outcomes)
"""
from __future__ import annotations
import gzip
import hashlib
import io
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION
from .slots import day_of, stamp

STATUSES = ('verified', 'failed', 'provider_missing', 'review_required')
MAX_ATTEMPT_HISTORY = 10


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def dumps(obj) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=1, ensure_ascii=False) + '\n').encode('utf-8')


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def gzip_deterministic(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode='wb', mtime=0, filename='') as g:
        g.write(data)
    return buf.getvalue()


class Store:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    # ---------- manifests ----------
    def manifest_path(self, day: str) -> Path:
        return self.root / 'manifests' / f'{day}.json'

    def load_day(self, day: str) -> dict:
        p = self.manifest_path(day)
        if not p.exists():
            return {'schema_version': SCHEMA_VERSION, 'day': day, 'slots': {}}
        d = json.loads(p.read_text(encoding='utf-8'))  # corrupt JSON raises: never silently reset
        if d.get('schema_version') != SCHEMA_VERSION or d.get('day') != day or not isinstance(d.get('slots'), dict):
            raise ValueError(f'manifest {p.name} has unexpected structure; refusing to overwrite')
        return d

    def save_day(self, d: dict) -> None:
        atomic_write(self.manifest_path(d['day']), dumps(d))

    def get(self, slot: str) -> dict | None:
        return self.load_day(day_of(slot))['slots'].get(slot)

    def records(self, slots: list[str]) -> dict[str, dict | None]:
        cache: dict[str, dict] = {}
        out = {}
        for s in slots:
            day = day_of(s)
            if day not in cache:
                cache[day] = self.load_day(day)
            out[s] = cache[day]['slots'].get(s)
        return out

    def record_attempt(self, slot: str, outcome: str, *, detail: str = '', at: str | None = None, **fields) -> dict:
        """Apply one attempt outcome with protective transition rules; return the stored record."""
        if outcome not in STATUSES:
            raise ValueError('unknown status ' + outcome)
        stamp(slot)
        d = self.load_day(day_of(slot))
        rec = d['slots'].get(slot, {'slot': slot, 'attempt_count': 0, 'attempts': []})
        at = at or utcnow_iso()
        prev = rec.get('status')
        if prev == 'verified' and outcome in ('failed', 'provider_missing'):
            # A verified slot is never downgraded by a later transient problem.
            status = 'verified'
        elif prev in ('verified', 'review_required') and outcome == 'verified' and rec.get('archive_sha256') and fields.get('archive_sha256') and fields['archive_sha256'] != rec['archive_sha256']:
            status = 'review_required'
            detail = (detail + '; ' if detail else '') + 'archive SHA-256 differs from previously verified copy'
        else:
            status = outcome
        rec['attempt_count'] = rec.get('attempt_count', 0) + 1
        rec['attempts'] = (rec.get('attempts', []) + [{'at': at, 'outcome': outcome, 'detail': detail[:300]}])[-MAX_ATTEMPT_HISTORY:]
        rec['status'] = status
        if status == outcome:  # only accept new facts when the transition was accepted
            rec.update({k: v for k, v in fields.items() if v is not None})
        elif status == 'review_required':
            rec['conflicting_observation'] = {k: v for k, v in fields.items() if v is not None}
        if status == 'verified' and 'verified_at' not in rec:
            rec['verified_at'] = at
        d['slots'][slot] = rec
        self.save_day(d)
        return rec

    def flag_provider_change(self, slot: str, listing: dict, at: str | None = None) -> dict:
        d = self.load_day(day_of(slot))
        rec = d['slots'][slot]
        rec['status'] = 'review_required'
        rec['conflicting_observation'] = {'provider_bytes': listing['bytes'], 'provider_md5': listing['md5'], 'observed_at': at or utcnow_iso()}
        d['slots'][slot] = rec
        self.save_day(d)
        return rec

    def all_days(self) -> list[str]:
        p = self.root / 'manifests'
        return sorted(x.stem for x in p.glob('*.json')) if p.exists() else []

    # ---------- derived rows ----------
    def derived_path(self, slot: str) -> Path:
        stamp(slot)
        return self.root / 'derived' / slot[:4] / slot[4:6] / slot[6:8] / f'{slot}.jsonl.gz'

    def write_derived(self, slot: str, rows: list[dict]) -> tuple[str, str, int]:
        payload = b''.join(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n' for r in rows)
        data = gzip_deterministic(payload)
        p = self.derived_path(slot)
        atomic_write(p, data)
        return p.relative_to(self.root).as_posix(), hashlib.sha256(data).hexdigest(), len(data)

    def read_derived(self, slot: str) -> list[dict]:
        with gzip.open(self.derived_path(slot), 'rt', encoding='utf-8') as f:
            return [json.loads(line) for line in f if line.strip()]

    # ---------- run reports ----------
    def write_run(self, report: dict) -> Path:
        p = self.root / 'runs' / report['started'][:10] / f"{report['run_id']}.json"
        atomic_write(p, dumps(report))
        return p

    def runs(self) -> list[dict]:
        p = self.root / 'runs'
        return [json.loads(x.read_text(encoding='utf-8')) for x in sorted(p.rglob('*.json'))] if p.exists() else []
