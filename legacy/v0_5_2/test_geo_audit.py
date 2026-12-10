import tempfile, unittest, zipfile
from pathlib import Path
from geo_audit import attribution, mentions, slug, audit
from test_engine import loc, row

class TestGeoAudit(unittest.TestCase):
    def test_georgia_distinct_and_us_no_rollup(self):
        g=attribution(';'.join([loc(1,'Georgia','GG'),loc(2,'Georgia','US','USGA'),loc(3,'Chicago','US','USIL')]))
        self.assertEqual(set(g),{'country:GG','state:US-GA','state:US-IL'})
        self.assertTrue(g['state:US-GA']['explicit']); self.assertFalse(g['state:US-IL']['explicit'])
    def test_offsets(self):
        a=loc(4,'Tokyo','JA','JA40').rsplit('#',1)[0]
        self.assertFalse(attribution(a+'#900;'+a+'#900')['country:JA']['early_or_repeated'])
        self.assertTrue(attribution(a+'#900;'+a+'#1500')['country:JA']['early_or_repeated'])
        self.assertTrue(attribution(a+'#600')['country:JA']['early_or_repeated'])
    def test_unknown_and_malformed(self):
        a=list(mentions(loc(3,'Washington','US','USDC')+';'+loc(1,'Taiwan','TW')+';bad'))
        self.assertEqual([x['status'] for x in a],['outside_pool_or_unmapped','outside_pool_or_unmapped','malformed'])
    def test_slug_signal(self):
        a='https://example.org/2026/this-is-a-very-long-article-slug-123456.html'; b='https://another.net/news/this-is-a-very-long-article-slug'
        self.assertEqual(slug(a),slug(b)); self.assertTrue(slug(a)); self.assertEqual(slug('https://example.org/news/12345'),'')
    def test_audit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.zip'; x=loc(2,'Illinois','US','USIL'); j=loc(1,'Japan','JA')
            with zipfile.ZipFile(p,'w') as z:z.writestr('a.tsv','\n'.join([row(1,'https://one.example/this-is-a-very-long-article-slug',[x,j]),row(2,'https://two.example/this-is-a-very-long-article-slug',[x,j]),row(3,'https://one.example/sports',[j],'SPORTS')]))
            r=audit([p],Path(d)/'out'); self.assertEqual(r['unique_articles'],3); self.assertEqual(r['candidate_topic_articles'],2); self.assertEqual(r['rules']['all_mapped']['pairs'],4); self.assertEqual(r['suspected_cross_host_slug_groups'],1)
            self.assertEqual(r['v02_mapping_disagreements'],[])
if __name__=='__main__': unittest.main()
