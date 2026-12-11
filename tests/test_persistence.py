import io
import json
import unittest
import zipfile
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import fg_fixtures as fx
from fgnews.store import Store,IntegrityError
from fgnews.checkpoint import pack,restore,hash_file
from fgnews.listing_cache import ListingCache,parse_latest
from fgnews.geo_snapshot import load
from fgnews.geonames_audit import index_digest
from fgnews.gazetteer import Gazetteer
from fgnews.story_index import StoryIndex
from test_gazetteer import city

A='20261210120000';B='20261210121500';NOW=datetime(2026,12,10,13,tzinfo=timezone.utc)

class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def state(self):
        s=Store(self.root/'state');s.set_epoch(A);fx.make_verified(s,A);s.record_attempt(B,'failed',at=NOW.isoformat());return s
    def test_roundtrip_determinism_and_unresolved(self):
        s=self.state();a=pack(s.root,self.root/'a.zip');b=pack(s.root,self.root/'b.zip')
        self.assertEqual(a['sha256'],b['sha256']);d=self.root/'restored';v=restore(self.root/'a.zip',a['sha256'],d)
        self.assertEqual(v['statuses'],{'failed':1,'verified':1});self.assertEqual(Store(d).read_derived(A),s.read_derived(A))
        self.assertEqual(Store(d).get(B)['status'],'failed')
        with self.assertRaises(ValueError):restore(self.root/'a.zip',a['sha256'],d)
    def test_tamper_and_corrupt_source(self):
        s=self.state();p=self.root/'a.zip';pack(s.root,p);p.write_bytes(p.read_bytes()+b'changed')
        with self.assertRaises(IntegrityError):restore(p,'0'*64,self.root/'restored')
        self.assertFalse((self.root/'restored').exists())
        s.derived_path(A).write_bytes(b'bad')
        with self.assertRaises(IntegrityError):pack(s.root,self.root/'b.zip')
    def test_traversal(self):
        p=self.root/'bad.zip'
        with zipfile.ZipFile(p,'w') as z:z.writestr('../escape','bad');z.writestr('checkpoint.json','{}')
        with self.assertRaises(ValueError):restore(p,hash_file(p),self.root/'restored')
        self.assertFalse((self.root/'restored').exists())
    def test_latest_cache_gap_and_conflict(self):
        c=ListingCache(self.root/'latest.json');data=fx.FakeServer({A:b'one'}).masterlist()
        self.assertEqual(c.observe(data,NOW),A);self.assertEqual(c.range_provider(NOW)({A})[A],parse_latest(data))
        with self.assertRaises(ValueError):c.range_provider(NOW)({A,B})
        with self.assertRaises(ValueError):c.range_provider(NOW+timedelta(hours=25))({A})
        with self.assertRaises(ValueError):c.observe(fx.FakeServer({A:b'two'}).masterlist(),NOW)
        self.assertEqual(c.range_provider(NOW)({A})[A],parse_latest(data))
    def test_geo_pin_and_index_identity(self):
        d=self.root/'geo';d.mkdir();cities=city('Peoria','US','IL').encode();admin=b'US.IL\tIllinois\tIllinois\t123'
        with zipfile.ZipFile(d/'cities1000.zip','w') as z:z.writestr('cities1000.txt',cities)
        (d/'admin1CodesASCII.txt').write_bytes(admin);(d/'countryInfo.txt').write_bytes(b'fixture')
        g=Gazetteer()
        for name,data,kind in [('cities.txt',cities,'cities'),('admin.txt',admin,'admin1')]:
            p=self.root/name;p.write_bytes(data);g.import_geonames(p,kind,sha256(data).hexdigest())
        pin=dict(official=False,city_text_sha256=sha256(cities).hexdigest(),index_sha256=index_digest(g),datasets={p.name:dict(bytes=p.stat().st_size,sha256=sha256(p.read_bytes()).hexdigest()) for p in d.iterdir()})
        loaded=load(d,pin);self.assertEqual(index_digest(loaded),index_digest(g))
        path=self.root/'test.sqlite';i=StoryIndex(path,A,gazetteer=loaded);i.close()
        with self.assertRaises(ValueError):StoryIndex(path,A)
        (d/'countryInfo.txt').write_bytes(b'changed')
        with self.assertRaises(ValueError):load(d,pin)
