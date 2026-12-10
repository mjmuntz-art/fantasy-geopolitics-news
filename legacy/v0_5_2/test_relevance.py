import unittest,tempfile,zipfile
from pathlib import Path
from relevance import topic,geo,dedup,load,audit,US,DC
from optional_entities import draft_pool,OPTIONAL
from engine import connect,ingest,compare
from test_engine import loc,row

def doc(title,locations='',themes=(),i='1',source='example.org',author=''):
    return dict(title=title,loc=locations,themes=themes,id=i,source=source,url='https://'+source+'/news/'+i,author=author,seen='2026-12-10T12:30:00+00:00')
def roles(d): return {r['entity']:r for r in geo(d)}
class Relevance(unittest.TestCase):
    def test_us_never_draftable(self):
        self.assertEqual(len(draft_pool(OPTIONAL)),247);self.assertNotIn(US,{r['entity_id'] for r in draft_pool(OPTIONAL)})
        self.assertEqual(roles(doc('United States election',loc(1,'United States','US')))[US]['role'],'reference_only')
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'batch.zip';db=connect(':memory:'); self.addCleanup(db.close)
            with zipfile.ZipFile(p,'w') as z:z.writestr('a.tsv',row(1,'https://example.com/a',[loc(1,'United States','US'),loc(2,'Illinois','US','USIL')]))
            ingest(db,p);self.assertEqual({x['entity'] for x in compare(db,'2026-12-03','2026-12-07')},{'state:US-IL'})
    def test_entertainment_and_missing(self):
        self.assertEqual(topic(doc('Creative cookbooks',themes=['GENERAL_GOVERNMENT']))['topic_status'],'review')
        self.assertEqual(topic(doc(''))['topic_status'],'review')
        self.assertEqual(topic(doc('Japan announces trade agreement'))['topic_status'],'candidate')
    def test_dc_local_federal_shared(self):
        l=loc(3,'Washington','US','USDC')+';'+loc(1,'United States','US')
        self.assertEqual(roles(doc('Congress debates national budget in Washington, D.C.',l))[DC]['role'],'host_or_federal_candidate')
        self.assertEqual(roles(doc('DC Council approves housing policy',l))[DC]['role'],'candidate')
        self.assertEqual(roles(doc('Congress debates DC statehood',l))[DC]['role'],'candidate')
        self.assertEqual(topic(doc('DC Council approves housing plan'))['topic_status'],'candidate')
    def test_host_and_metadata_only(self):
        l=loc(1,'France','FR')+';'+loc(4,'Geneva','SZ')
        r=roles(doc('France and Japan meet in Switzerland for trade talks',l))
        self.assertEqual(r['country:FR']['role'],'candidate');self.assertEqual(r['country:SZ']['role'],'review');self.assertEqual(r['country:JA']['reason'],'title_only_possible_missing_mapping')
    def test_ambiguity(self):
        l=loc(1,'Georgia','GG')+';'+loc(2,'Georgia','US','USGA')
        r=roles(doc('Georgia election',l));self.assertEqual(r['country:GG']['role'],'review');self.assertEqual(r['state:US-GA']['role'],'review')
    def test_wire_candidate_only(self):
        t='Japan and France hold talks on new trade agreement'; ds=[doc(t,i='1',author='The Associated Press'),doc(t,i='2',source='two.org',author='Associated Press'),doc(t,i='3',source='three.org',author='Independent Reporter')];g,w,f=dedup(ds)
        self.assertEqual(set(w),{'1','2'});self.assertEqual(len(set(w.values())),1);self.assertEqual(f,{'1','2','3'})
    def test_integrated(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.zip';r=row(1,'https://example.com/a',[loc(1,'United States','US'),loc(3,'Washington','US','USDC')],seen='20261210123000').split('\t');r[26]='<PAGE_TITLE>Congress debates DC statehood</PAGE_TITLE>'
            with zipfile.ZipFile(p,'w') as z:z.writestr('a.tsv','\t'.join(r))
            report=audit([p],Path(d)/'out');self.assertEqual(report['combined_candidate_pairs'],1);self.assertEqual(report['dc']['combined_candidate'],1);self.assertFalse(report['official_points'])
if __name__=='__main__':unittest.main()
