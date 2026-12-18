from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_fgnews_activity import day_archives, fx
from fgnews.intraday import snapshot, publish


class Intraday(TestCase):
    def run_at(self, hour, missing=False):
        archives = day_archives()
        if missing:
            del archives[sorted(archives)[1]]
        with TemporaryDirectory() as tmp:
            return snapshot(Path(tmp), datetime(2026,12,9,hour,30,tzinfo=timezone.utc),
                            opener=fx.FakeServer(archives))

    def test_cumulative(self):
        self.assertIsNone(self.run_at(6))
        a, b = self.run_at(7), self.run_at(8)
        self.assertEqual((b['slots_verified'], b['articles_total']), (8,33))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'current.json'
            publish(path, a)
            publish(path, b)
            before = path.read_bytes()
            publish(path, a)
            self.assertEqual(before, path.read_bytes())

    def test_gap(self):
        with self.assertRaisesRegex(ValueError, 'Incomplete feed'):
            self.run_at(8, True)
