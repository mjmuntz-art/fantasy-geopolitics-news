"""Storage, runtime, recovery and cost monitoring for a data root. Read-only.

Projections are ESTIMATES computed from measured per-slot sizes in the store. Stated assumptions are
returned alongside every projection so reviewers can recompute them. Platform limits listed here are
configurable reminders to re-verify against current GitHub documentation before choosing storage.
"""
from __future__ import annotations
import hashlib
import math
import time
from datetime import datetime, timezone

from .derive import iter_unique
from .recovery import Policy, plan
from .store import Store

SLOTS_PER_DAY = 96
DEFAULTS = {
    'runs_per_day': 24,                 # hourly manual-approved cadence assumption (no schedule active)
    'semester_weeks': 18,
    'git_pack_compression_for_json': 0.25,  # assumed delta/zlib factor for rewritten manifest revisions
    'branch_warn_bytes': 500 * 1024 ** 2,   # keep the data branch small (re-verify GitHub guidance)
    'branch_limit_bytes': 1024 ** 3,
    'release_asset_limit_bytes': 2 * 1024 ** 3,  # per-asset limit to re-verify in GitHub docs
    'private_repo_free_minutes': 2000,      # GitHub Free private allowance; public standard runners are free
}


def _files(root, sub):
    p = root / sub
    return [f for f in p.rglob('*') if f.is_file()] if p.exists() else []


def status(data_root, now: datetime | None = None, policy: Policy = Policy(), assumptions: dict | None = None) -> dict:
    a = {**DEFAULTS, **(assumptions or {})}
    store = Store(data_root)
    root = store.root
    now = now or datetime.now(timezone.utc)
    days = {}
    verified_slots = []
    derived_bytes = []
    for day in store.all_days():
        recs = store.load_day(day)['slots']
        c = {}
        for s, r in recs.items():
            c[r['status']] = c.get(r['status'], 0) + 1
            if r['status'] == 'verified':
                verified_slots.append(s)
                derived_bytes.append(r.get('derived_bytes', 0))
        days[day] = c
    sizes = {sub: sum(f.stat().st_size for f in _files(root, sub)) for sub in ('manifests', 'derived', 'runs')}
    n_manifest_days = max(1, len(_files(root, 'manifests')))
    runs = store.runs()
    n_runs = max(1, len(runs))
    per_slot = (sum(derived_bytes) / len(derived_bytes)) if derived_bytes else None
    per_manifest_day = sizes['manifests'] / n_manifest_days
    per_run_report = sizes['runs'] / n_runs if runs else 0

    projection = None
    if per_slot is not None:
        daily = per_slot * SLOTS_PER_DAY + per_manifest_day + per_run_report * a['runs_per_day']
        manifest_revisions = a['runs_per_day'] * per_manifest_day * a['git_pack_compression_for_json']
        branch_daily_history = daily + manifest_revisions
        weekly_bundle = per_slot * SLOTS_PER_DAY * 7 + per_manifest_day * 7
        sem = a['semester_weeks'] * 7
        projection = {
            'bytes_per_day_current_files': round(daily),
            'collector_data_branch': {
                'history_bytes_per_day_est': round(branch_daily_history),
                'semester_bytes_est': round(branch_daily_history * sem),
                'days_until_warn_est': math.floor(a['branch_warn_bytes'] / branch_daily_history),
                'days_until_limit_est': math.floor(a['branch_limit_bytes'] / branch_daily_history),
                'note': 'Git keeps every manifest revision; derived files are immutable so they are stored once.'},
            'release_assets_weekly': {
                'bundle_bytes_est': round(weekly_bundle),
                'bundles_per_semester': a['semester_weeks'],
                'bundle_vs_asset_limit': round(weekly_bundle / a['release_asset_limit_bytes'], 6),
                'note': 'No Git history growth; data become durable only when a weekly bundle is uploaded.'},
        }
    secs = [r.get('seconds', 0) for r in runs]
    billed = [math.ceil(s / 60) if s else 1 for s in secs]
    runtime = None
    if runs:
        monthly = (sum(billed) / len(billed)) * a['runs_per_day'] * 30
        runtime = {'runs': len(runs), 'mean_seconds': round(sum(secs) / len(secs), 3), 'max_seconds': max(secs),
                   'mean_billed_minutes_per_run': round(sum(billed) / len(billed), 2),
                   'projected_minutes_per_month_at_cadence': round(monthly),
                   'cost_public_repo_standard_runner_usd': 0.0,
                   'share_of_private_free_minutes': round(monthly / a['private_repo_free_minutes'], 3),
                   'network_bytes_total': sum((r.get('network') or {}).get('bytes_received', 0) for r in runs)}
    integrity = []
    intact = []
    for sl in verified_slots:
        rec = store.get(sl)
        p = store.derived_path(sl)
        if not p.exists():
            integrity.append({'slot': sl, 'problem': 'verified slot has no derived file'})
        elif rec.get('derived_sha256') and hashlib.sha256(p.read_bytes()).hexdigest() != rec['derived_sha256']:
            integrity.append({'slot': sl, 'problem': 'derived file checksum differs from manifest'})
        else:
            intact.append(sl)
    t = time.perf_counter()
    rows = sum(1 for _ in iter_unique(store, intact))
    restore = {'verified_slots_read': len(intact), 'unique_rows': rows, 'seconds': round(time.perf_counter() - t, 4)}
    pl = plan(store, now, policy)
    return {'generated_at': now.isoformat(), 'days': days, 'store_bytes': sizes,
            'measured': {'verified_slots': len(verified_slots), 'mean_derived_bytes_per_slot': round(per_slot) if per_slot else None,
                         'mean_manifest_bytes_per_day': round(per_manifest_day), 'mean_run_report_bytes': round(per_run_report)},
            'integrity_problems': integrity, 'projection_estimates': projection, 'runtime': runtime, 'restore_measurement': restore,
            'recovery_outlook': {k: pl[k] for k in ('expected', 'state_counts', 'backlog_after_run', 'unresolved', 'provider_gaps')},
            'assumptions': a,
            'warnings': ([] if not projection or projection['collector_data_branch']['days_until_warn_est'] > 180
                         else ['data branch projected to pass warn threshold within ~6 months; prefer release assets or reduce derived fields'])}
