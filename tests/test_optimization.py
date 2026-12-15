import unittest
from fgnews.optimization import plan, confusion


def r(i,host='example.com'):
    return dict(rid=str(i),url=f'https://{host}/{i}',slot='20261210120000',route='review')


class OptimizationTests(unittest.TestCase):
    def test_shared_record(self):
        a,b=r(1),r(2);q={('a','country:JA'):[a,b],('a','country:FR'):[b]}
        x=plan(q,1);self.assertEqual(x['selected'][0]['record'],b);self.assertEqual(x['entities_attempted'],2)
        self.assertEqual(x,plan(dict(reversed(list(q.items()))),1))
    def test_budget_host_and_no_credit(self):
        q={('a','country:JA'):[r(1)],('b','country:FR'):[r(2)]}
        self.assertEqual(len(plan(q,10,1)['selected']),1);self.assertEqual(plan(q,0)['selected'],[])
        self.assertFalse(plan(q,1)['official'])
    def test_us_guard(self):
        with self.assertRaises(ValueError):plan({('a','country:US'):[r(1)]},1)
    def test_abstention(self):
        c=confusion([(True,True),(True,None),(False,False),(False,True)])
        self.assertEqual(c['recall'],.5);self.assertEqual(c['precision'],.5);self.assertEqual(c['abstain_positive'],1)
