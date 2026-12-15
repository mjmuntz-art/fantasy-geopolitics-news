import unittest
from fgnews.classification import classify
from fgnews.gazetteer import Gazetteer
from fgnews.screen import screen


def row(title, tags=(), themes=('ELECTION',)):
    return dict(title=title,locs={e:[1,0] for e in tags},themes=list(themes),url='https://example.com/a',rid='r',seen='2026-12-10T12:00:00+00:00')


class ClassificationTests(unittest.TestCase):
    def setUp(self):self.g=Gazetteer()
    def result(self,title,tags=(),themes=('ELECTION',)):
        return classify(row(title,tags,themes),self.g)
    def decision(self,title,e,themes=('ELECTION',)):
        return next(x for x in self.result(title,[e],themes)['decisions'] if x['entity']==e)
    def test_all_topics(self):
        for title,category in [('Japan government approves election rules','elections_government'),('Japan signs treaty','international_affairs'),('Japan announces budget','public_economy'),('Earthquake in Japan','disaster'),('Outbreak in Japan','public_health'),('Japan announces civil rights policy','civil_society')]:
            self.assertIn(category,self.result(title,['country:JA'])['categories'])
    def test_actor_and_direct_affected(self):
        for title,role in [('Japan government approves election rules','substantive_actor'),('Earthquake in Japan disrupts services','directly_affected'),('New sanctions against Japan announced','directly_affected'),('Outbreak in Japan prompts response','directly_affected')]:
            d=self.decision(title,'country:JA');self.assertEqual((d['status'],d['role']),('provisional',role))
    def test_city_local_actor(self):
        self.assertEqual(self.decision('Chicago city council approves new budget','state:US-IL')['status'],'provisional')
        self.assertNotEqual(self.decision('Tokyo signs trade treaty','country:JA')['status'],'provisional')
    def test_host_and_incidental(self):
        for title in ('Japan hosts summit on new tariff policy','Trade summit in Japan approves rules','Japan visitors discuss France budget','Japan visitors approve France budget'):
            self.assertNotEqual(self.decision(title,'country:JA')['status'],'provisional')
    def test_routine_and_conflict(self):
        self.assertEqual(self.decision('Japan NBA playoff preview','country:JA',())['status'],'rejected')
        self.assertEqual(self.decision('Japan NBA playoffs government policy','country:JA')['status'],'insufficient_evidence')
    def test_federal_state_and_dc(self):
        for title,e in [('California government announces White House policy','state:US-CA'),('District of Columbia council approves federal government policy','district:US-DC')]:
            self.assertNotEqual(self.decision(title,e)['status'],'provisional')
    def test_stale_and_unknown_freshness(self):
        self.assertEqual(self.result('Japan approves budget anniversary',['country:JA'])['freshness'],'possible_stale')
        self.assertEqual(self.result('Japan approves budget',['country:JA'])['freshness'],'unknown')
        self.assertNotEqual(self.decision('Japan approves budget anniversary','country:JA')['status'],'provisional')
    def test_ambiguous_no_forced_match(self):
        self.assertNotEqual(self.decision('Georgia government approves budget','country:GG')['status'],'provisional')
    def test_discovery_union(self):
        r=row('Tokyo and France discuss policy',['state:US-IL']);d=classify(r,self.g)
        self.assertTrue({x['entity'] for x in screen(r)['decisions']}<={x['entity'] for x in d['decisions']})
        self.assertIn('country:JA',{x['entity'] for x in d['decisions']})
        self.assertFalse(d['official'])
    def test_metadata_only_and_title_only(self):
        self.assertEqual(self.decision('Unclear headline','country:JA')['route'],'review')
        d=self.result('Japan approves budget',[])['decisions'][0];self.assertEqual(d['status'],'insufficient_evidence')
    def test_us_excluded(self):
        self.assertFalse(self.result('United States approves budget')['decisions'])
        with self.assertRaises(ValueError):self.result('United States approves budget',['country:US'])
    def test_no_topic_not_negative_truth(self):
        self.assertEqual(self.decision('Japan unusual headline','country:JA',())['status'],'insufficient_evidence')
    def test_no_automatic_credit(self):
        d=self.result('Japan approves budget',['country:JA']);self.assertFalse(d['official']);self.assertNotIn('points',d)

if __name__=='__main__':unittest.main()
