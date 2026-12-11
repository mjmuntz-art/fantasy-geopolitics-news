import unittest
from datetime import datetime,timezone
from fgnews.publisher_extract import extract
from fgnews.publisher_transport import Refused
from fgnews.publication import publication

P=['The regional government announced a new public transportation plan and published details of the funding allocation. Officials described how the plan would improve accessibility for residents in underserved communities.',
   'The council voted on the proposed budget after receiving testimony from residents and regional agencies. Local leaders said implementation would begin following a formal review of the approved legislation.',
   'The public agency will publish implementation reports and hold another hearing before construction begins. Community representatives asked for clear oversight and a transparent process for allocating public funds.']
DATE='<meta property="article:published_time" content="2026-12-10T11:00:00Z">'
def page(content,date=DATE):return ('<html>'+date+content+'</html>').encode()
def paras():return ''.join('<p>'+p+'</p>' for p in P)
NOW=datetime(2026,12,10,12,tzinfo=timezone.utc)
URL='https://example.com/news/story'
def ev(kind,v):return {'kind':kind,'value':v}

class AdaptiveTests(unittest.TestCase):
    def test_main_fallback(self):
        html=page('<main>'+paras()+'</main>')
        with self.assertRaises(Refused):extract(html,adaptive=False)
        e=extract(html);self.assertEqual(e['extraction_method'],'main_paragraphs');self.assertEqual(e['paragraph_count'],3)
    def test_semantic_body(self):
        e=extract(page('<div itemprop="articleBody">'+paras()+'</div>'))
        self.assertEqual(e['extraction_method'],'semantic_body')
    def test_article_preferred(self):
        e=extract(page('<main><article>'+paras()+'</article></main>'))
        self.assertEqual(e['extraction_method'],'article_paragraphs')
    def test_no_metadata_fallback(self):
        with self.assertRaises(Refused):extract(page('<main>'+paras()+'</main>',''))
    def test_duplicate_noise_and_hidden(self):
        html=page('<main><article>'+paras()+'<p>'+P[0]+'</p><aside><p>SECRET NOISE</p></aside><div hidden><p>SECRET HIDDEN</p></div></article></main>')
        e=extract(html);self.assertEqual(e['duplicate_paragraphs_removed'],1);self.assertNotIn('SECRET',e['body'])
    def test_gate_blocks_fallback(self):
        for gate in ('<div class="paywall"><p>Blocked</p></div>','<script type="application/ld+json">{"@type":"NewsArticle","hasPart":{"isAccessibleForFree":false}}</script>'):
            with self.assertRaisesRegex(Refused,'access_gate_signal'):extract(page('<main>'+paras()+gate+'</main>'))
    def test_ambiguous_articles(self):
        with self.assertRaisesRegex(Refused,'ambiguous_content_regions'):
            extract(page('<article>'+paras()+'</article><article>'+paras().replace('regional','national')+'</article>'))
    def test_modified_and_naive(self):
        self.assertEqual(publication([ev('modified','2026-12-10T11:00:00Z')],URL,NOW,NOW)['status'],'modified_only')
        self.assertEqual(publication([ev('publication','2026-12-10')],URL,NOW,NOW)['status'],'date_only_or_naive_needs_timezone')
    def test_stale_future_and_conflict(self):
        for value,status in [('2024-06-05T10:00:00Z','older_publication_signal'),('2026-12-11T00:00:00Z','future_publication_signal')]:
            self.assertEqual(publication([ev('publication',value)],URL,NOW,NOW)['status'],status)
        e=[ev('publication','2026-12-10T11:00:00Z'),ev('publication','2026-12-10T10:00:00Z')]
        self.assertEqual(publication(e,URL,NOW,NOW)['status'],'conflicting_or_invalid_publication')
    def test_recent_not_new(self):
        e=[ev('publication','2026-12-10T11:00:00Z')]
        x=publication(e,URL,NOW,NOW);self.assertEqual(x['status'],'recent_publication_signal');self.assertEqual(x['new_development'],'unresolved')
        self.assertEqual(publication(e,'https://example.com/2024/06/05/story',NOW,NOW)['status'],'old_url_recent_metadata_conflict')

    def test_named_main_body(self):
        e=extract(page('<main><div class="field--name-body">'+paras()+'</div></main>'))
        self.assertEqual(e['extraction_method'],'named_body_in_main')
    def test_equivalent_aware_and_modified_conflict(self):
        e=[ev('publication','2026-12-10T11:00:00Z'),ev('publication','2026-12-10T06:00:00-05:00')]
        self.assertEqual(publication(e,URL,NOW,NOW)['publication_instants'],1)
        self.assertEqual(publication(e,URL,NOW,NOW)['status'],'recent_publication_signal')
        e.append(ev('modified','2026-12-10T10:00:00Z'))
        self.assertEqual(publication(e,URL,NOW,NOW)['status'],'publication_modification_conflict')
