import unittest
from hashlib import sha256
from fgnews.verification import run, inspect, candidates
from fgnews.story_index import StoryIndex
from tempfile import TemporaryDirectory
from pathlib import Path
from fgnews.gazetteer import Gazetteer


def rec(i,host='example.com',route='review'):
    return dict(rid=str(i),url=f'https://{host}/{i}',slot='20261210120000',route=route)


def evidence(r):
    body='Japan government approves new national election rules. '*15
    return dict(status='candidate_text_needs_review',body=body,sha256=sha256(body.encode()).hexdigest(),record_id=r['rid'],url=r['url'],checked_at='2026-12-10T13:00:00Z',freshness={'evidence':[{'kind':'publication','value':'2026-12-10T11:00:00Z'}]})


class VerificationTests(unittest.TestCase):
    def test_budget_fallback(self):
        a,b=rec(1),rec(2,'else.example')
        out=run({('s','country:JA'):[a,b]},lambda r:evidence(r) if r==b else {'status':'unavailable'},budget=2)
        self.assertEqual(len(out['attempts']),2);self.assertTrue(out['results'][0]['role_signal']);self.assertFalse(out['official'])
    def test_zero_budget(self):
        out=run({('s','country:JA'):[rec(1)]},lambda r:self.fail('unexpected call'),budget=0)
        self.assertFalse(out['results'][0]['attempted'])
    def test_cache_and_host_cap(self):
        a,b=rec(1),rec(2)
        out=run({('a','country:JA'):[a],('b','country:FR'):[a],('c','country:JA'):[b]},evidence,budget=4,host_cap=1)
        self.assertEqual(len(out['attempts']),1);self.assertEqual(sum(x['attempted'] for x in out['results']),2)
    def test_invalid_extract(self):
        r=rec(1);s=evidence(r);s['body']+='changed'
        self.assertEqual(inspect(r,'country:JA',s,Gazetteer())['reason'],'invalid_extract')
    def test_dates(self):
        r=rec(1);s=evidence(r);s['freshness']['evidence']=[{'kind':'modified','value':'2026-12-10T11:00:00Z'}]
        self.assertEqual(inspect(r,'country:JA',s,Gazetteer())['freshness'],'unknown_or_conflicting')
        s['freshness']['evidence']=[{'kind':'publication','value':'2026-11-10T11:00:00Z'}]
        self.assertEqual(inspect(r,'country:JA',s,Gazetteer())['freshness'],'outside_observation_range')
    def test_identity_and_us(self):
        r=rec(1);s=evidence(r);s['record_id']='bad'
        self.assertEqual(inspect(r,'country:JA',s,Gazetteer())['reason'],'source_mismatch')
        with self.assertRaises(ValueError):run({('s','country:US'):[r]},evidence,budget=1)
    def test_no_verified_credit(self):
        r=rec(1);x=inspect(r,'country:JA',evidence(r),Gazetteer())
        self.assertTrue(x['role_signal']);self.assertEqual(x['state'],'insufficient_evidence');self.assertNotIn('body',x)

    def test_alternate_representatives(self):
        with TemporaryDirectory() as d:
            i=StoryIndex(Path(d)/'test.sqlite','20261210120000')
            try:
                with self.assertRaises(ValueError):candidates(i,'20261210120000','20261210121500')
                rows=[dict(rid=str(n),url=f'https://{h}/{n}',title='Japan government approves new national election rules today',seen='2026-12-10T12:00:00+00:00',themes=['ELECTION'],locs={'country:JA':[1,0]}) for n,h in [(1,'example.com'),(2,'other.example')]]
                i.ingest('20261210120000',rows)
                q=candidates(i,'20261210120000','20261210121500');self.assertEqual(len(q),1);self.assertEqual(len(next(iter(q.values()))),2)
            finally:i.close()
    def test_conflicting_dates(self):
        r=rec(1);s=evidence(r);s['freshness']['evidence'].append({'kind':'publication','value':'2026-12-10T10:00:00Z'})
        self.assertEqual(inspect(r,'country:JA',s,Gazetteer())['freshness'],'unknown_or_conflicting')
    def test_failed_fetch_counts_against_budget(self):
        def fail(r):raise OSError('offline')
        out=run({('s','country:JA'):[rec(1),rec(2)]},fail,budget=1)
        self.assertEqual(len(out['attempts']),1);self.assertEqual(out['attempts'][0]['status'],'retrieval_error')

if __name__=='__main__':unittest.main()
