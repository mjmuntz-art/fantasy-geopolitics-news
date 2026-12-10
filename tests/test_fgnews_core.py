import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fgnews import derive, recovery, slots  # noqa: E402
from fgnews.store import IntegrityError, Store  # noqa: E402
import fg_fixtures as fx  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 13, 7, tzinfo=UTC)
S0 = '20261210120000'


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


class PolicyValidation(unittest.TestCase):
    def test_invalid_policies_rejected(self):
        for kw in ({'reserve_recent': 9, 'max_slots': 8}, {'max_slots': -1}, {'lookback_hours': 0},
                   {'max_attempts': 0}, {'max_slots': True}, {'backoff_cap_minutes': 5}):
            with self.assertRaises(ValueError, msg=kw):
                recovery.Policy(**kw)


class StoreRules(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.s = Store(self.d.name)

    def tearDown(self):
        self.d.cleanup()

    def test_verified_never_downgraded(self):
        fx.make_verified(self.s, S0)
        r = self.s.record_attempt(S0, 'failed', detail='later glitch')
        self.assertEqual(r['status'], 'verified')
        self.assertIsNone(self.s.verify_payload(S0))

    def test_changed_archive_review_is_sticky_and_preserves_original(self):
        orig = fx.make_verified(self.s, S0)
        r = self.s.record_attempt(S0, 'verified', archive_sha256='different')
        self.assertEqual(r['status'], 'review_required')
        self.assertEqual(r['archive_sha256'], orig['archive_sha256'])
        for outcome in ('failed', 'verified', 'provider_missing'):
            self.assertEqual(self.s.record_attempt(S0, outcome, archive_sha256='x').get('status'), 'review_required')
        self.assertEqual(self.s.get(S0)['derived_sha256'], orig['derived_sha256'])

    def test_resolve_review(self):
        fx.make_verified(self.s, S0)
        self.s.record_attempt(S0, 'verified', archive_sha256='different')
        with self.assertRaises(ValueError):
            self.s.resolve_review(S0, 'keep_original', '   ')
        self.assertEqual(self.s.resolve_review(S0, 'keep_original', 'provider re-listed identical content')['status'], 'verified')
        self.s.record_attempt(S0, 'verified', archive_sha256='different')
        r = self.s.resolve_review(S0, 'reset_for_recollection', 'provider replaced archive')
        self.assertEqual(r['status'], 'failed')
        self.assertFalse(self.s.derived_path(S0).exists())
        self.assertEqual(len(list((self.s.root / 'quarantine').iterdir())), 1)  # preserved, not deleted

    def test_attempt_history_capped(self):
        for _ in range(15):
            r = self.s.record_attempt(S0, 'failed', detail='x')
        self.assertEqual(r['attempt_count'], 15)
        self.assertEqual(len(r['attempts']), 10)

    def test_corrupt_or_malformed_manifest_is_not_reset(self):
        p = self.s.manifest_path('2026-12-10')
        p.parent.mkdir(parents=True)
        p.write_text('{not json')
        with self.assertRaises(ValueError):
            self.s.record_attempt(S0, 'failed')
        p.write_text(json.dumps({'schema_version': 1, 'day': '2026-12-10', 'slots': {S0: {'slot': S0, 'status': 'zero'}}}))
        with self.assertRaises(ValueError):
            self.s.get(S0)

    def test_epoch_is_set_once(self):
        self.s.set_epoch(S0)
        self.s.set_epoch(S0)
        with self.assertRaises(ValueError):
            self.s.set_epoch('20261210121500')

    def test_unknown_status_rejected(self):
        with self.assertRaises(ValueError):
            self.s.record_attempt(S0, 'zero')


class PayloadIntegrity(unittest.TestCase):
    """Fail-closed verification: delete, tamper, missing hash, invalid gzip, schema, row count."""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.s = Store(self.d.name)
        fx.make_verified(self.s, S0)
        self.p = self.s.derived_path(S0)

    def tearDown(self):
        self.d.cleanup()

    def _rewrite(self, data):
        self.p.write_bytes(data)
        day = self.s.load_day('2026-12-10')
        day['slots'][S0]['derived_sha256'] = hashlib.sha256(data).hexdigest()
        day['slots'][S0]['derived_bytes'] = len(data)
        self.s.save_day(day)

    def test_intact(self):
        self.assertIsNone(self.s.verify_payload(S0))

    def test_deleted(self):
        self.p.unlink()
        self.assertEqual(self.s.verify_payload(S0), 'payload missing')
        with self.assertRaises(IntegrityError):
            self.s.read_derived(S0)

    def test_tampered(self):
        self.p.write_bytes(self.p.read_bytes()[:-3] + b'abc')
        self.assertIn('checksum', self.s.verify_payload(S0))

    def test_missing_recorded_hash(self):
        day = self.s.load_day('2026-12-10')
        del day['slots'][S0]['derived_sha256']
        self.s.save_day(day)
        self.assertIn('missing fields', self.s.verify_payload(S0))

    def test_invalid_gzip_even_with_matching_hash(self):
        self._rewrite(b'not gzip at all')
        self.assertEqual(self.s.verify_payload(S0), 'payload not decodable')

    def test_schema_invalid_row_with_matching_hash(self):
        rows = self.s.read_derived(S0)
        rows[0]['locs']['country:US'] = [1, 0]
        data = gzip.compress(''.join(json.dumps(r) + '\n' for r in rows).encode(), mtime=0)
        self._rewrite(data)
        self.assertIn('schema invalid', self.s.verify_payload(S0))

    def test_row_count_mismatch(self):
        rows = self.s.read_derived(S0)[:-1]
        self._rewrite(gzip.compress(''.join(json.dumps(r) + '\n' for r in rows).encode(), mtime=0))
        self.assertEqual(self.s.verify_payload(S0), 'payload row count mismatch')


class Recovery(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.s = Store(self.d.name)
        self.p = recovery.Policy(lookback_hours=6, max_slots=6, reserve_recent=2)
        self.w = slots.window(NOW, 6)

    def tearDown(self):
        self.d.cleanup()

    def test_newest_executed_first_then_oldest(self):
        pl = recovery.plan(self.s, NOW, self.p)
        self.assertEqual(pl['expected'], 24)
        self.assertEqual(pl['planned'], [self.w[-1], self.w[-2]] + self.w[:4])
        self.assertEqual(pl['backlog_after_run'], 18)

    def test_epoch_limits_expectations(self):
        self.s.set_epoch(self.w[20])
        pl = recovery.plan(self.s, NOW, self.p)
        self.assertEqual(pl['expected'], 4)

    def test_failed_backoff_and_exhaustion(self):
        s = self.w[0]
        at = (NOW - timedelta(minutes=5)).isoformat()
        self.s.record_attempt(s, 'failed', at=at)
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW, self.p), 'waiting_backoff')
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(minutes=15), self.p), 'due')
        for _ in range(6):
            self.s.record_attempt(s, 'failed', at=at)
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(days=1), self.p), 'exhausted')

    def test_provider_missing_becomes_gap(self):
        s = self.w[0]
        self.s.record_attempt(s, 'provider_missing', at=NOW.isoformat())
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(minutes=10), self.p), 'waiting_backoff')
        self.assertEqual(recovery.classify(s, self.s.get(s), NOW + timedelta(hours=73), self.p), 'provider_gap')

    def test_review_required_never_auto_retried(self):
        s = self.w[0]
        fx.make_verified(self.s, s)
        self.s.record_attempt(s, 'verified', archive_sha256='b')
        pl = recovery.plan(self.s, NOW, self.p)
        self.assertNotIn(s, pl['planned'])
        self.assertIn(s, pl['unresolved'])

    def test_damaged_payload_planned_for_repair_then_exhausts(self):
        s = self.w[-1]
        fx.make_verified(self.s, s)
        self.s.derived_path(s).unlink()
        pl = recovery.plan(self.s, NOW, self.p)
        self.assertIn(s, pl['repairs_planned'])
        for _ in range(6):
            self.s.record_attempt(s, 'failed', detail='repair fetch failed')
        self.assertIn(s, recovery.plan(self.s, NOW, self.p)['unresolved'])

    def test_audit_lists_recent_verified(self):
        fx.make_verified(self.s, self.w[-1])
        self.assertEqual(recovery.plan(self.s, NOW, self.p)['audit'], [self.w[-1]])

    def test_completeness_fails_closed(self):
        self.s.record_attempt(S0, 'verified', archive_sha256='a')  # manifest-only "verified": must NOT count
        r = recovery.completeness(self.s, S0, '20261210121500')
        self.assertFalse(r['complete'])
        self.assertIn(S0, r['missing']['payload_invalid'])
        with tempfile.TemporaryDirectory() as d:
            s2 = Store(d)
            fx.make_verified(s2, S0)
            s2.record_attempt('20261210121500', 'failed')
            self.assertTrue(recovery.completeness(s2, S0, '20261210121500')['complete'])
            r = recovery.completeness(s2, S0, '20261210123000')
            self.assertFalse(r['complete'])
            self.assertEqual(r['missing'], {'failed': ['20261210121500']})
            s2.manifest_path('2026-12-10').write_text('{broken')
            r = recovery.completeness(s2, S0, '20261210121500')
            self.assertFalse(r['complete'])
            self.assertIn('manifest_invalid', r['missing'])

    def test_inventory_retains_gaps_beyond_lookback(self):
        epoch = slots.fmt(slots.stamp(self.w[-1]) - timedelta(days=5))
        self.s.set_epoch(epoch)
        old_fail = slots.fmt(slots.stamp(epoch) + timedelta(hours=1))
        for _ in range(6):
            self.s.record_attempt(old_fail, 'failed', at=(NOW - timedelta(days=4)).isoformat())
        for s in self.w:
            fx.make_verified(self.s, s)
        inv = recovery.inventory(self.s, NOW, self.p)
        self.assertEqual(inv['epoch'], epoch)
        self.assertGreater(inv['never_attempted_outside_lookback'], 400)
        self.assertEqual(inv['never_attempted_ranges'][0][0], epoch)
        self.assertEqual(inv['terminal_unresolved']['exhausted'], [old_fail])
        self.assertNotIn(old_fail, recovery.plan(self.s, NOW, self.p)['planned'])  # routine plan does not reach it

    def test_plan_range_bounded_and_settled(self):
        epoch = slots.fmt(slots.stamp(self.w[0]) - timedelta(days=2))
        self.s.set_epoch(epoch)
        end = slots.fmt(slots.stamp(epoch) + timedelta(hours=3))
        pr = recovery.plan_range(self.s, NOW, epoch, end, self.p)
        self.assertEqual(pr['planned'], list(slots.expected(epoch, end))[:6])
        self.assertEqual(pr['backlog_after_run'], 6)
        with self.assertRaises(ValueError):
            recovery.plan_range(self.s, NOW, epoch, slots.fmt(slots.stamp(slots.floor_slot(NOW)) + timedelta(hours=1)), self.p)
        s = list(slots.expected(epoch, end))[0]
        for _ in range(6):
            self.s.record_attempt(s, 'failed', at=(NOW - timedelta(days=1)).isoformat())
        self.assertNotIn(s, recovery.plan_range(self.s, NOW, epoch, end, self.p)['planned'])
        self.assertIn(s, recovery.plan_range(self.s, NOW, epoch, end, self.p, retry_exhausted=True)['planned'])


