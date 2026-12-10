import unittest
from optional_entities import OPTIONAL,draft_pool,optional_attribution,VATICAN
from geo_audit import attribution
from test_engine import loc
class TestOptional(unittest.TestCase):
    def test_pool(self):
        self.assertEqual(len(draft_pool()),244); self.assertEqual(len(draft_pool(OPTIONAL)),247); self.assertEqual(len(draft_pool(OPTIONAL,False)),246)
        self.assertEqual(sum(x['entity_id']==VATICAN for x in draft_pool(OPTIONAL)),1)
        self.assertEqual(len({x['entity_id'] for x in draft_pool(OPTIONAL)}),247)
        with self.assertRaises(ValueError): draft_pool(['invalid'])
    def test_dc_vs_wa(self):
        d=loc(3,'Washington','US','USDC'); w=loc(2,'Washington','US','USWA'); self.assertEqual(set(optional_attribution(d+';'+w)),{'district:US-DC'});self.assertEqual(set(attribution(d+';'+w)),{'state:US-WA'})
    def test_puerto_rico_aliases(self):
        s=loc(1,'Puerto Rico','RQ')+';'+loc(2,'Puerto Rican','US','USPR');self.assertEqual(set(optional_attribution(s)),{'territory:PR'}); self.assertEqual(optional_attribution(s)['territory:PR']['tag_count'],2);self.assertFalse(attribution(s))
    def test_taiwan_no_rollup(self):
        s=loc(1,'Taiwan','TW')+';'+loc(4,'Taipei','TW','TW03');self.assertEqual(set(optional_attribution(s)),{'other:TW'});self.assertFalse(attribution(s))
    def test_vatican(self):
        s=loc(1,'Vatican City','VT');self.assertEqual(set(attribution(s)),{VATICAN});self.assertFalse(optional_attribution(s))
