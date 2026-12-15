import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from hashlib import sha256
from fgnews.gazetteer import Gazetteer, discovery, POOL


def city(name, iso, admin, ascii_name=None):
    return '\t'.join(['123',name,ascii_name or name,'','0','0','P','PPL',iso,'',admin,'','','','10000','','','UTC','2026-01-01'])


class GazetteerTests(unittest.TestCase):
    def setUp(self):self.g=Gazetteer()
    def load(self, lines, kind='cities'):
        with TemporaryDirectory() as d:
            p=Path(d)/'data.txt';p.write_text('\n'.join(lines),encoding='utf-8')
            self.g.import_geonames(p,kind,sha256(p.read_bytes()).hexdigest())
    def test_registry(self):
        self.assertEqual(len(POOL),247);self.assertEqual(self.g.manifest()['entities'],247)
        self.assertFalse(self.g.manifest()['external_loaded'])
    def test_city_and_state(self):
        r=self.g.recognize('Tokyo and Chicago discuss policy',['country:JA','state:US-IL'])
        self.assertEqual([m['status'] for m in r],['corroborated_mention']*2)
    def test_ambiguity_not_resolved_by_tag(self):
        r=self.g.recognize('Georgia and Springfield vote',['country:GG','state:US-IL'])
        self.assertEqual([m['status'] for m in r],['ambiguous']*2)
        self.assertIn('state:US-GA',r[0]['candidates'])
    def test_longest_match(self):
        r=self.g.recognize('North Korea and Washington DC',['country:KN'])
        self.assertEqual([m['candidates'] for m in r],[['country:KN'],['district:US-DC']])
    def test_us_reference(self):
        self.assertEqual(self.g.recognize('United States election')[0]['candidates'],[])
        with self.assertRaises(ValueError):self.g.recognize('United States',['country:US'])
    def test_boundaries(self):
        self.assertEqual(self.g.recognize('Japaneseish Chicagoan'),[])
    def test_import_iso_not_fips(self):
        self.load([city('Lyon','FR','84'),city('Nagoya','JP','01'),city('Peoria','US','IL')])
        self.assertEqual([m['candidates'] for m in self.g.recognize('Lyon Nagoya Peoria')],[['country:FR'],['country:JA'],['state:US-IL']])
    def test_outside_pool_collision(self):
        self.load([city('Exampleville','FR','01'),city('Exampleville','XK','01')])
        r=self.g.recognize('Exampleville',['country:FR'])[0]
        self.assertEqual(r['status'],'ambiguous');self.assertTrue(r['blocked'])
    def test_admin_and_accent(self):
        self.load(['CA.10\tQuébec\tQuebec\t123','US.IL\tIllinois\tIllinois\t456'],'admin1')
        self.assertEqual(self.g.recognize('Québec')[0]['candidates'],['country:CA'])
        self.assertEqual(self.g.recognize('Illinois')[0]['candidates'],['state:US-IL'])
    def test_hash_and_atomic_parse(self):
        before=self.g.manifest()
        with TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_text(city('Newtown','FR','01')+'\nmalformed')
            with self.assertRaises(ValueError):self.g.import_geonames(p,'cities','0'*64)
            with self.assertRaises(ValueError):self.g.import_geonames(p,'cities',sha256(p.read_bytes()).hexdigest())
        self.assertEqual(self.g.manifest(),before)
    def test_discovery_not_credit(self):
        r=discovery({'title':'Trade conference in Tokyo','locs':{}},self.g)
        self.assertEqual(r['review_entities'],['country:JA']);self.assertFalse(r['official'])
        self.assertNotIn('points',r)

if __name__=='__main__':unittest.main()
