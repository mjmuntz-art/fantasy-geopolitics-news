import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from fgnews.pipeline import execute,git_blob,verify_freeze
from fgnews.story_index import digest

A='20261210120000'; B='20261210121500'; C='20261210123000'

class StoreFixture:
    def __init__(self,root):self.root=root;self.rows={};self.bad=set()
    def config(self):return {'epoch':A}
    def records(self,slots):return {s:dict(status='verified',derived_sha256=digest(self.rows[s])) if s in self.rows else None for s in slots}
    def verify_payload(self,s,r):return 'corrupt' if s in self.bad else None
    def read_derived(self,s,verify=True):return self.rows[s]

@contextmanager
def lock(root,run):yield

def row(i):return dict(rid=str(i),url=f'https://example.com/{i}',seen='2026-12-10T12:00:00+00:00',title='Japan government approves new national election rules today',themes=['ELECTION'],locs={'country:JA':[1,0]})

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'pin.py').write_text('pinned');self.manifest={'official':False,'files':{'pin.py':git_blob(b'pinned')}}
        (self.root/'candidate_freeze.json').write_text(json.dumps(self.manifest));self.store=StoreFixture(self.root)
    def go(self,start=A,end=B,**kw):return execute(self.store,start,end,lambda r:{'status':'offline'},root=self.root,lock_factory=lock,**kw)
    def test_missing_and_corrupt(self):
        self.assertEqual(self.go()['status'],'incomplete');self.store.rows[A]=[row(1)];self.store.bad.add(A)
        self.assertEqual(self.go()['status'],'incomplete');self.assertFalse((self.root/'research').exists())
    def test_replay_and_boundary(self):
        self.store.rows[A]=[row(1)];a=self.go();self.assertEqual(a['queue_pairs'],1);self.assertFalse(a['official']);self.assertEqual(a,self.go())
        self.store.rows[B]=[row(2)];self.assertEqual(self.go(B,C)['queue_pairs'],0)
    def test_changed_history(self):
        self.store.rows[A]=[row(1)];self.go();self.store.rows[A]=[row(2)]
        with self.assertRaises(ValueError):self.go()
    def test_freeze_tampering(self):
        (self.root/'pin.py').write_text('changed')
        with self.assertRaises(ValueError):self.go()
        with self.assertRaises(ValueError):verify_freeze(self.root,{'official':True,'files':{}})
    def test_budget_and_unresolved(self):
        self.store.rows[A]=[row(1)];x=self.go(budget=0);self.assertEqual(x['attempts'],[]);self.assertEqual(x['results'][0]['reason'],'not_selected')
        y=self.go(strategy='adaptive',budget=1);self.assertEqual(len(y['attempts']),1);self.assertEqual(y['results'][0]['state'],'insufficient_evidence')
