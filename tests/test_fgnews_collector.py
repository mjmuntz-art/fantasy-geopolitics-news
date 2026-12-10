import hashlib
import json
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fgnews import slots  # noqa: E402
from fgnews.__main__ import main as cli  # noqa: E402
from fgnews.collector import collect  # noqa: E402
from fgnews.monitor import status  # noqa: E402
from fgnews.recovery import Policy, completeness  # noqa: E402
from fgnews.store import Store  # noqa: E402
import fg_fixtures as fx  # noqa: E402
from test_fgnews_core import NOW  # noqa: E402

POL = Policy(lookback_hours=3, max_slots=8, reserve_recent=4)


def tree_hash(root: Path, skip=('runs',)) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file() and p.relative_to(root).parts[0] not in skip}


class Collector(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.root = Path(self.d.name) / 'data'
        self.work = Path(self.d.name) / 'work'
        self.work.mkdir()
        self.window = slots.window(NOW, 3)
        shared = 'https://wire.example.com/syndicated'
        self.server = fx.FakeServer({s: fx.archive(s, fx.default_rows(s, 3, shared_url=shared)) for s in self.window})

    def tearDown(self):
        self.d.cleanup()

    def run_once(self, now=NOW, **kw):
        return collect(self.root, now=now, opener=self.server, policy=POL, workdir=self.work, **kw)

    def test_full_recovery_then_idempotent(self):
        r1 = self.run_once()
        self.assertEqual(r1['status_counts']['verified'], 8)
        r2 = self.run_once()
        self.assertEqual(r2['status_counts']['verified'], 4)  # backlog: 12 expected, 8 then 4
        before = tree_hash(self.root)
        n_archive_requests = len(self.server.archive_requests)
        r3 = self.run_once()
        self.assertEqual(r3['plan']['planned'], [])
        self.assertEqual(len(self.server.archive_requests), n_archive_requests)  # nothing re-downloaded
        self.assertEqual(tree_hash(self.root), before)                           # no data changes
        c = completeness(Store(self.root), self.window[0], slots.fmt(slots.stamp(self.window[-1]) + slots.STEP))
        self.assertTrue(c['complete'])
        self.assertEqual(list(self.work.iterdir()), [])  # raw archives never persist

    def test_bad_checksum_fails_then_recovers_after_backoff(self):
        bad = self.window[-1]
        self.server.corrupt_md5.add(bad)
        r = self.run_once()
        self.assertEqual([o['status'] for o in r['outcomes'] if o['slot'] == bad], ['failed'])
        self.assertEqual(Store(self.root).get(bad)['status'], 'failed')
        self.server.corrupt_md5.clear()
        later = NOW + timedelta(minutes=20)
        self.run_once(now=later)
        self.run_once(now=later + timedelta(minutes=1))
        self.assertEqual(Store(self.root).get(bad)['status'], 'verified')

    def test_provider_missing_then_gap_not_retried(self):
        gone = self.window[0]
        self.server.listed.discard(gone)
        self.run_once()
        self.assertEqual(Store(self.root).get(gone)['status'], 'provider_missing')
        r = collect(self.root, now=NOW + timedelta(hours=80), opener=self.server, policy=Policy(lookback_hours=84, max_slots=0), workdir=self.work)
        self.assertIn(gone, r['plan']['provider_gaps'])

    def test_listing_failure_burns_no_attempts(self):
        self.server.fail_listing = True
        r = self.run_once()
        self.assertIn('provider listing failed', r['fatal_error'])
        self.assertEqual(Store(self.root).all_days(), [])
        self.assertEqual(self.server.archive_requests, [])

    def test_truncated_or_oversized_archive_fails_cleanly(self):
        s1, s2 = self.window[-1], self.window[-2]
        self.server.serve_override[s1] = self.server.archives[s1][:100]          # truncated download
        self.server.serve_override[s2] = self.server.archives[s2] + b'extra'      # longer than declared
        r = self.run_once()
        got = {o['slot']: o for o in r['outcomes']}
        self.assertEqual(got[s1]['status'], 'failed')
        self.assertEqual(got[s2]['status'], 'failed')
        self.assertIn('exceeds declared length', got[s2]['error'])
        self.assertFalse(Store(self.root).derived_path(s1).exists())
        self.assertEqual(list(self.work.iterdir()), [])

    def test_lock_blocks_concurrent_and_breaks_stale(self):
        self.root.mkdir(parents=True)
        lock = self.root / '.collector.lock'
        lock.write_text(json.dumps({'run_id': 'other', 't': time.time()}))
        with self.assertRaises(RuntimeError):
            self.run_once()
        lock.write_text(json.dumps({'run_id': 'old', 't': time.time() - 3 * 3600}))
        r = self.run_once()
        self.assertEqual(r['broke_stale_lock']['run_id'], 'old')
        self.assertFalse(lock.exists())

    def test_time_budget_stops_before_new_slots(self):
        r = self.run_once(time_budget_s=-1)
        self.assertTrue(r['stopped_for_time_budget'])
        self.assertEqual(r['outcomes'], [])
        self.assertEqual(Store(self.root).all_days(), [])

    def test_us_reference_only_in_stored_rows(self):
        self.run_once()
        st = Store(self.root)
        for s in self.window[:2]:
            for row in st.read_derived(s):
                self.assertNotIn('country:US', row['locs'])

    def test_run_report_and_monitor(self):
        self.run_once()
        self.run_once()
        m = status(self.root, NOW, POL)
        self.assertEqual(m['measured']['verified_slots'], 12)
        self.assertGreater(m['measured']['mean_derived_bytes_per_slot'], 0)
        self.assertEqual(m['runtime']['runs'], 2)
        self.assertEqual(m['runtime']['cost_public_repo_standard_runner_usd'], 0.0)
        self.assertEqual(m['restore_measurement']['unique_rows'], 12 * 3 + 1)  # shared URL kept once
        b = m['projection_estimates']['collector_data_branch']
        self.assertGreater(b['history_bytes_per_day_est'], m['projection_estimates']['bytes_per_day_current_files'])
        self.assertEqual(m['recovery_outlook']['backlog_after_run'], 0)

    def test_monitor_flags_lost_or_altered_derived_files(self):
        self.run_once()
        st = Store(self.root)
        a, b = self.window[-1], self.window[-2]
        st.derived_path(a).unlink()
        st.derived_path(b).write_bytes(b'tampered')
        probs = {p['slot']: p['problem'] for p in status(self.root, NOW, POL)['integrity_problems']}
        self.assertIn('no derived file', probs[a])
        self.assertIn('checksum differs', probs[b])


class Cli(unittest.TestCase):
    def test_status_and_completeness_commands(self):
        with tempfile.TemporaryDirectory() as d:
            Store(d).record_attempt('20261210120000', 'verified', archive_sha256='a')
            self.assertEqual(cli(['completeness', '--data', d, '20261210120000', '20261210121500']), 0)
            self.assertEqual(cli(['completeness', '--data', d, '20261210120000', '20261210123000']), 2)
            self.assertEqual(cli(['status', '--data', d, '--now', '2026-12-10T13:00:00Z']), 0)


if __name__ == '__main__':
    unittest.main()
