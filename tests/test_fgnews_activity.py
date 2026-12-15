"""Provisional daily news activity (offline, synthetic archives only)."""
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fg_fixtures as fx  # noqa: E402
from fgnews import activity  # noqa: E402
from fgnews.store import Store  # noqa: E402

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)
TITLE = 'Cyclone &#8232; update &#8233; Fiji'  # HTML entities that html.unescape turns into U+2028 / U+2029 line separators
DAY = '2026-12-09'  # Central Standard Time: 06:00Z to 06:00Z next day


def day_archives(day=DAY, extra=None):
    """Three Japan/Illinois articles per slot plus one Kenya-led article with a URL shared across slots."""
    out = {}
    for s in activity.day_slots(day):
        rows = fx.default_rows(s, 3, shared_url='https://wire.example.com/kenya-story')
        rows.append(fx.gkg_row(50, f'https://ke.example.com/{s}', [fx.loc(1, 'Kenya', 'KE', off=3), fx.loc(1, 'Kenya', 'KE', off=60),
                                                               fx.loc(1, 'Japan', 'JA', off=90)], seen=s))
        out[s] = fx.archive(s, rows)
    out.update(extra or {})
    return out


class DayBoundaryTests(unittest.TestCase):
    def test_standard_day_is_96_slots_in_utc_offset(self):
        slots = activity.day_slots(DAY)
        self.assertEqual(len(slots), 96)
        self.assertEqual(slots[0], '20261209060000')
        self.assertEqual(slots[-1], '20261210054500')

    def test_daylight_saving_days(self):
        self.assertEqual(len(activity.day_slots('2026-03-08')), 92)   # spring forward: 23 hours
        self.assertEqual(len(activity.day_slots('2026-11-01')), 100)  # fall back: 25 hours
        self.assertEqual(activity.day_slots('2026-07-04')[0], '20260704050000')  # CDT

    def test_rejects_malformed_day(self):
        for bad in ('2026-12-9', '20261209', '2026-02-30'):
            with self.assertRaises(ValueError):
                activity.day_slots(bad)

    def test_lead_entities_ties(self):
        self.assertEqual(activity.lead_entities({'country:KE': [2, 3], 'state:US-IL': [1, 9]}), ['country:KE'])
        self.assertEqual(activity.lead_entities({'country:JA': [1, 5], 'state:US-IL': [1, 9]}), ['country:JA', 'state:US-IL'])
        self.assertEqual(activity.lead_entities({}), [])


class CollectDayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'data'
        self.work = Path(self.tmp.name) / 'work'; self.work.mkdir()

    def run_day(self, server, passes=3):
        return activity.collect_day(self.root, DAY, now=NOW, opener=server, workdir=self.work, passes=passes)

    def test_full_day_counts(self):
        d, runs = self.run_day(fx.FakeServer(day_archives()))
        self.assertTrue(d['complete'])
        self.assertEqual((d['slots_expected'], d['slots_verified'], d['missing_slots']), (96, 96, []))
        # 3 Japan/Illinois + 1 Kenya-led per slot, plus the shared Kenya wire story counted once for the day
        self.assertEqual(d['articles_total'], 96 * 4 + 1)
        self.assertEqual(d['entities']['country:JA'], [96 * 4, 96 * 3])      # leads only its own 3 (ties with Illinois)
        self.assertEqual(d['entities']['state:US-IL'], [96 * 3, 96 * 3])
        self.assertEqual(d['entities']['country:KE'], [96 + 1, 96 + 1])
        self.assertNotIn('country:US', d['entities'])
        self.assertFalse(d['official'])
        activity.validate_day(d)

    def test_titles_with_unicode_line_separators_are_counted(self):
        # GDELT titles can hold U+2028 / U+0085; rows are newline-terminated JSON, so these must not split a row.
        s = activity.day_slots(DAY)[5]
        odd = fx.gkg_row(77, f'https://fj.example.com/{s}', [fx.loc(1, 'Fiji', 'FJ', off=5)], seen=s,
                         title=TITLE)
        d, _ = self.run_day(fx.FakeServer(day_archives(extra={s: fx.archive(s, fx.default_rows(s, 3, shared_url='https://wire.example.com/kenya-story') + [odd])})))
        self.assertEqual(d['entities']['country:FJ'], [1, 1])
        self.assertTrue(d['complete'])

    def test_out_of_day_archives_are_ignored(self):
        before = '20261209054500'  # 23:45 CST on Dec 8
        d, _ = self.run_day(fx.FakeServer(day_archives(extra={before: fx.archive(before, fx.default_rows(before, 5))})))
        self.assertEqual(d['articles_total'], 96 * 4 + 1)

    def test_missing_slots_are_reported_not_invented(self):
        server = fx.FakeServer(day_archives())
        gone = activity.day_slots(DAY)[10:12]
        server.listed -= set(gone)
        d, runs = self.run_day(server, passes=2)
        self.assertFalse(d['complete'])
        self.assertEqual(d['missing_slots'], gone)
        self.assertEqual(d['slots_verified'], 94)
        self.assertEqual(len(runs), 2)
        self.assertEqual(d['entities']['state:US-IL'][0], 94 * 3)

    def test_write_and_rollup(self):
        d, _ = self.run_day(fx.FakeServer(day_archives()))
        out = Path(self.tmp.name) / 'days'
        p = activity.write_day(out, d)
        self.assertEqual(p, out / '2026' / '2026-12-09.json')
        self.assertEqual(json.loads(p.read_text()), d)
        partial = dict(d, day='2026-12-10', complete=False, slots_verified=95, missing_slots=['20261211054500'])
        activity.write_day(out, partial)
        h = activity.rollup(out)
        self.assertEqual(h['days'], ['2026-12-09', '2026-12-10'])
        self.assertEqual(h['coverage'][1][:2], [95, 96])
        self.assertEqual(h['entities']['country:KE'], [[97, 97], [97, 97]])
        activity.write_day(out, dict(base_day := ValidationTests().base(), day='2026-12-11'))
        h = activity.rollup(out)
        self.assertEqual(h['entities']['state:US-IL'][2], [0, 0])   # absent that day, aligned by position
        self.assertEqual(h['entities']['country:KE'][2], base_day['entities']['country:KE'])
        self.assertFalse(h['official'])
        text = json.dumps(activity.rollup(out))
        self.assertNotIn('example.com', text)       # no URLs or titles leave the runner
        self.assertNotIn('Synthetic headline', text)

    def test_cli_activity_day_and_rollup(self):
        # CLI path with a saved provider listing; archives fetched through the fake opener is not available to a
        # subprocess, so this checks argument handling and the rollup command on an existing day file.
        d, _ = self.run_day(fx.FakeServer(day_archives()))
        days = Path(self.tmp.name) / 'days'; activity.write_day(days, d)
        out = Path(self.tmp.name) / 'site' / 'history.json'
        r = subprocess.run([sys.executable, '-m', 'fgnews.activity_cli', 'activity-rollup', '--days', str(days), '--out', str(out)],
                           capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual((res['days'], res['entities'], res['incomplete_days']), (1, 3, []))
        self.assertEqual(json.loads(out.read_text())['entities']['state:US-IL'], [[288, 288]])

    def test_season_history_stays_under_policy_size(self):
        # every draftable entity x 300 days with large counts stays below the 1 MB policy limit
        from fgnews.schema import ELIGIBLE
        with tempfile.TemporaryDirectory() as t:
            for d in activity.days_between('2026-09-01', '2027-06-27'):
                ents = {e: [4321, 987] for e in sorted(ELIGIBLE)}
                n = len(activity.day_slots(d))
                activity.write_day(t, dict(ValidationTests().base(), day=d, slots_expected=n, slots_verified=n, articles_total=99999, entities=ents))
            out = Path(t) / 'h.json'
            out.write_text(json.dumps(activity.rollup(t), sort_keys=True, separators=(',', ':')))
            self.assertLess(out.stat().st_size, 1_000_000)


class ValidationTests(unittest.TestCase):
    def base(self):
        return {'schema': 1, 'kind': activity.KIND, 'official': False, 'tz': 'America/Chicago', 'day': DAY,
                'slots_expected': 96, 'slots_verified': 96, 'complete': True, 'missing_slots': [],
                'articles_total': 10, 'entities': {'country:KE': [3, 1]}}

    def test_valid(self):
        activity.validate_day(self.base())
        activity.validate_day(dict(self.base(), complete=False, slots_verified=94,
                                   missing_slots=['20261209060000', '20261210054500']))

    def test_rejects(self):
        cases = [dict(self.base(), official=True), dict(self.base(), entities={'country:US': [1, 1]}),
                 dict(self.base(), entities={'country:KE': [1, 2]}), dict(self.base(), entities={'country:KE': [11, 0]}),
                 dict(self.base(), complete=False), dict(self.base(), extra=1), dict(self.base(), day='2026-13-01'),
                 dict(self.base(), entities={'country:KE': [True, 0]}),
                 # exact slot IDs for this day only
                 dict(self.base(), complete=False, slots_verified=95, missing_slots=['20261208120000']),
                 dict(self.base(), complete=False, slots_verified=94, missing_slots=['20261209070000', '20261209060000']),
                 dict(self.base(), complete=False, slots_verified=94, missing_slots=['20261209060000', '20261209060000']),
                 dict(self.base(), complete=False, slots_verified=95, missing_slots=['20261209060500']),
                 dict(self.base(), slots_expected=95, slots_verified=95),
                 dict(self.base(), slots_verified=97),
                 # draftable entity IDs only
                 dict(self.base(), entities={'country:ZZ': [1, 0]}),
                 dict(self.base(), entities={'Kenya': [1, 0]}),
                 dict(self.base(), entities={'country:KE': [0, 0]}),
                 dict(self.base(), tz='Mars/Olympus'),
                 dict(self.base(), articles_total=-1)]
        for c in cases:
            with self.assertRaises(ValueError, msg=str(c)[:80]):
                activity.validate_day(c)

    def test_rollup_rejects_mixed_timezones(self):
        with tempfile.TemporaryDirectory() as t:
            activity.write_day(t, self.base())
            activity.write_day(t, dict(self.base(), day='2026-12-10', tz='America/New_York'))
            with self.assertRaises(ValueError):
                activity.rollup(t)


class PlanningTests(unittest.TestCase):
    def test_days_between_and_yesterday(self):
        self.assertEqual(activity.days_between('2026-08-31', '2026-09-02'), ['2026-08-31', '2026-09-01', '2026-09-02'])
        with self.assertRaises(ValueError):
            activity.days_between('2026-09-02', '2026-09-01')
        # 07:30 UTC on Dec 15 is 01:30 CST: the finished day is Dec 14
        self.assertEqual(activity.chicago_yesterday(datetime(2026, 12, 15, 7, 30, tzinfo=timezone.utc)), '2026-12-14')
        # 03:00 UTC on Dec 15 is still Dec 14 in Chicago: yesterday is Dec 13
        self.assertEqual(activity.chicago_yesterday(datetime(2026, 12, 15, 3, 0, tzinfo=timezone.utc)), '2026-12-13')

    def test_listing_extract_keeps_only_requested_days(self):
        server = fx.FakeServer(day_archives())
        other = '20261208120000'
        server.archives[other] = fx.archive(other, fx.default_rows(other, 1)); server.listed.add(other)
        lines = server.masterlist().splitlines() + [b'12 ' + b'0' * 32 + b' ' + fx.BASE.encode() + b'20261209120000.export.CSV.zip']
        keep = activity.listing_extract(lines, [DAY])
        self.assertEqual(len(keep), 96)
        self.assertFalse(any(other in k for k in keep))
        self.assertTrue(all(k.endswith('.gkg.csv.zip') for k in keep))

    def test_plan_days(self):
        with tempfile.TemporaryDirectory() as t:
            base = ValidationTests().base()
            activity.write_day(t, base)
            activity.write_day(t, dict(base, day='2026-12-10', complete=False, slots_verified=95, missing_slots=['20261210060000']))
            self.assertEqual(activity.plan_days(t, '2026-12-08', '2026-12-11'), ['2026-12-08', '2026-12-10', '2026-12-11'])
            self.assertEqual(activity.plan_days(t, '2026-12-08', '2026-12-11', retry_incomplete=False), ['2026-12-08', '2026-12-11'])
            self.assertEqual(activity.plan_days(t, '2026-12-08', '2026-12-11', retry_since='2026-12-11'), ['2026-12-08', '2026-12-11'])
            r = subprocess.run([sys.executable, '-m', 'fgnews.activity_cli', 'activity-plan', '--days', t, '--now', '2026-12-12T08:00:00Z',
                                '--catch-up', '3'], capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout), ['2026-12-08', '2026-12-10', '2026-12-11'])

    def test_listing_cli_with_saved_source(self):
        with tempfile.TemporaryDirectory() as t:
            src = Path(t) / 'master.txt'; src.write_bytes(fx.FakeServer(day_archives()).masterlist())
            out = Path(t) / 'listing.txt'
            r = subprocess.run([sys.executable, '-m', 'fgnews.activity_cli', 'activity-listing', '--first', DAY, '--last', DAY,
                                '--source', str(src), '--out', str(out)], capture_output=True, text=True,
                               cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout), {'days': 1, 'archives_listed': 96})
            self.assertEqual(len(out.read_text().split()), 96 * 3)


if __name__ == '__main__':
    unittest.main()
