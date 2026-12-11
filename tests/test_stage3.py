import unittest
from fgnews.screen import screen, POOL
from fgnews.stories import cluster, summarize


def row(title, tags, url='https://example.com/a', themes=('ELECTION',), rid='r'):
    return dict(title=title, locs={e:[1,0] for e in tags}, themes=list(themes), url=url, seen='2026-12-10T12:00:00+00:00', rid=rid)


class Stage3Tests(unittest.TestCase):
    def statuses(self, r):
        return {x['entity']:x['status'] for x in screen(r)['decisions']}
    def test_subject(self):
        self.assertEqual(self.statuses(row('Japan government proposes new election rules',['country:JA','state:US-IL'])),{'country:JA':'provisional','state:US-IL':'insufficient_evidence'})
    def test_host(self):
        self.assertEqual(self.statuses(row('Trade summit in France begins this week',['country:FR']))['country:FR'],'insufficient_evidence')
    def test_host_subject_and_stale(self):
        for title in ('France hosts international trade summit today','France government election results anniversary'):
            self.assertEqual(self.statuses(row(title,['country:FR']))['country:FR'],'insufficient_evidence')
    def test_disaster(self):
        self.assertEqual(self.statuses(row('Earthquake in Japan disrupts local services',['country:JA'],themes=('NATURAL_DISASTER',)))['country:JA'],'provisional')
    def test_routine(self):
        self.assertEqual(self.statuses(row('Japan NBA playoffs preview',['country:JA']))['country:JA'],'rejected')
    def test_optional_and_us(self):
        self.assertNotIn('country:US',POOL)
        with self.assertRaises(ValueError):screen(row('United States election results',['country:US']))
        self.assertEqual(self.statuses(row('District of Columbia government discusses White House policy',['district:US-DC']))['district:US-DC'],'insufficient_evidence')
    def test_title_only_and_ambiguous(self):
        self.assertEqual(self.statuses(row('Japan government proposes new rules',[]))['country:JA'],'insufficient_evidence')
        self.assertNotIn('provisional',self.statuses(row('Georgia election results announced',['country:GG','state:US-GA'])).values())
    def test_story_and_boundary(self):
        a=row('Japan government proposes new national election rules',['country:JA'])
        b={**a,'url':'https://else.example/b','rid':'s'}
        data=[('20261210120000',a),('20261210121500',b)]
        stories=cluster(data)
        self.assertEqual(stories,cluster(list(reversed(data))))
        self.assertEqual(len(stories),1)
        self.assertEqual(len(summarize(stories,'20261210120000','20261210121500')),1)
        self.assertEqual(summarize(stories,'20261210121500','20261210123000'),[])
    def test_different_headline_or_entity(self):
        a=row('Japan government proposes new national election rules',['country:JA'])
        b=row('Japan government rejects new national election rules',['country:JA'],'https://example.com/b')
        c=row(a['title'],['country:FR'],'https://example.com/c')
        self.assertEqual(len(cluster([('20261210120000',x) for x in (a,b,c)])),3)
    def test_horizon(self):
        a=row('Japan government proposes new national election rules',['country:JA'])
        self.assertEqual(len(cluster([('20261210120000',a),('20261213120000',a)])),2)

if __name__=='__main__':unittest.main()
