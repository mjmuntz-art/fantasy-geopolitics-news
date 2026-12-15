import io
import unittest
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import fg_fixtures as fx
from fgnews.catalog import Catalog
from fgnews.store import Store,IntegrityError
from fgnews.listing_probe import run

A='20261210120000';B='20261210121500';C='20261211000000'
class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.t=TemporaryDirectory();self.addCleanup(self.t.cleanup);self.root=Path(self.t.name)
        self.s=Store(self.root/'state');self.s.set_epoch(A);fx.make_verified(self.s,A);self.s.record_attempt(B,'failed')
        self.c=Catalog(self.root/'catalog')
    def test_incremental_and_previous_generation(self):
        a=self.c.publish_day(self.s.root,'2026-12-10',None)
        self.assertEqual(a,self.c.publish_day(self.s.root,'2026-12-10',a))
        fx.make_verified(self.s,C)
        b=self.c.publish_day(self.s.root,'2026-12-11',a)
        self.assertEqual(self.c.load(b)['previous'],a)
        self.assertEqual(self.c.load(a)['days']['2026-12-10'],self.c.load(b)['days']['2026-12-10'])
        old=self.root/'old';new=self.root/'new';self.c.restore(a,old);r=self.c.restore(b,new)
        self.assertEqual(r['statuses'],{'verified':2,'failed':1})
        self.assertIsNone(Store(old).get(C));self.assertEqual(Store(new).read_derived(C),self.s.read_derived(C))
    def test_stale_writer(self):
        a=self.c.publish_day(self.s.root,'2026-12-10',None)
        with self.assertRaises(IntegrityError):self.c.publish_day(self.s.root,'2026-12-10',None)
        self.assertEqual(self.c.head(),a)
    def test_corrupt_shard(self):
        a=self.c.publish_day(self.s.root,'2026-12-10',None)
        p=self.c.blob(self.c.load(a)['days']['2026-12-10']['sha256']);p.write_bytes(b'corrupt')
        with self.assertRaises(IntegrityError):self.c.restore(a,self.root/'bad')
        self.assertFalse((self.root/'bad').exists())
    def test_listing_probe(self):
        data=fx.FakeServer({A:b'abc'}).masterlist()
        def get(url):
            self.assertTrue(url.endswith('/lastupdate.txt'));return io.BytesIO(data)
        r=run(get,datetime(2026,12,10,12,16,tzinfo=timezone.utc))
        self.assertEqual(r['body_bytes'],len(data));self.assertEqual(r['archive_requests'],0)
        self.assertTrue(r['cache_roundtrip'])

    def test_reject_history_removal(self):
        a=self.c.publish_day(self.s.root,'2026-12-10',None)
        day=self.s.load_day('2026-12-10');day['slots'].pop(B);self.s.save_day(day)
        with self.assertRaises(IntegrityError):self.c.publish_day(self.s.root,'2026-12-10',a)
        self.assertEqual(self.c.head(),a)
    def test_stale_probe_diagnostics(self):
        data=fx.FakeServer({A:b'abc'}).masterlist()
        r=run(lambda _:io.BytesIO(data),datetime(2026,12,12,12,tzinfo=timezone.utc))
        self.assertEqual(r['status'],'rejected');self.assertFalse(r['cache_roundtrip'])
        self.assertEqual(r['slot'],A);self.assertEqual(r['body_bytes'],len(data))
