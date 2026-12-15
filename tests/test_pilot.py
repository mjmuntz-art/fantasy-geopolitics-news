import hashlib,json,tempfile,unittest
from pathlib import Path
from fgnews.pilot import evaluate,feature_counts,infer_counts
from fgnews.model_candidate import FrozenTopic
from fgnews.gazetteer import Gazetteer

class PilotTests(unittest.TestCase):
    def test_numeric_feature_parity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'model.json';p.write_text(json.dumps(dict(version='tfidf-logistic-v1',official=False,classes=[0,1],threshold=.5,round_digits=3,vocab={'government':0,'government budget':1},idf=[1.,2.],coef=[1.,2.],intercept=0.)))
            m=FrozenTopic(p,hashlib.sha256(p.read_bytes()).hexdigest())
            args=('Japan government budget','https://example.com/news','government budget. '*50)
            self.assertEqual(infer_counts(m,feature_counts(*args)),m.probability(*args))
            with self.assertRaises(ValueError):infer_counts(m,{'x':-1})
    def test_denominator_and_unresolved(self):
        sample=[dict(id='a',url='https://example.com/news',title='Japan government budget',entities=['country:JA']),dict(id='b',url='https://example.org/news',title='France election',entities=['country:FR'])]
        body='Japan government approves new national election rules. '*15
        def fetch(r):
            return dict(status='candidate_text_needs_review',body=body,sha256=hashlib.sha256(body.encode()).hexdigest(),record_id=r['rid'],url=r['url'],checked_at='2026-12-11T02:00:00Z',freshness={'evidence':[{'kind':'publication','value':'2026-12-10T11:00:00Z'}]}) if r['rid']=='a' else {'status':'robots_disallow'}
        report,packet=evaluate(sample,fetch,Gazetteer(),'20261211013000')
        self.assertEqual(len(report['rows']),2);self.assertEqual(len(packet['features']),1);self.assertFalse(report['official'])
        self.assertEqual(report['rows'][0]['roles'][0]['state'],'insufficient_evidence');self.assertEqual(report['rows'][1]['status'],'robots_disallow')
        self.assertNotIn('body',json.dumps(report))
    def test_ineligible_before_fetch(self):
        with self.assertRaises(ValueError):evaluate([dict(id='a',url='https://example.com/news',title='USA',entities=['country:US'])],lambda _:self.fail('network'),Gazetteer(),'20261211013000')
