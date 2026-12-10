import unittest,time,tempfile,hashlib,json
from pathlib import Path
from datetime import date
from validation.deadline import bounded
from validation.batch import load_checkpoint,save_checkpoint
from validation.freshness import assess
from validation.extraction import extract_candidate

def slow():time.sleep(10)
def fast():return 'ok'

class Recovery(unittest.TestCase):
    def test_hard_deadline(self):
        start=time.monotonic()
        with self.assertRaises(TimeoutError):bounded(slow,timeout=.3)
        self.assertLess(time.monotonic()-start,4)
        self.assertEqual(bounded(fast,timeout=5),'ok')
    def test_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);rid='20261210123000-1';url='https://example.org/story';f=p/(rid+'.txt');f.write_text('test')
            row=dict(record_id=rid,url=url,status='candidate_text_needs_review',sha256=hashlib.sha256(f.read_bytes()).hexdigest())
            save_checkpoint(p/'retrieval_report.json',[row]);self.assertEqual(load_checkpoint(p,[(rid,url)]),([row],{rid}))
            f.write_text('wrong')
            with self.assertRaises(ValueError):load_checkpoint(p,[(rid,url)])
    def test_timezone(self):
        html='<meta property="article:published_time" content="2026-12-10T03:58:45Z"><script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2026-12-09T22:58:45-05:00"}</script>'
        a=assess(html,'https://example.org/a',date(2026,12,10));self.assertEqual(a['status'],'recent_publication_candidate');self.assertEqual(len({e['utc'] for e in a['evidence']}),1)
    def test_main_fallback(self):
        html='<main>'+''.join('<p>'+('A substantive news paragraph about a public policy development. '*4)+'</p>' for _ in range(3))+'</main>'
        self.assertEqual(extract_candidate(html)[1],'main_paragraphs_fallback')
        self.assertIsNone(extract_candidate('<meta itemprop="isAccessibleForFree" content="false">'+html)[0])
