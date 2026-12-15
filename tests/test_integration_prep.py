import hashlib,json,tempfile,unittest
from pathlib import Path
from test_qualification_packets import run,fixture,sources_for,A,B,CUT,SEED
from fgnews.qualification_packets import frame_from_store,prepare
from fgnews.gazetteer import Gazetteer,POOL
from fgnews import qualification as q
from fgnews.budget_replay import replay
from fgnews.provisional_score import build,window_slots,OPTIONAL

def score_fixture():
    start='2027-01-06T06:00:00+00:00';end='2027-01-11T06:00:00+00:00'
    pool=sorted(set(POOL)-OPTIONAL);groups=['development-a','development-b']
    decisions=[dict(group=g,entity=e,label='yes' if (g,e) in {('development-a','country:JA'),('development-a','state:US-IL'),('development-b','country:CA')} else 'no',evidence_id='fixture-'+g) for g in groups for e in pool]
    slots={s:hashlib.sha256(s.encode()).hexdigest() for s in window_slots(start,end)[2]}
    return dict(start=start,end=end,pool=pool,groups=groups,decisions=decisions,verified_slots=slots,mode='synthetic',round_number=1)

def packet(x):return build(**x,expected_input_sha256=q.digest(x))

class IntegrationPrepTests(unittest.TestCase):
    def test_actual_budget_planner_and_verifier(self):
        with tempfile.TemporaryDirectory() as t:
            st,m,o=fixture(Path(t));geo=Gazetteer()
            f=frame_from_store(st,A,B,geo,SEED,synthetic=True)
            s=prepare(f,None,SEED,expected_frame_sha256=q.digest(f),expected_seed_sha256=q.seed_commitment(SEED));src=sources_for(f)
            def go(b,h):return replay(f,s,src,m,o,geo,CUT,budget=b,host_cap=h,expected_sample_sha256=q.digest(s),expected_sources_sha256=q.digest(src))
            zero=go(0,1);self.assertEqual(zero['callback_attempts'],0);self.assertEqual(zero['sampled_usable'],0)
            out=go(4,2);self.assertLessEqual(out['callback_attempts'],4);self.assertLessEqual(out['max_host_attempts'],2)
            self.assertEqual(out['queue_pairs'],sum(out['reason_counts'].values()))
            self.assertEqual(out['sampled_pairs'],len(s['entity']['rows']));self.assertFalse(out['official'])
            self.assertTrue(all(v=='abstain' for p in zero['prediction']['predictions'].values() for v in p.values()))
            self.assertGreater(out['sampled_usable'],0)
            print('BUDGET_3F3 '+json.dumps({k:v for k,v in out.items() if k not in ('prediction','sample_sha256','sources_sha256')},sort_keys=True))
    def test_synthetic_round_packet(self):
        x=score_fixture();p=packet(x);self.assertEqual(p['expected_slots'],480);self.assertTrue(p['settlement_allowed'])
        self.assertEqual(len(p['rows']),244);self.assertEqual(sum(r['points'] for r in p['rows'].values()),3)
        print('A1_A2_SYNTHETIC_PACKET '+json.dumps(dict(sha256=q.digest(p),input_sha256=p['input_sha256'],entities=len(p['rows']),points=3),sort_keys=True))
    def test_incomplete_and_unknown_never_zero(self):
        x=score_fixture();x['verified_slots'].pop(next(iter(x['verified_slots'])));p=packet(x)
        self.assertFalse(p['complete']);self.assertTrue(all(r['points'] is None for r in p['rows'].values()))
        x=score_fixture();x['decisions'].pop();p=packet(x);self.assertFalse(p['settlement_allowed'])
        self.assertEqual(sum(r['unresolved'] for r in p['rows'].values()),1)
        x=score_fixture();x['decisions'][0]['label']='unknown';self.assertFalse(packet(x)['complete'])
    def test_diagnostic_and_invalid(self):
        x=score_fixture();x['mode']='diagnostic';self.assertFalse(packet(x)['settlement_allowed'])
        x=score_fixture();x['decisions'][1]=dict(x['decisions'][0])
        with self.assertRaisesRegex(ValueError,'duplicate'):packet(x)
        x=score_fixture();x['pool'].append('country:US')
        with self.assertRaises(ValueError):packet(x)
        x=score_fixture()
        with self.assertRaises(ValueError):build(**x,expected_input_sha256='0'*64)
