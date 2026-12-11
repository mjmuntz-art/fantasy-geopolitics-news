import unittest
from fgnews.gazetteer import Gazetteer
from fgnews.geo_authority import AuthorityView
from fgnews.model_candidate import role

class AuthorityTests(unittest.TestCase):
    def setUp(self):
        self.g=Gazetteer()
        for name,e in [('Canada','country:MX'),('Canadian','state:US-TX'),('British','country:AS'),('London','country:CA'),('Ottawa','country:IV'),('council','state:US-ID')]:
            self.g.add(name,e,'geonames:cities')
        self.a=AuthorityView(self.g)
    def first(self,s,tags=()):return self.a.recognize(s,tags)[0]
    def test_registry_context_and_raw_candidates(self):
        m=self.first('Canada announces sanctions',['country:CA'])
        self.assertEqual(m['candidates'],['country:CA']);self.assertEqual(m['status'],'corroborated_mention')
        self.assertIn('country:MX',m['raw_candidates'])
        self.assertEqual(self.g.recognize('Canada announces sanctions')[0]['status'],'ambiguous')
    def test_demonym_context(self):
        self.assertEqual(self.first('Canadian government approves budget')['candidates'],['country:CA'])
        self.assertEqual(self.first('British government approves budget')['candidates'],['country:UK'])
        self.assertEqual(self.first('Iranian individuals')['candidates'],['country:IR'])
    def test_no_cross_sentence_or_list(self):
        for s in ('Canada. Government approves budget','Canada, Mexico','canadian government approves budget'):
            self.assertEqual(self.first(s)['status'],'ambiguous')
    def test_ambiguous_not_resolved_by_tag(self):
        self.assertEqual(self.first('Springfield',['state:US-IL'])['status'],'ambiguous')
        self.assertEqual(self.first('Georgia government approves budget',['country:GG'])['status'],'ambiguous')
    def test_qualifier(self):
        self.assertEqual(self.first('Springfield, Illinois')['candidates'],['state:US-IL'])
        self.g.add('London','country:UK','geonames:cities')
        self.assertEqual(self.first('London, United Kingdom')['candidates'],['country:UK'])
    def test_national_us_remains_reference(self):
        self.g.add('United States','state:US-TX','geonames:cities')
        m=self.first('United States government approves budget')
        self.assertEqual(m['status'],'ambiguous');self.assertTrue(m['blocked'])
        self.assertFalse(role('United States government approves budget','',self.a,'state:US-TX')['signal'])
    def test_common_word_and_ambiguous_city(self):
        self.assertEqual(self.first('council approves budget')['status'],'ambiguous')
        self.assertEqual(self.first('Ottawa city council approves budget')['status'],'ambiguous')
    def test_recognition_is_not_causation(self):
        # The prominence API can signal a subject even in routine advice; not credit.
        r=role('Canadian citizens receive travel tips','',self.a,'country:CA')
        self.assertTrue(r['signal'])
