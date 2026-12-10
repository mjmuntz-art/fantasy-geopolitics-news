import hashlib
import unittest
from fgnews.schema import row_problem

class SchemaSafetyTests(unittest.TestCase):
    def test_semantic_validation(self):
        u='https://www.example.com/news'
        r=dict(v=1,rid='r',seen='2026-12-10T12:00:00+00:00',url=u,url_sha1=hashlib.sha1(u.encode()).hexdigest(),host='example.com',title='Example',themes=['ELECTION'],locs={'country:JA':[1,0]},us_ref=False)
        self.assertIsNone(row_problem(r))
        for change in ({'locs':{'country:US':[1,0]}},{'locs':{'unknown':[1,0]}},{'locs':{'country:JA':[True,0]}},{'locs':{'country:JA':[0,-2]}},{'themes':[[]]},{'v':True},{'seen':'2026-12-10'},{'url_sha1':'bad'},{'host':'other.example'}):
            self.assertIsNotNone(row_problem({**r,**change}))
