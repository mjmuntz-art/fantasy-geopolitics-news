import unittest
from fgnews.qualification import *
from fgnews.gazetteer import POOL

SEED=b'x'*32
E=sorted(POOL)
def frame():
    return [dict(group_id='g1',refs=['a'],queued_entities=['country:JA','state:US-IL']),dict(group_id='g2',refs=['b'],queued_entities=[])]
def sample():
    g=validate_frame(frame(),E)
    return sample_pairs(g,E,SEED,expected_frame_sha256=digest(dict(groups=g,eligible=E)),expected_seed_sha256=seed_commitment(SEED))
def labels(ids,who,v):
    return dict(reviewer=who,labels={i:dict(label=v,reason='synthetic') for i in ids})

class QualificationTests(unittest.TestCase):
    def test_full_pool_and_blind(self):
        s=sample();self.assertEqual(sum(s['populations'].values()),494)
        self.assertEqual(s['populations']['country:queued'],1)
        self.assertEqual(s['populations']['state:queued'],1)
        self.assertEqual(s,sample())
        self.assertTrue(all(set(r)=={'blind_id','entity','refs'} for r in blind_rows(s)))
        self.assertTrue(any(r['stratum'].endswith(':unqueued') for r in s['rows']))
    def test_frame_seed_and_overlap(self):
        with self.assertRaises(ValueError):sample_pairs(frame(),E,SEED,expected_frame_sha256='0'*64,expected_seed_sha256=seed_commitment(SEED))
        g=frame();g[1]['refs']=['a']
        with self.assertRaises(ValueError):validate_frame(g,E)
        with self.assertRaises(ValueError):validate_frame(frame(),E+['country:US'])
        with self.assertRaises(ValueError):sample_pairs(frame(),E,SEED,expected_frame_sha256='0'*64,expected_seed_sha256='0'*64)
    def test_duplicate_partition(self):
        a=['a','b','c','d'];m=dict(a='g1',b='g1',c='g2',d='g3');links=[['a','c']]
        s=sample_duplicates(a,m,links,SEED,expected_frame_sha256=digest(dict(articles=a,merged=m,linked=links)),expected_seed_sha256=seed_commitment(SEED))
        self.assertEqual(s['populations'],dict(merge=1,linked=1,other=4))
        self.assertEqual(len(s['rows']),6)
        self.assertTrue(all(set(r)=={'blind_id','refs'} for r in blind_rows(s)))
    def test_unknown_and_abstention_not_negative(self):
        s=sample();ids={r['blind_id'] for r in s['rows']};p={k:{i:'abstain' for i in ids} for k in CANDIDATES}
        seal=seal_predictions(s,p);a=adjudicate(s,labels(ids,'r1','yes'),labels(ids,'r2','yes'),labels([],'r3','unknown'))
        r=evaluate(s,seal,a,expected_prediction_sha256=seal['sha256'],expected_label_sha256=digest(a))
        v=r['results'][CANDIDATES[0]]
        self.assertEqual(v['known_recall'],0);self.assertIsNone(v['known_precision']);self.assertFalse(r['qualification_ready'])
        a=adjudicate(s,labels(ids,'r1','unknown'),labels(ids,'r2','unknown'),labels([],'r3','unknown'))
        v=evaluate(s,seal,a,expected_prediction_sha256=seal['sha256'],expected_label_sha256=digest(a))['results'][CANDIDATES[0]]
        self.assertEqual(v['resolved'],0);self.assertEqual(v['counts']['un'],len(ids))
    def test_seals_and_reviewer_separation(self):
        s=sample();ids={r['blind_id'] for r in s['rows']};p={k:{i:'yes' for i in ids} for k in CANDIDATES}
        with self.assertRaises(ValueError):adjudicate(s,labels(ids,'r1','yes'),labels(ids,'r1','yes'),labels([],'r3','unknown'))
        with self.assertRaises(ValueError):adjudicate(s,labels(ids,'r1','yes'),labels(ids,'r2','no'),labels([],'r3','unknown'))
        a=adjudicate(s,labels(ids,'r1','yes'),labels(ids,'r2','no'),labels(ids,'r3','unknown'))
        self.assertEqual(a['disagreements'],len(ids));seal=seal_predictions(s,p)
        with self.assertRaises(ValueError):evaluate(s,seal,a,expected_prediction_sha256='0'*64,expected_label_sha256=digest(a))
        p[CANDIDATES[0]].pop(next(iter(ids)))
        with self.assertRaises(ValueError):seal_predictions(s,p)
    def test_census_exact_bounds(self):
        a=['a','b','c'];m=dict(a='x',b='x',c='y');links=[]
        s=sample_duplicates(a,m,links,SEED,expected_frame_sha256=digest(dict(articles=a,merged=m,linked=links)),expected_seed_sha256=seed_commitment(SEED))
        p={r['blind_id']:('yes' if r['stratum']=='merge' else 'no') for r in s['rows']}
        review={i:dict(label=v,reason='synthetic') for i,v in p.items()}
        a=adjudicate(s,dict(reviewer='r1',labels=review),dict(reviewer='r2',labels=review),labels([],'r3','unknown'))
        seal=seal_predictions(s,{'frozen-story-index':p})
        v=evaluate(s,seal,a,expected_prediction_sha256=seal['sha256'],expected_label_sha256=digest(a))['results']['frozen-story-index']
        self.assertEqual(v['conservative_95_precision'],[1,1]);self.assertEqual(v['conservative_95_recall'],[1,1])
