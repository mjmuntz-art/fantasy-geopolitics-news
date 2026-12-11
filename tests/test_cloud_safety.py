import gzip
import io
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
import fg_fixtures as fx
from fgnews.cloud_transport import GdeltTransport
from fgnews.cloud_smoke import run
from fgnews.derive import derive_rows, ArchiveContentError
from fgnews.store import Store
from fgnews.collector import _audit
from fgnews.recovery import classify,Policy

A='20261210120000'; B='20261210121500'
NOW=datetime(2026,12,10,13,tzinfo=timezone.utc)

class Response(io.BytesIO):
    status=200
    def getheader(self,key,default=None):return default

class Connection:
    def __init__(self,*args,**kw):self.response=Response(b'abc\n')
    def request(self,*args,**kw):pass
    def getresponse(self):return self.response
    def close(self):self.response.close()

class CloudSafetyTests(unittest.TestCase):
    def test_fixed_host_and_budgets(self):
        n=GdeltTransport(byte_limit=3,request_limit=1,connection_factory=Connection)
        with self.assertRaises(ValueError):n('https://example.com/a')
        with n(fx.BASE+'masterfilelist.txt') as f:
            with self.assertRaises(ValueError):list(f)
        self.assertEqual(n.requests,1)
        with self.assertRaises(ValueError):n(fx.BASE+'masterfilelist.txt')
    def test_redirect_refused(self):
        class Redirect(Connection):
            def getresponse(self):
                r=super().getresponse();r.status=302;return r
        with self.assertRaises(ValueError):GdeltTransport(connection_factory=Redirect)(fx.BASE+'masterfilelist.txt')
    def test_metadata_smoke(self):
        server=fx.FakeServer({A:fx.archive(A,fx.default_rows(A))})
        r=run(A,B,opener=server,now=NOW)
        self.assertTrue(r['complete']);self.assertEqual(r['network']['requests'],2);self.assertFalse(r['official'])
        self.assertNotIn('outcomes',r)
    def test_missing_smoke(self):
        self.assertFalse(run(A,B,opener=fx.FakeServer({}),now=NOW)['complete'])
        with self.assertRaises(ValueError):run(A,'20261210131500',opener=fx.FakeServer({}),now=NOW)
    def test_unknown_source(self):
        row=fx.default_rows(A)[0].split('\t');row[2]='999'
        with self.assertRaises(ArchiveContentError):derive_rows(fx.archive(A,['\t'.join(row)]))
    def test_zip_limit(self):
        with patch('fgnews.derive.MAX_ARCHIVE_EXPANDED',10):
            with self.assertRaises(ArchiveContentError):derive_rows(fx.archive(A,fx.default_rows(A)))
    def test_gzip_limit(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);fx.make_verified(s,A)
            with patch('fgnews.store.MAX_PAYLOAD_EXPANDED',10):
                self.assertIn('expanded size',s.verify_payload(A))
    def test_repair_cooldown(self):
        r={'status':'verified','attempts':[{'outcome':'verified','at':(NOW-timedelta(hours=1)).isoformat()},{'outcome':'provider_missing','at':NOW.isoformat()}]}
        self.assertEqual(classify(A,r,NOW,Policy(),'missing'),'repair_waiting_backoff')
        self.assertEqual(classify(A,r,NOW+timedelta(minutes=15),Policy(),'missing'),'needs_repair')
    def test_acknowledged_listing(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);fx.make_verified(s,A)
            changed={'bytes':123,'md5':'f'*32}
            self.assertEqual(_audit(s,{A:changed},[A],NOW.isoformat())['flagged_review'],[A])
            s.resolve_review(A,'keep_original','reviewed')
            self.assertEqual(_audit(s,{A:changed},[A],NOW.isoformat())['acknowledged'],[A])
            self.assertEqual(_audit(s,{A:{**changed,'bytes':124}},[A],NOW.isoformat())['flagged_review'],[A])
