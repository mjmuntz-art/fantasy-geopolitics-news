import hashlib
import multiprocessing as mp
import os
import signal
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fgnews import collector as col, slots  # noqa: E402
from fgnews.__main__ import main as cli  # noqa: E402
from fgnews.collector import Lock, LockBusy, collect  # noqa: E402
from fgnews.monitor import status  # noqa: E402
from fgnews.recovery import Policy, completeness, inventory  # noqa: E402
from fgnews.store import Store  # noqa: E402
import fg_fixtures as fx  # noqa: E402
from test_fgnews_core import NOW  # noqa: E402

POL = Policy(lookback_hours=3, max_slots=8, reserve_recent=4)


def tree_hash(root: Path, skip=('runs',)) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file() and p.relative_to(root).parts[0] not in skip and p.name != '.collector.lock'}


def _hold_lock(root, ready, release):
    with Lock(Path(root), 'child'):
        ready.set()
        release.wait(30)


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
        return collect(self.root, now=now, opener=self.server, policy=kw.pop('policy', POL), workdir=self.work, **kw)

    def end(self):
        return slots.fmt(slots.stamp(self.window[-1]) + slots.STEP)

    def complete_all(self):
        self.run_once()
        self.run_once()
        self.assertTrue(completeness(Store(self.root), self.window[0], self.end())['complete'])

    def test_full_recovery_then_idempotent_newest_first(self):
        r1 = self.run_once()
        self.assertEqual(r1['epoch_initialized'], self.window[0])
        self.assertEqual([o['slot'] for o in r1['outcomes']][:4], sorted(self.window, reverse=True)[:4])
        self.assertEqual(r1['status_counts']['verified'], 8)
        self.run_once()
        before = tree_hash(self.root)
        n = len(self.server.archive_requests)
        r3 = self.run_once()
        self.assertEqual(r3['plan']['planned'], [])
        self.assertEqual(r3['audit']['unchanged'], 12)
        self.assertEqual(len(self.server.archive_requests), n)  # verified slots never re-downloaded
        self.assertEqual(tree_hash(self.root), before)
        self.assertTrue(completeness(Store(self.root), self.window[0], self.end())['complete'])
        self.assertEqual(list(self.work.iterdir()), [])

    def test_bad_checksum_fails_then_recovers_after_backoff(self):
        bad = self.window[-1]
        self.server.corrupt_md5.add(bad)
        r = self.run_once()
        self.assertEqual([o['status'] for o in r['outcomes'] if o['slot'] == bad], ['failed'])
        self.server.corrupt_md5.clear()
        later = NOW + timedelta(minutes=20)
        self.run_once(now=later)
        self.run_once(now=later + timedelta(minutes=1))
        self.assertIsNone(Store(self.root).verify_payload(bad))

    def test_checksum_valid_malformed_archive_never_counts(self):
        s = self.window[-1]
        self.server.archives[s] = fx.archive(s, ['not a gkg record'] * 20)
        r = self.run_once()
        out = next(o for o in r['outcomes'] if o['slot'] == s)
        self.assertEqual(out['status'], 'failed')
        self.assertIn('ArchiveContentError', out['error'])
        self.assertFalse(completeness(Store(self.root), s, self.end())['complete'])

    def test_listing_failure_burns_no_attempts(self):
        self.server.fail_listing = True
        r = self.run_once()
        self.assertIn('provider listing failed', r['fatal_error'])
        self.assertEqual(Store(self.root).all_days(), [])
        self.assertEqual(self.server.archive_requests, [])

    def test_truncated_or_oversized_archive_fails_cleanly(self):
        s1, s2 = self.window[-1], self.window[-2]
        self.server.serve_override[s1] = self.server.archives[s1][:100]
        self.server.serve_override[s2] = self.server.archives[s2] + b'extra'
        got = {o['slot']: o for o in self.run_once()['outcomes']}
        self.assertEqual((got[s1]['status'], got[s2]['status']), ('failed', 'failed'))
        self.assertIn('exceeds declared length', got[s2]['error'])
        self.assertFalse(Store(self.root).derived_path(s1).exists())
        self.assertEqual(list(self.work.iterdir()), [])

    def test_provider_change_detected_by_audit_and_sticky(self):
        self.complete_all()
        st = Store(self.root)
        s = self.window[-1]
        orig = dict(st.get(s))
        payload = st.derived_path(s).read_bytes()
        self.server.archives[s] = fx.archive(s, fx.default_rows(s, 4))  # provider replaces content
        r = self.run_once()
        self.assertEqual(r['audit']['flagged_review'], [s])
        rec = st.get(s)
        self.assertEqual(rec['status'], 'review_required')
        self.assertEqual((rec['archive_sha256'], rec['derived_sha256']), (orig['archive_sha256'], orig['derived_sha256']))
        self.assertEqual(st.derived_path(s).read_bytes(), payload)  # original payload untouched
        r2 = self.run_once()  # restart: still flagged, never re-collected automatically
        self.assertNotIn(s, r2['plan']['planned'])
        self.assertEqual(st.get(s)['status'], 'review_required')
        self.assertFalse(completeness(st, s, self.end())['complete'])
        self.assertEqual(cli(['resolve-review', '--data', str(self.root), s, 'keep_original', '--note', 'test']), 0)
        self.assertTrue(completeness(st, s, self.end())['complete'])

    def test_repair_restores_identical_bytes_with_quarantine(self):
        self.complete_all()
        st = Store(self.root)
        a, b = self.window[-1], self.window[-2]
        good_a, good_b = st.derived_path(a).read_bytes(), st.derived_path(b).read_bytes()
        st.derived_path(a).unlink()
        st.derived_path(b).write_bytes(b'tampered')
        self.assertFalse(completeness(st, self.window[0], self.end())['complete'])
        r = self.run_once()
        self.assertEqual(sorted(r['plan']['repairs_planned']), sorted([a, b]))
        self.assertEqual((st.derived_path(a).read_bytes(), st.derived_path(b).read_bytes()), (good_a, good_b))
        self.assertEqual([p.read_bytes() for p in (self.root / 'quarantine').iterdir()], [b'tampered'])
        self.assertTrue(completeness(st, self.window[0], self.end())['complete'])

    def test_repair_blocked_when_rederived_payload_differs(self):
        self.complete_all()
        st = Store(self.root)
        s = self.window[-1]
        st.derived_path(s).unlink()
        real = col.derive_rows

        def changed(data):
            rows, stats = real(data)
            rows[0] = dict(rows[0], title='different')
            return rows, stats
        with mock.patch.object(col, 'derive_rows', changed):
            r = self.run_once()
        self.assertEqual(next(o for o in r['outcomes'] if o['slot'] == s)['reason'], 'repair_derived_mismatch')
        self.assertEqual(st.get(s)['status'], 'review_required')
        self.assertFalse(st.derived_path(s).exists())  # nothing silently substituted

    def test_interrupted_between_payload_and_manifest(self):
        s = self.window[-1]
        real = Store.record_attempt
        calls = {'n': 0}

        def flaky(self_, slot, outcome, **kw):
            if slot == s and outcome == 'verified' and calls['n'] == 0:
                calls['n'] += 1
                raise OSError('simulated crash after payload write')
            return real(self_, slot, outcome, **kw)
        with mock.patch.object(Store, 'record_attempt', flaky):
            self.run_once()
        st = Store(self.root)
        self.assertTrue(st.derived_path(s).exists())  # orphan payload
        self.assertEqual(st.get(s)['status'], 'failed')  # but not authoritative
        self.assertFalse(completeness(st, s, self.end())['complete'])
        orphan = st.derived_path(s).read_bytes()
        self.run_once(now=NOW + timedelta(minutes=20))
        self.run_once(now=NOW + timedelta(minutes=21))
        self.assertIsNone(st.verify_payload(s))
        self.assertEqual(st.derived_path(s).read_bytes(), orphan)  # redo is byte-identical

    def test_hard_abort_between_payload_and_manifest(self):
        s = self.window[-1]
        real = Store.record_attempt

        def die(self_, slot, outcome, **kw):
            if slot == s and outcome == 'verified':
                raise KeyboardInterrupt('process killed')
            return real(self_, slot, outcome, **kw)
        with mock.patch.object(Store, 'record_attempt', die), self.assertRaises(KeyboardInterrupt):
            self.run_once()
        st = Store(self.root)
        self.assertIsNone(st.get(s))  # no record at all: still expected and due
        self.run_once()
        self.assertIsNone(st.verify_payload(s))

    def test_outage_longer_than_lookback_recovered_by_explicit_range(self):
        early = NOW - timedelta(days=5)
        epoch_window = slots.window(early, 3)
        old = {sl: fx.archive(sl, fx.default_rows(sl)) for sl in slots.expected(epoch_window[0], slots.fmt(slots.stamp(epoch_window[0]) + timedelta(hours=8)))}
        self.server.archives.update(old)
        self.server.listed |= set(old)
        collect(self.root, now=early, opener=self.server, policy=POL, workdir=self.work)  # first run 5 days ago
        self.run_once()  # outage: next run now
        inv = inventory(Store(self.root), NOW, POL)
        self.assertGreater(inv['never_attempted_outside_lookback'], 0)
        start = inv['never_attempted_ranges'][0][0]
        end = slots.fmt(slots.stamp(start) + timedelta(hours=2))
        st = Store(self.root)
        outstanding = [x for x in slots.expected(start, end) if (st.get(x) or {}).get('status') != 'verified']
        self.assertGreater(len(outstanding), 0)
        r = self.run_once(recover_range=(start, end))
        self.assertEqual(r['mode'], 'range')
        self.assertEqual(r['plan']['planned'], outstanding)  # exactly the gap, oldest-first
        self.assertEqual(r['status_counts']['verified'], len(outstanding))
        self.assertTrue(completeness(Store(self.root), start, end)['complete'])

    def test_real_two_process_lock_and_crash_recovery(self):
        self.root.mkdir(parents=True)
        ctx = mp.get_context('fork')
        ready, release = ctx.Event(), ctx.Event()
        p = ctx.Process(target=_hold_lock, args=(str(self.root), ready, release))
        p.start()
        self.assertTrue(ready.wait(10))
        with self.assertRaises(LockBusy):
            self.run_once()
        os.kill(p.pid, signal.SIGKILL)  # holder dies without cleanup
        p.join(10)
        r = self.run_once()  # OS released the lock with the dead process
        self.assertEqual(r['status_counts']['verified'], 8)
        self.assertTrue((self.root / '.collector.lock').exists())  # never unlinked (inode stays stable)

    def test_time_budget_stops_before_new_slots(self):
        r = self.run_once(time_budget_s=-1)
        self.assertTrue(r['stopped_for_time_budget'])
        self.assertEqual(r['outcomes'], [])
        self.assertEqual(Store(self.root).all_days(), [])

    def test_us_reference_only_in_stored_rows(self):
        self.run_once()
        st = Store(self.root)
        for s in self.window[-2:]:
            for row in st.read_derived(s):
                self.assertNotIn('country:US', row['locs'])

    def test_run_report_and_monitor(self):
        self.complete_all()
        st = Store(self.root)
        st.derived_path(self.window[-1]).unlink()
        m = status(self.root, NOW, POL)
        self.assertEqual(m['measured']['verified_slots'], 12)
        self.assertEqual(m['integrity_problems'], [{'slot': self.window[-1], 'problem': 'payload missing'}])
        self.assertEqual(m['restore_measurement']['unique_rows'], 11 * 3 + 1)  # URL-level dedup of shared URL
        self.assertEqual(m['runtime']['cost_public_repo_standard_runner_usd'], 0.0)
        self.assertIn('needs_repair', m['inventory_since_epoch'])
        b = m['projection_estimates']['collector_data_branch']
        self.assertGreater(b['history_bytes_per_day_est'], m['projection_estimates']['bytes_per_day_current_files'])


class Cli(unittest.TestCase):
    def test_status_inventory_completeness_commands(self):
        with tempfile.TemporaryDirectory() as d:
            st = Store(d)
            st.set_epoch('20261210120000')
            fx.make_verified(st, '20261210120000')
            self.assertEqual(cli(['completeness', '--data', d, '20261210120000', '20261210121500']), 0)
            self.assertEqual(cli(['completeness', '--data', d, '20261210120000', '20261210123000']), 2)
            self.assertEqual(cli(['status', '--data', d, '--now', '2026-12-10T13:00:00Z']), 0)
            self.assertEqual(cli(['inventory', '--data', d, '--now', '2026-12-10T13:00:00Z']), 2)  # 12:15 never attempted


if __name__ == '__main__':
    unittest.main()
