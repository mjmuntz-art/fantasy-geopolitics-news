import io
import unittest
import zipfile
from fgnews.geonames_audit import audit,unpack,index_digest
from fgnews.gazetteer import Gazetteer
from test_gazetteer import city

def country(iso,fips):
    return '\t'.join([iso,'XXX','000',fips]+['x']*15)

class GeoAuditTests(unittest.TestCase):
    def test_audit_fixture(self):
        cities='\n'.join([city('Nagoya','JP','01'),city('Peoria','US','IL'),city('Peoria','XX','01'),city('Taipei','TW','01')]).encode()
        a=audit(cities,b'US.IL\tIllinois\tIllinois\t123',('\n'.join([country('JP','JA'),country('US','US'),country('TW','TW')])).encode())
        self.assertEqual(a['city_rows'],4);self.assertEqual(a['blocked_city_rows'],1);self.assertTrue(a['us_exclusion'])
        self.assertGreater(a['aliases'],a['baseline_aliases']);self.assertFalse(a['official'])
        self.assertTrue(any(x['name']=='Peoria' and 'ambiguous' in x['statuses'] for x in a['probes']))
        self.assertEqual(a['index_sha256'],audit(cities,b'US.IL\tIllinois\tIllinois\t123',('\n'.join([country('JP','JA'),country('US','US'),country('TW','TW')])).encode())['index_sha256'])
    def test_unpack(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('cities1000.txt','hello');z.writestr('readme.txt','notice')
        self.assertEqual(unpack(b.getvalue()),b'hello')
    def test_reject_wrong_zip(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('../wrong.txt','hello')
        with self.assertRaises(ValueError):unpack(b.getvalue())
    def test_digest_content_not_counts(self):
        a,b=Gazetteer(),Gazetteer();a.add('Exampletown','country:JA','test');b.add('Exampletown','country:FR','test')
        self.assertEqual(len(a.index),len(b.index));self.assertNotEqual(index_digest(a),index_digest(b))
