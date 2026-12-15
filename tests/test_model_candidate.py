import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path
from fgnews.model_candidate import FrozenTopic,role,assess
from fgnews.gazetteer import Gazetteer
from fgnews.topic_candidate import t_rule

class ModelCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.p=Path(self.temp.name)/'synthetic.json'
        self.m=dict(version='tfidf-logistic-v1',official=False,classes=[0,1],threshold=.5,round_digits=3,vocab={'government':0,'government budget':1},idf=[1.,2.],coef=[1.,2.],intercept=0.)
        self.pin()
    def pin(self):
        self.p.write_text(json.dumps(self.m));self.hash=hashlib.sha256(self.p.read_bytes()).hexdigest()
        return FrozenTopic(self.p,self.hash)
    def test_numeric_inference(self):
        m=self.pin();p=m.probability('government budget','','')
        self.assertAlmostEqual(p,1/(1+math.exp(-5/math.sqrt(5))))
        self.assertEqual(m.probability('unknown','',''),.5)
    def test_digest_and_shape(self):
        with self.assertRaises(ValueError):FrozenTopic(self.p,'0'*64)
        self.m['idf']=[1.]
        with self.assertRaises(ValueError):self.pin()
    def test_role_ambiguity_and_us(self):
        g=Gazetteer()
        self.assertTrue(role('Japan approves budget','',g,'country:JA')['signal'])
        self.assertFalse(role('Springfield approves budget','',g,'state:US-IL')['signal'])
        with self.assertRaises(ValueError):role('United States','','country:US','country:US')
    def test_external_geography_conflict(self):
        g=Gazetteer();g.add('Exampleville','state:US-IL','fixture')
        self.assertTrue(role('Exampleville budget','',g,'state:US-IL')['signal'])
        g.add('Exampleville','state:US-MO','fixture')
        self.assertFalse(role('Exampleville budget','',g,'state:US-IL')['signal'])
    def test_research_only(self):
        r=assess('Japan government budget','https://example.com/news','Japan government budget. '*30,'country:JA',Gazetteer(),self.pin())
        self.assertTrue(r['joint_ml']);self.assertFalse(r['official']);self.assertEqual(r['state'],'insufficient_evidence')
        self.assertEqual(t_rule('NBA playoffs','','government budget')['topic'],'no')
