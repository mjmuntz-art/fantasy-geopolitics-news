import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from fgnews.story_index import StoryIndex

A='20261210120000'; B='20261210121500'; C='20261210123000'
TITLE='Japan government approves new national election rules today'

def row(rid,title=TITLE, url=None, tags=('country:JA',)):
    return dict(rid=rid,title=title,url=url or 'https://example.com/'+rid,seen='2026-12-10T12:00:00+00:00',themes=['ELECTION'],locs={e:[1,0] for e in tags})

class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite';self.i=StoryIndex(self.path,A)
    def tearDown(self): self.i.close();self.tmp.cleanup()
    def test_restart_and_boundary(self):
        self.i.ingest(A,[row('a')]);original=self.i.review(A,B)['items'];self.assertEqual(len(original),1)
        self.i.close();self.i=StoryIndex(self.path,A);self.i.ingest(B,[row('b')]);self.assertEqual(self.i.stats()['stories'],1)
        self.assertEqual(self.i.review(A,B)['items'],original);self.assertEqual(self.i.review(B,C)['items'],[])
    def test_replay_and_changed_slot(self):
        self.assertTrue(self.i.ingest(A,[row('a'),row('b')]))
        self.assertFalse(self.i.ingest(A,[row('b'),row('a')]))
        with self.assertRaises(ValueError):self.i.ingest(A,[row('c')])
        self.assertEqual(self.i.stats()['members'],2)
    def test_gap_and_empty(self):
        with self.assertRaises(ValueError):self.i.ingest(B,[])
        self.assertEqual(self.i.review(A,B)['status'],'incomplete')
        self.i.ingest(A,[]);self.assertEqual(self.i.review(A,B)['status'],'provisional')
    def test_near_and_changes(self):
        self.i.ingest(A,[row('a')]);self.i.ingest(B,[row('b',TITLE+' officially'),row('c',TITLE.replace('approves','rejects')),row('d',TITLE+' 2027'),row('e',TITLE+' not')])
        self.assertEqual(self.i.stats()['stories'],5);self.assertEqual(self.i.stats()['links'],1)
    def test_url_update_not_suppressed(self):
        self.i.ingest(A,[row('a')]);self.i.ingest(B,[row('b',TITLE.replace('approves','rejects'),url='https://example.com/a')]);self.assertEqual(self.i.stats()['stories'],2);self.assertEqual(self.i.stats()['links'],1)
    def test_tag_mismatch(self):
        self.i.ingest(A,[row('a'),row('b',tags=('country:FR',))]);self.assertEqual(self.i.stats()['stories'],2)
    def test_rollback(self):
        with self.assertRaises(ValueError):self.i.ingest(A,[row('a'),row('b',tags=('country:US',))])
        self.assertEqual(self.i.stats(),dict(slots=0,stories=0,members=0,links=0))
    def test_config(self):
        with self.assertRaises(ValueError):StoryIndex(self.path,B)
    def test_short_titles_not_merged(self):
        self.i.ingest(A,[row('a','Japan election'),row('b','Japan election')]);self.assertEqual(self.i.stats()['stories'],2)
    def test_review_only(self):
        self.i.ingest(A,[row('a')]);r=self.i.review(A,B);self.assertFalse(r['official']);self.assertEqual(r['items'][0]['status'],'insufficient_evidence')

if __name__=='__main__':unittest.main()