class Derive(unittest.TestCase):
    def test_rows_nonweb_vs_malformed_dedup_us_reference(self):
        rows = fx.default_rows(S0, 2) + [fx.gkg_row(7, 'https://news0.example.com/20261210120000/story-0?utm_source=x', [fx.loc(1, 'Japan', 'JA')], seen=S0),
                                        fx.gkg_row(8, 'https://tv.example.com/x', [], web=False),
                                        fx.gkg_row(9, 'https://x.example.com/wb', [], themes='WB_1234_TRADE_POLICY;TAX_FNCACT', seen=S0)]
        out, st = derive.derive_rows(fx.archive(S0, rows))
        self.assertEqual((st['rows_total'], st['rows_nonweb'], st['rows_malformed'], st['rows_duplicate_url_in_slot'], st['rows_written']), (5, 1, 0, 1, 3))
        first = out[0]
        self.assertEqual(set(first['locs']), {'country:JA', 'state:US-IL'})
        self.assertTrue(first['us_ref'])
        self.assertNotIn('country:US', first['locs'])
        self.assertEqual(first['locs']['country:JA'], [1, 5])
        self.assertIn('WB_1234', next(r for r in out if r['url'].endswith('/wb'))['themes'])

    def test_checksum_valid_but_malformed_or_empty_archive_rejected(self):
        with self.assertRaises(derive.ArchiveContentError):
            derive.derive_rows(fx.archive(S0, ['garbage line'] * 10 + fx.default_rows(S0, 1)))
        with self.assertRaises(derive.ArchiveContentError):
            derive.derive_rows(fx.archive(S0, ['']))
        out, st = derive.derive_rows(fx.archive(S0, ['garbage'] + fx.default_rows(S0, 5)))  # under threshold: counted
        self.assertEqual(st['rows_malformed'], 1)

    def test_derived_is_pure_function_of_archive(self):
        a = fx.archive(S0, fx.default_rows(S0))
        self.assertEqual(derive.derive_rows(a), derive.derive_rows(a))

    def test_iter_unique_url_level_earliest_wins_independent_of_order(self):
        shared = 'https://wire.example.com/same-story'
        res = []
        for order in ([S0, '20261210121500'], ['20261210121500', S0]):
            with tempfile.TemporaryDirectory() as d:
                s = Store(d)
                for slot in order:
                    fx.make_verified(s, slot, fx.default_rows(slot, 1, shared_url=shared))
                res.append([(sl, r['url']) for sl, r in derive.iter_unique(s, order)])
        self.assertEqual(res[0], res[1])
        self.assertIn((S0, shared), res[0])
        self.assertNotIn(('20261210121500', shared), res[0])

    def test_iter_unique_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(d)
            fx.make_verified(s, S0)
            s.record_attempt('20261210121500', 'failed')
            with self.assertRaises(IntegrityError):
                list(derive.iter_unique(s, [S0, '20261210121500']))
            self.assertEqual(len(list(derive.iter_unique(s, [S0, '20261210121500'], require_complete=False))), 3)
            s.derived_path(S0).write_bytes(b'tampered')
            with self.assertRaises(IntegrityError):
                list(derive.iter_unique(s, [S0], require_complete=False))


if __name__ == '__main__':
    unittest.main()
