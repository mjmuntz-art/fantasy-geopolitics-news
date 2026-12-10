"""Full checkout integration checks; require real Stage 2 store and fixture modules."""
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
import fg_fixtures as fx
from fgnews.pipeline import execute
from fgnews.store import Store
from fgnews.collector import Lock, LockBusy
from fgnews.recovery import completeness
from fgnews.__main__ import main
A='20261210120000'; B='20261210121500'

class RealPipelineTests(unittest.TestCase):
    def test_store_to_index(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.set_epoch(A)
            self.assertEqual(execute(s,A,B,lambda _: {'status':'offline'})['status'],'incomplete')
            fx.make_verified(s,A,[fx.gkg_row(1,'https://example.com/news',[fx.loc(1,'Japan','JA')],title='Japan government approves new national election rules today',seen=A)])
            r=execute(s,A,B,lambda _: {'status':'offline'},budget=1)
            self.assertEqual(r['status'],'research_only');self.assertEqual(r['queue_pairs'],1)
            self.assertFalse(r['official'])
            s.derived_path(A).write_bytes(b'corrupt')
            self.assertEqual(execute(s,A,B,lambda _: {'status':'offline'})['status'],'incomplete')
    def test_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.set_epoch(A);p=s.manifest_path('2026-12-10')
            p.parent.mkdir(parents=True);p.write_text('[]')
            self.assertFalse(completeness(s,A,B)['complete'])
    def test_cli_uses_lock(self):
        with tempfile.TemporaryDirectory() as d:
            with Lock(Path(d),'test'):
                with self.assertRaises(LockBusy):main(['resolve-review','--data',d,A,'keep_original','--note','test'])
    def test_inventory_unresolved_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);s.set_epoch(A)
            s.record_attempt(A,'failed',at='2026-12-10T12:40:00+00:00')
            self.assertEqual(main(['inventory','--data',d,'--now','2026-12-10T12:45:00Z']),2)
