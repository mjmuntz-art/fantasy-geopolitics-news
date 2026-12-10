import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fgnews import derive, recovery, slots  # noqa: E402
from fgnews.store import Store  # noqa: E402
import fg_fixtures as fx  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 13, 7, tzinfo=UTC)


class Slots(unittest.TestCase):
    def test_floor_and_settled(self):
        self.assertEqual(slots.floor_slot(NOW), '20261210130000')
        self.assertEqual(slots.latest_settled_slot(NOW, 30), '20261210121500')

    def test_window_size_and_order(self):
        w = slots.window(NOW, 72, 30)
        self.assertEqual(len(w), 288)
        self.assertEqual(w, sorted(w))
        self.assertEqual(w[-1], '20261210121500')

    def test_rejects_naive_and_misaligned(self):
        with self.assertRaises(ValueError):
            slots.floor_slot(datetime(2026, 12, 10))
        with self.assertRaises(ValueError):
            slots.day_of('20261210121000')


class StoreRules(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.s = Store(self.d.name)

    def tearDown(self):
        self.d.cleanup()

    def test_verified_never_downgraded(self):
        self.s.record_attempt('20261210120000', 'verified', archive_sha256='a')
        r = self.s.record_attempt('20261210120000', 'failed', detail='later glitch')
        self.assertEqual(r['status'], 'verified')
        self.assertEqual(r['attempts'][-1]['outcome'], 'failed')

    def test_changed_archive_requires_review(self):
        self.s.record_attempt('20261210120000', 'verified', archive_sha256='a')
        r = self.s.record_attempt('20261210120000', 'verified', archive_sha256='b')
        self.assertEqual(r['status'], 'review_required')
        self.assertEqual(r['archive_sha256'], 'a')
        self.assertEqual(r['conflicting_observation']['archive_sha256'], 'b')

    def test_attempt_history_capped(self):
        for _ in range(15):
            r = self.s.record_attempt('20261210120000', 'failed', detail='x')
        self.assertEqual(r['attempt_count'], 15)
        self.assertEqual(len(r['attempts']), 10)

    def test_corrupt_manifest_is_not_reset(self):
        p = self.s.manifest_path('2026-12-10')
        p.parent.mkdir(parents=True)
        p.write_text('{not json')
        with self.assertRaises(ValueError):
            self.s.record_attempt('20261210120000', 'failed')

    def test_deterministic_manifest_and_derived(self):
        a = self.s.write_derived('20261210120000', [{'b': 1, 'a': 2}])
        b = self.s.write_derived('20261210120000', [{'a': 2, 'b': 1}])
        self.assertEqual(a, b)

    def test_unknown_status_rejected(self):
        with self.assertRaises(ValueError):
            self.s.record_attempt('20261210120000', 'zero')


class Recovery(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.s = Store(self.d.name)
        self.p = recovery.Policy(lookback_hours=6, max_slots=6, reserve_recent=2)

    def tearDown(self):
        self.d.cleanup()

    def test_reserve_recent_then_oldest(self):
        pl = recovery.plan(self.s, NOW, self.p)
        w = slots.window(NOW, 6)
        self.assertEqual(pl['expected'], 24)
        self.assertEqual(pl['planned'], sorted(w[:4] + w[-2:]))
        self.assertEqual(pl['backlog_after_run'], 18)

    def test_failed_backoff_and_exhaustion(self):
        s = slots.window(NOW, 6)[0]
        at = (NOW - timedelta(minutes=5)).isoformat()
        self.s.record_attempt(s, 'failed', at=at)
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW, self.p), 'waiting_backoff')
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(minutes=15), self.p), 'due')
        for _ in range(6):
            self.s.record_attempt(s, 'failed', at=at)
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(days=1), self.p), 'exhausted')

    def test_provider_missing_becomes_gap(self):
        s = slots.window(NOW, 6)[0]
        self.s.record_attempt(s, 'provider_missing', at=NOW.isoformat())
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(minutes=10), self.p), 'waiting_backoff')
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(hours=73), self.p), 'provider_gap')

    def test_review_required_never_auto_retried(self):
        s = slots.window(NOW, 6)[0]
        self.s.record_attempt(s, 'verified', archive_sha256='a')
        self.s.record_attempt(s, 'verified', archive_sha256='b')
        pl = recovery.plan(self.s, NOW, self.p)
        self.assertNotIn(s, pl['planned'])
        self.assertIn(s, pl['unresolved'])

    def test_completeness(self):
        self.s.record_attempt('20261210120000', 'verified', archive_sha256='a')
        self.s.record_attempt('20261210121500', 'failed')
        r = recovery.completeness(self.s, '20261210120000', '20261210123000')
        self.assertFalse(r['complete'])
        self.assertEqual(r['missing'], {'failed': ['20261210121500']})
        self.assertTrue(recovery.completeness(self.s, '20261210120000', '20261210121500')['complete'])


class Derive(unittest.TestCase):
    def test_rows_dedup_us_reference_and_rejects(self):
        slot = '20261210120000'
        rows = fx.default_rows(slot, 2) + [fx.gkg_row(7, 'https://news0.example.com/20261210120000/story-0?utm_source=x', [fx.loc(1, 'Japan', 'JA')], seen=slot),
                                          fx.gkg_row(8, 'https://tv.example.com/x', [], web=False),
                                          fx.gkg_row(9, 'https://x.example.com/wb', [], themes='WB_1234_TRADE_POLICY;TAX_FNCACT', seen=slot)]
        out, st = derive.derive_rows(fx.archive(slot, rows))
        self.assertEqual(st['rows_total'], 5)
        self.assertEqual(st['rows_rejected'], 1)
        self.assertEqual(st['rows_duplicate_url_in_slot'], 1)
        self.assertEqual(st['rows_written'], 3)
        first = out[0]
        self.assertEqual(set(first['locs']), {'country:JA', 'state:US-IL'})
        self.assertTrue(first['us_ref'])
        self.assertNotIn('country:US', first['locs'])
        self.assertEqual(first['locs']['country:JA'], [1, 5])
        self.assertIn('WB_1234', next(r for r in out if r['url'].endswith('/wb'))['themes'])
        self.assertEqual(first['title'], 'Synthetic headline')

    def test_derived_is_pure_function_of_archive(self):
        a = fx.archive('20261210120000', fx.default_rows('20261210120000'))
        self.assertEqual(derive.derive_rows(a), derive.derive_rows(a))

    def test_iter_unique_earliest_wins_independent_of_order(self):
        shared = 'https://wire.example.com/same-story'
        res = []
        for order in (['20261210120000', '20261210121500'], ['20261210121500', '20261210120000']):
            with tempfile.TemporaryDirectory() as d:
                s = Store(d)
                for slot in order:
                    rows, stats = derive.derive_rows(fx.archive(slot, fx.default_rows(slot, 1, shared_url=shared)))
                    rel, sha, n = s.write_derived(slot, rows)
                    s.record_attempt(slot, 'verified', archive_sha256=slot, derived_sha256=sha)
                got = [(sl, r['url']) for sl, r in derive.iter_unique(s, order)]
                res.append(got)
        self.assertEqual(res[0], res[1])
        self.assertIn(('20261210120000', shared), res[0])
        self.assertNotIn(('20261210121500', shared), res[0])

    def test_iter_unique_skips_unverified(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(d)
            s.write_derived('20261210120000', [{'url_sha1': 'x'}])
            s.record_attempt('20261210120000', 'failed')
            self.assertEqual(list(derive.iter_unique(s, ['20261210120000'])), [])


if __name__ == '__main__':
    unittest.main()
