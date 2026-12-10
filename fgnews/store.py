"""Durable collection store: per-day slot manifests, compact derived rows and run reports.

Layout under a data root (a checkout of the collector-data branch, a release-bundle staging dir,
or a temp dir in tests). Every file is written atomically with deterministic bytes so that
re-running the same work produces no diff.

    collector.json                       collection epoch (first slot this data root is responsible for)
    manifests/YYYY-MM-DD.json            slot records for one UTC day
    derived/YYYY/MM/DD/<slot>.jsonl.gz   compact metadata rows (no article text)
    quarantine/<slot>.<n>.jsonl.gz       damaged payloads preserved before an explicit repair
    runs/YYYY-MM-DD/<run_id>.json        run reports (timings, bytes, outcomes)

Fail-closed rule: a slot counts as collected only if its manifest record is verified, carries every
required field, and its payload exists, matches the recorded SHA-256, decompresses, parses, satisfies
row schema v1 and has the recorded row count (verify_payload).
"""
from __future__ import annotations
import gzip
import hashlib
import io
import json
import os
import zlib
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION
from .schema import VERIFIED_REQUIRED, row_problem
from .limits import MAX_PAYLOAD_BYTES, MAX_PAYLOAD_EXPANDED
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


def encode_rows(rows: list[dict]) -> bytes:
    payload = b''.join(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n' for r in rows)
    return gzip_deterministic(payload)


class IntegrityError(ValueError):
    """Raised when an authoritative read meets a missing, corrupt or mismatched payload."""


class Store:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    # ---------- configuration ----------
    def config(self) -> dict | None:
        p = self.root / 'collector.json'
        if not p.exists():
            return None
        c = json.loads(p.read_text(encoding='utf-8'))
        if not isinstance(c, dict) or c.get('schema_version') != SCHEMA_VERSION or 'epoch' not in c:
            raise ValueError('collector.json has unexpected structure')
        stamp(c['epoch'])
        return c

    def set_epoch(self, epoch: str) -> dict:
        stamp(epoch)
        cur = self.config()
        if cur and cur['epoch'] != epoch:
            raise ValueError(f"epoch already set to {cur['epoch']}; changing it requires an explicit migration")
        c = {'schema_version': SCHEMA_VERSION, 'epoch': epoch}
        atomic_write(self.root / 'collector.json', dumps(c))
        return c

    # ---------- manifests ----------
    def manifest_path(self, day: str) -> Path:
        return self.root / 'manifests' / f'{day}.json'

    def load_day(self, day: str) -> dict:
        p = self.manifest_path(day)
        if not p.exists():
            return {'schema_version': SCHEMA_VERSION, 'day': day, 'slots': {}}
        d = json.loads(p.read_text(encoding='utf-8'))  # corrupt JSON raises: never silently reset
        if not isinstance(d, dict) or d.get('schema_version') != SCHEMA_VERSION or d.get('day') != day or not isinstance(d.get('slots'), dict):
            raise ValueError(f'manifest {p.name} has unexpected structure; refusing to overwrite')
        for s, r in d['slots'].items():
            if not isinstance(r, dict) or r.get('slot') != s or r.get('status') not in STATUSES or day_of(s) != day:
                raise ValueError(f'manifest {p.name} has a malformed record for {s}')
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
        """Apply one attempt outcome with protective transition rules; return the stored record.

        - verified is never downgraded by a later failure or provider-missing observation;
        - review_required is sticky: only resolve_review() leaves it;
        - a verified observation with a different archive SHA-256 becomes review_required and the
          original facts are kept, with the conflicting observation recorded beside them.
        """
        if outcome not in STATUSES:
            raise ValueError('unknown status ' + outcome)
        stamp(slot)
        d = self.load_day(day_of(slot))
        rec = d['slots'].get(slot, {'slot': slot, 'attempt_count': 0, 'attempts': []})
        at = at or utcnow_iso()
        prev = rec.get('status')
        new = {k: v for k, v in fields.items() if v is not None}
        if prev == 'review_required':
            status = 'review_required'
            obs = rec.get('later_observations', []) + [{'at': at, 'outcome': outcome, **new}]
            rec['later_observations'] = obs[-MAX_ATTEMPT_HISTORY:]
        elif prev == 'verified' and outcome in ('failed', 'provider_missing'):
            status = 'verified'
        elif prev == 'verified' and outcome == 'verified' and new.get('archive_sha256') not in (None, rec.get('archive_sha256')):
            status = 'review_required'
            detail = (detail + '; ' if detail else '') + 'archive SHA-256 differs from previously verified copy'
            rec['conflicting_observation'] = {'at': at, **new}
        elif outcome == 'review_required':
            status = 'review_required'
            rec['conflicting_observation'] = {'at': at, **new}
        else:
            status = outcome
            rec.update(new)
        if status == 'verified' and outcome == 'verified' and 'verified_at' not in rec:
            rec['verified_at'] = at
        rec['attempt_count'] = rec.get('attempt_count', 0) + 1
        rec['attempts'] = (rec.get('attempts', []) + [{'at': at, 'outcome': outcome, 'detail': detail[:300]}])[-MAX_ATTEMPT_HISTORY:]
        rec['status'] = status
        d['slots'][slot] = rec
        self.save_day(d)
        return rec

    def flag_provider_change(self, slot: str, listing: dict, at: str | None = None) -> dict:
        return self.record_attempt(slot, 'review_required', detail='provider listing changed after verification', at=at,
                                   provider_bytes=listing['bytes'], provider_md5=listing['md5'])

    def resolve_review(self, slot: str, decision: str, note: str, at: str | None = None) -> dict:
        """Explicit human resolution of a review_required slot.

        keep_original: the recorded verified facts and payload stand (payload must still verify).
        reset_for_recollection: the slot returns to failed so recovery may re-collect it; the old
                                payload is moved to quarantine first, never deleted.
        """
        if decision not in ('keep_original', 'reset_for_recollection') or not note.strip():
            raise ValueError('decision must be keep_original or reset_for_recollection, with a note')
        d = self.load_day(day_of(slot))
        rec = d['slots'].get(slot)
        if not rec or rec['status'] != 'review_required':
            raise ValueError('slot is not awaiting review')
        at = at or utcnow_iso()
        if decision == 'keep_original':
            rec['status'] = 'verified'
            problem = self.verify_payload(slot, rec)
            if problem:
                raise IntegrityError('cannot keep original: ' + problem)
            conflict = rec.get('conflicting_observation', {})
            if 'provider_bytes' in conflict and 'provider_md5' in conflict:
                rec['acknowledged_listing'] = {'bytes': conflict['provider_bytes'], 'md5': conflict['provider_md5']}
        else:
            self.quarantine(slot)
            rec.pop('acknowledged_listing', None)
            rec['status'] = 'failed'
            for k in ('derived_path', 'derived_sha256', 'derived_bytes', 'verified_at'):
                rec.pop(k, None)
            rec['attempt_count'] = 0
        rec.setdefault('resolutions', []).append({'at': at, 'decision': decision, 'note': note[:300]})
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

    def write_payload(self, slot: str, data: bytes) -> tuple[str, str, int]:
        p = self.derived_path(slot)
        atomic_write(p, data)
        return p.relative_to(self.root).as_posix(), hashlib.sha256(data).hexdigest(), len(data)

    def write_derived(self, slot: str, rows: list[dict]) -> tuple[str, str, int]:
        return self.write_payload(slot, encode_rows(rows))

    def quarantine(self, slot: str) -> Path | None:
        """Move a payload aside (never delete) before any repair or re-collection."""
        p = self.derived_path(slot)
        if not p.exists():
            return None
        qdir = self.root / 'quarantine'
        qdir.mkdir(parents=True, exist_ok=True)
        n = len(list(qdir.glob(f'{slot}.*.jsonl.gz')))
        target = qdir / f'{slot}.{n}.jsonl.gz'
        os.replace(p, target)
        return target

    def verify_payload(self, slot: str, rec: dict | None = None) -> str | None:
        """Return None if the slot is verified and its payload is intact; else a problem description."""
        rec = rec if rec is not None else self.get(slot)
        if not rec or rec.get('status') != 'verified':
            return 'not verified'
        missing = [k for k in VERIFIED_REQUIRED if rec.get(k) in (None, '')]
        if missing:
            return 'verified record missing fields: ' + ','.join(missing)
        p = self.derived_path(slot)
        if rec['derived_path'] != p.relative_to(self.root).as_posix():
            return 'recorded payload path differs from layout'
        if not p.exists():
            return 'payload missing'
        try:
            if p.stat().st_size > MAX_PAYLOAD_BYTES:
                return 'payload compressed size exceeds limit'
            data = p.read_bytes()
        except OSError:
            return 'payload unreadable'
        if hashlib.sha256(data).hexdigest() != rec['derived_sha256'] or len(data) != rec['derived_bytes']:
            return 'payload checksum or size mismatch'
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
                raw = f.read(MAX_PAYLOAD_EXPANDED + 1)
            if len(raw) > MAX_PAYLOAD_EXPANDED:
                return 'payload expanded size exceeds limit'
            text = raw.decode('utf-8')
            rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        except (OSError, EOFError, zlib.error, UnicodeDecodeError, ValueError):
            return 'payload not decodable'
        if len(rows) != rec['rows_written']:
            return 'payload row count mismatch'
        for r in rows:
            prob = row_problem(r)
            if prob:
                return 'payload schema invalid: ' + prob
        return None

    def read_derived(self, slot: str, *, verify: bool = True) -> list[dict]:
        if verify:
            problem = self.verify_payload(slot)
            if problem:
                raise IntegrityError(f'{slot}: {problem}')
        p = self.derived_path(slot)
        if p.stat().st_size > MAX_PAYLOAD_BYTES:
            raise IntegrityError('payload compressed size exceeds limit')
        with gzip.open(p, 'rb') as f:
            raw = f.read(MAX_PAYLOAD_EXPANDED + 1)
        if len(raw) > MAX_PAYLOAD_EXPANDED:
            raise IntegrityError('payload expanded size exceeds limit')
        return [json.loads(line) for line in raw.decode('utf-8').splitlines() if line.strip()]

    # ---------- run reports ----------
    def write_run(self, report: dict) -> Path:
        p = self.root / 'runs' / report['started'][:10] / f"{report['run_id']}.json"
        atomic_write(p, dumps(report))
        return p

    def runs(self) -> list[dict]:
        p = self.root / 'runs'
        return [json.loads(x.read_text(encoding='utf-8')) for x in sorted(p.rglob('*.json'))] if p.exists() else []
