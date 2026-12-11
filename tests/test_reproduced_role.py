import hashlib,json,tempfile,unittest
from pathlib import Path
from fgnews.reproduced_role import OriginalRole

class OriginalRoleTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.p=Path(self.t.name)/'aliases.json'
        self.m=dict(version='original-role-aliases-v1',official=False,aliases=[['Japan','country:JA','name'],['Japanese','country:JA','demonym'],['Canada','country:CA','name'],['United States','country:US','reference']])
        self.r=self.load()
    def load(self):
        self.p.write_text(json.dumps(self.m));return OriginalRole(self.p,hashlib.sha256(self.p.read_bytes()).hexdigest())
    def test_title_and_case(self):
        self.assertEqual(self.r.role('Japanese cabinet meets','','country:JA')['reason'],'named_in_title')
        self.assertFalse(self.r.role('japanese cabinet meets','','country:JA')['signal'])
    def test_early_and_repeated(self):
        self.assertEqual(self.r.role('Budget','Japan and Canada met. Japan and Canada agreed.','country:JA')['reason'],'early_and_repeated')
        self.assertFalse(self.r.role('Budget','Japan and Canada met.','country:JA')['signal'])
    def test_single_top_and_reference(self):
        self.assertEqual(self.r.role('Budget','x'*500+' Japan. United States.','country:JA')['reason'],'most_mentioned_entity')
        with self.assertRaises(ValueError):self.r.role('United States','','country:US')
    def test_hash_and_collision(self):
        with self.assertRaises(ValueError):OriginalRole(self.p,'0'*64)
        self.m['aliases'].append(['Japan','country:CA','city'])
        with self.assertRaises(ValueError):self.load()
    def test_original_ambiguous_context(self):
        self.assertTrue(self.r.role('Georgia government in Tbilisi','','country:GG')['signal'])
        self.assertFalse(self.r.role('Georgia','','country:GG')['signal'])
        self.assertTrue(self.r.role('Washington state announces policy','','state:US-WA')['signal'])
    def test_unfrozen_inputs(self):
        class Dummy:sha256='0'*64
        with self.assertRaises(ValueError):self.r.assess('Japan','','Japan '*100,'country:JA',Dummy())
