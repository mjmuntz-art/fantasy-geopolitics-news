from copy import deepcopy
import json
import unittest
from test_integration_prep import score_fixture
from fgnews.provisional_score import build
from fgnews.provisional_revision import build_revision
from fgnews.qualification import digest

def fixture():
    a=score_fixture();b=deepcopy(a)
    for d in b['decisions']:
        if d['group']=='development-a' and d['entity']=='country:JA':
            d['label']='no';d['evidence_id']='fixture-correction'
        if d['group']=='development-a' and d['entity']=='country:CA':
            d['label']='yes';d['evidence_id']='fixture-correction'
    p=build(**a,expected_input_sha256=digest(a))
    return a,b,digest(p)

def revise(a,b,p):
    return build_revision(a,b,original_input_sha256=digest(a),replacement_input_sha256=digest(b),previous_packet_sha256=p,revision_id='fixture-revision-1',reason='attribution',evidence_ref='fixture-correction')

class RevisionTests(unittest.TestCase):
    def test_rebuild_exact_correction(self):
        a,b,p=fixture();r=revise(a,b,p)
        self.assertEqual(p,'59c496998156725bdae3c0b9d1e1f2f04c54e9c0801730fe279a337387612c4e')
        self.assertEqual(r['changes'],{'country:CA':[1,2],'country:JA':[1,0]})
        self.assertFalse(r['official']);self.assertEqual(digest(r['packet']),r['replacement_sha256'])
        print('REVISION_3F5 '+json.dumps(dict(previous=p,replacement=r['replacement_sha256'],replacement_input=r['packet']['input_sha256'],envelope=digest(r),changes=r['changes']),sort_keys=True))
    def test_fail_closed(self):
        a,b,p=fixture()
        with self.assertRaises(ValueError):revise(a,b,'0'*64)
        with self.assertRaises(ValueError):revise(a,a,p)
        c=deepcopy(b);c['decisions'].pop()
        with self.assertRaises(ValueError):revise(a,c,p)
        c=deepcopy(b);c['mode']='diagnostic'
        with self.assertRaises(ValueError):revise(a,c,p)
        c=deepcopy(b);c['round_number']=2
        with self.assertRaises(ValueError):revise(a,c,p)
        c=deepcopy(a);c['decisions'][0]['evidence_id']='different-evidence'
        with self.assertRaisesRegex(ValueError,'no score change'):revise(a,c,p)
