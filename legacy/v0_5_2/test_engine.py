import tempfile, unittest, zipfile
from pathlib import Path
from engine import connect, ingest, compare, parse_locations, canonical_url

def loc(kind,name,cc,adm=''):
    return f'{kind}#{name}#{cc}#{adm}##0#0#id#10'
def row(i,url,locs,theme='ELECTION',seen='20261203120000'):
    return '\t'.join([str(i),seen,'1','example',url,'','',theme,'', '', ';'.join(locs)]+['']*16)
class TestEngine(unittest.TestCase):
    def test_geo(self):
        self.assertEqual(parse_locations(';'.join([loc(3,'Chicago','US','USIL'),loc(2,'Georgia','US','USGA'),loc(1,'Georgia','GG'),loc(1,'Japan','JA')])),['country:GG','country:JA','state:US-GA','state:US-IL'])
    def test_us_independent(self):
        self.assertEqual(parse_locations(';'.join([loc(1,'United States','US'),loc(2,'Illinois','US','USIL')])),['country:US','state:US-IL'])
    def test_url(self):
        self.assertEqual(canonical_url('https://EXAMPLE.com/a?utm_source=x&id=2#foo'),'https://example.com/a?id=2')
    def test_ingest_and_score(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fixture.zip'; db=connect(':memory:'); self.addCleanup(db.close); il=loc(2,'Illinois','US','USIL'); ja=loc(1,'Japan','JA')
            records=[row(1,'https://example.com/a',[il,il,ja]),row(2,'https://example.com/a?utm_source=x',[il]),row(3,'https://example.com/b',[il]),row(4,'https://example.com/c',[il]),row(5,'https://example.com/d',[il]),row(6,'https://example.com/sports',[il],'SPORTS'),row(7,'https://example.com/end',[ja],seen='20261207060000'),row(8,'https://example.com/baseline',[ja],seen='20261126120000'),'broken']
            with zipfile.ZipFile(p,'w') as z: z.writestr('fixture.csv','\n'.join(records))
            r=ingest(db,p); self.assertEqual(r['rows_seen'],9); self.assertEqual(r['duplicates'],1); self.assertEqual(r['rejected'],1)
            self.assertEqual(ingest(db,p)['status'],'already ingested')
            out={x['entity']:x for x in compare(db,'2026-12-03','2026-12-07')}
            self.assertEqual(out['state:US-IL']['raw'],4); self.assertEqual(out['state:US-IL']['source_cap'],3)
            self.assertEqual(out['country:JA']['raw'],1); self.assertEqual(out['country:JA']['baseline_mean'],0.25)
            self.assertNotIn('country:US',out)
if __name__=='__main__': unittest.main()
