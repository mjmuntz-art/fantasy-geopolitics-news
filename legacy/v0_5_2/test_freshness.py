import unittest
from datetime import date
from validation.freshness import assess
from validation.batch import plan
class Freshness(unittest.TestCase):
 def test_old_url(self):self.assertEqual(assess('','https://example.org/2020/06/19/story',date(2026,12,10))['status'],'old_url_hint_needs_review')
 def test_modified_not_publication(self):self.assertEqual(assess('<meta property="article:modified_time" content="2026-12-10T12:00:00Z">','https://example.org/story',date(2026,12,10))['status'],'publication_unknown')
 def test_old_published(self):self.assertEqual(assess('<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2020-06-19","dateModified":"2026-12-10"}</script>','https://example.org/story',date(2026,12,10))['status'],'older_publication_candidate')
 def test_conflict(self):self.assertEqual(assess('<meta property="article:published_time" content="2026-12-10"><script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2020-06-19"}</script>','https://example.org/story',date(2026,12,10))['status'],'conflicting_publication_dates')
 def test_recent_old_url_conflict(self):self.assertEqual(assess('<meta property="article:published_time" content="2026-12-10">','https://example.org/2020/06/19/story',date(2026,12,10))['status'],'old_url_recent_metadata_conflict')
 def test_plan(self):
  a=plan();self.assertGreaterEqual(len(a),200);self.assertEqual(len(a),len(dict(a)))
