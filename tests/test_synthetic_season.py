import unittest
from fgnews.synthetic_season import generate
from fgnews.qualification import digest

class SyntheticSeasonTests(unittest.TestCase):
    def test_exact_complete_packets(self):
        result=generate();self.assertFalse(result['official'])
        self.assertEqual([len(s['packets']) for s in result['scenarios']],[16,14,12])
        counts=set()
        for s in result['scenarios']:
            for i,item in enumerate(s['packets'],1):
                p=item['packet'];self.assertEqual(digest(p),item['sha256'])
                self.assertEqual(p['round'],i);self.assertTrue(p['settlement_allowed'])
                self.assertFalse(p['official']);self.assertEqual(p['provenance'],'synthetic')
                self.assertEqual(len(p['rows']),244+len(s['config']['optional']))
                self.assertNotIn('country:US',p['rows']);counts.add(p['expected_slots'])
                self.assertTrue(all(r['accepted']+r['rejected']==24 and r['unresolved']==0 for r in p['rows'].values()))
        self.assertEqual(counts,{476,480})
