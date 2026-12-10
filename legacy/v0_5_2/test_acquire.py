import hashlib, io, tempfile, unittest, zipfile
from pathlib import Path
from acquire import parse_manifest, expected, process, coverage, diagnostics
from engine import connect, parse_locations
from registry import ENTITIES,FIPS
from test_engine import loc,row
class Acquisition(unittest.TestCase):
    def fixture(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z: z.writestr('20261210130000.gkg.csv',row(1,'https://example.com/a',[loc(2,'Illinois','US','USIL'),loc(1,'Japan','JA')],seen='20261210130000'))
        data=b.getvalue(); slot='20261210130000'; name=slot+'.gkg.csv.zip'; item=parse_manifest([f'{len(data)} {hashlib.md5(data).hexdigest()} https://example.com/{name}'])[slot]
        return data,item
    def test_registry(self):
        self.assertEqual(len(ENTITIES),245); self.assertEqual(sum(r['kind']=='country' for r in ENTITIES),195); self.assertEqual(len({r['entity_id'] for r in ENTITIES}),245); self.assertEqual(len(FIPS),196)
        self.assertEqual(parse_locations(loc(1,'Puerto Rico','RQ')),[]); self.assertEqual(parse_locations(loc(1,'Gaza','GZ')),['country:PALESTINE'])
        self.assertEqual(parse_locations(loc(1,'Georgia','GG')),['country:GG'])
    def test_slots(self):
        self.assertEqual(list(expected('20261210130000','20261210133000')),['20261210130000','20261210131500'])
        with self.assertRaises(ValueError): list(expected('20261210130100','20261210133000'))
    def test_manifest(self):
        data,item=self.fixture(); self.assertEqual(parse_manifest(['12 '+'0'*32+' http://x/20261210130000.export.CSV.zip']),{})
        with self.assertRaises(ValueError): parse_manifest([f'1 bad https://x/{item["name"]}'])
    def test_ingestion_retry_and_completeness(self):
        data,item=self.fixture(); db=connect(':memory:'); self.addCleanup(db.close)
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            with self.assertRaises(ValueError): process(db,item,folder,lambda url:io.BytesIO(b'bad'))
            self.assertFalse(coverage(db,[item['slot']])['complete']); self.assertFalse(list(folder.glob('*.part')))
            r=process(db,item,folder,lambda url:io.BytesIO(data)); self.assertEqual(r['accepted'],1)
            self.assertEqual(process(db,item,folder,lambda url: self.fail('network called'))['status'],'verified previously')
            self.assertTrue(coverage(db,[item['slot']])['complete']); self.assertFalse(coverage(db,[item['slot'],'20261210131500'])['complete'])
            diag=diagnostics(db); self.assertEqual(diag['candidate_entity_count'],2); self.assertEqual(len(diag['candidate_entities']),245)
if __name__=='__main__': unittest.main()
