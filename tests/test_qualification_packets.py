"""Synthetic data only: full four-slot rehearsal and review mechanics."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import fg_fixtures as fx
from fgnews import qualification as q
from fgnews.qualification_packets import *
from fgnews.store import Store
from fgnews.slots import expected
from fgnews.model_candidate import FrozenTopic
from fgnews.reproduced_role import OriginalRole

A='20261210120000';B='20261210130000';SEED=b'R'*32;CUT='2026-12-10T14:00:00Z'
def fixture(root):
    store=Store(root/'state');store.set_epoch(A)
    slots=list(expected(A,B))
    for i,s in enumerate(slots):
        rows=[fx.gkg_row(1,f'https://example.com/policy-{i}',[fx.loc(1,'Japan','JA')],title='Japan government approves new national election rules today',seen=s),
              fx.gkg_row(2,f'https://example.org/state-{i}',[fx.loc(2,'Illinois','US','USIL')],title=f'Illinois government approves public budget plan number {i}',seen=s),
              fx.gkg_row(3,f'https://example.net/routine-{i}',[],themes='',title=f'Routine recipe tips number {i}',seen=s)]
        fx.make_verified(store,s,rows)
    model=dict(version='tfidf-logistic-v1',official=False,classes=[0,1],threshold=.5,round_digits=3,vocab={'government':0,'recipe':1},idf=[1.,1.],coef=[2.,-2.],intercept=0.)
    p=root/'model.json';p.write_text(json.dumps(model));m=FrozenTopic(p,hashlib.sha256(p.read_bytes()).hexdigest())
    p=root/'aliases.json';p.write_text(json.dumps(dict(version='original-role-aliases-v1',official=False,aliases=[['Japan','country:JA','name'],['Illinois','state:US-IL','name']])))
    r=OriginalRole(p,hashlib.sha256(p.read_bytes()).hexdigest())
    return store,m,r

def sources_for(f):
    sources={}
    for ref,r in f['records'].items():
        # First article in repeated Japan story missing, fallback available.
        if r['url'].endswith('policy-0') or r['url'].endswith('state-3'):continue
        body=('Japan government election legislation. ' if '/policy-' in r['url'] else 'Illinois government budget legislation. ' if '/state-' in r['url'] else 'Routine recipe and cooking tips. ')*25
        sources[ref]=dict(status='candidate_text_needs_review',record_id=r['rid'],url=r['url'],body=body,sha256=hashlib.sha256(body.encode()).hexdigest(),checked_at='2026-12-10T13:30:00Z',freshness={'evidence':[dict(kind='publication',value='2026-12-10T11:00:00Z')]})
        if r['url'].endswith('state-2'):sources[ref]['checked_at']='2026-12-10T15:00:00Z'
        if r['url'].endswith('routine-3'):sources[ref]['sha256']='0'*64
    return sources

def synthetic_labels(sample,frame):
    # Fixture truth only; simulated distinct reviewer IDs do not establish independence.
    truth={}
    for row in sample['rows']:
        if sample['kind']=='duplicate':
            v='yes' if all('/policy-' in frame['records'][r]['url'] for r in row['refs']) else 'no'
        else:
            url=frame['records'][row['refs'][0]]['url'];entity=row['entity']
            v='yes' if ('/policy-' in url and entity=='country:JA') or ('/state-' in url and entity=='state:US-IL') else 'no'
            if url.endswith('state-3'):v='unknown'
        truth[row['blind_id']]=dict(label=v,reason='synthetic fixture truth')
    second={k:dict(v) for k,v in truth.items()}
    k=sorted(truth)[0];second[k]['label']='unknown' if truth[k]['label']!='unknown' else 'no'
    return q.adjudicate(sample,dict(reviewer='fixture-r1',labels=truth),dict(reviewer='fixture-r2',labels=second),dict(reviewer='fixture-r3',labels={k:truth[k]}))

def run(root,model=None,original=None):
    store,m,r=fixture(root);m=model or m;r=original or r
    f=frame_from_store(store,A,B,Gazetteer(),SEED,synthetic=True)
    s=prepare(f,None,SEED,expected_frame_sha256=q.digest(f),expected_seed_sha256=q.seed_commitment(SEED))
    src=sources_for(f)
    p=predict(f,s,src,m,r,CUT,expected_sample_sha256=q.digest(s),expected_sources_sha256=q.digest(src))
    e=synthetic_labels(s['entity'],f);d=synthetic_labels(s['duplicate'],f)
    v=evaluate_packets(s,p,e,d,expected_predictions_sha256=q.digest(p),expected_entity_label_sha256=q.digest(e),expected_duplicate_label_sha256=q.digest(d))
    return store,f,s,src,p,e,d,v

class QualificationPacketTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
    def test_full_rehearsal(self):
        _,f,s,src,p,e,d,v=run(self.root)
        self.assertEqual(len(f['input_hashes']),4);self.assertEqual(len(f['records']),12)
        self.assertEqual(sum(s['duplicate']['populations'].values()),66)
        self.assertEqual(sum(s['entity']['populations'].values()),len(set(f['merged'].values()))*247)
        self.assertFalse(v['qualification_ready']);self.assertIsNone(v['production_top_k_coverage'])
        self.assertEqual(e['disagreements'],1);self.assertEqual(d['disagreements'],1)
        self.assertTrue(any(len(x['tried_refs'])>1 and x['chosen_ref'] for x in p['diagnostics'].values()))
        self.assertTrue(any(x['chosen_ref'] is None for x in p['diagnostics'].values()))
        for c in q.CANDIDATES:
            for row in s['entity']['rows']:
                if row['stratum'].endswith(':unqueued'):self.assertEqual(p['queue_gated']['predictions'][c][row['blind_id']],'abstain')
        print('SYNTHETIC_3F2 '+json.dumps(dict(slots=len(f['input_hashes']),articles=len(f['records']),clusters=len(set(f['merged'].values())),entity_sample=len(s['entity']['rows']),duplicate_sample=len(s['duplicate']['rows']),usable_associations=sum(x['chosen_ref'] is not None for x in p['diagnostics'].values()),unresolved_associations=sum(x['chosen_ref'] is None for x in p['diagnostics'].values()),fixture_disagreements=e['disagreements']+d['disagreements'],official=False),sort_keys=True))
    def test_incomplete_corrupt_and_geography(self):
        st,m,r=fixture(self.root);st.derived_path(A).write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'incomplete or corrupt'):frame_from_store(st,A,B,Gazetteer(),SEED,synthetic=True)
        with self.assertRaisesRegex(ValueError,'unfrozen discovery'):frame_from_store(st,A,B,Gazetteer(),SEED)
    def test_group_partition_and_input_tamper(self):
        _,f,s,src,p,e,d,v=run(self.root)
        with self.assertRaisesRegex(ValueError,'partition'):prepare(f,[dict(group_id='g',refs=[])],SEED,expected_frame_sha256=q.digest(f),expected_seed_sha256=q.seed_commitment(SEED))
        with self.assertRaisesRegex(ValueError,'frame or seed'):prepare(f,None,SEED,expected_frame_sha256='0'*64,expected_seed_sha256=q.seed_commitment(SEED))
        with self.assertRaisesRegex(ValueError,'seal mismatch'):evaluate_packets(s,p,e,d,expected_predictions_sha256='0'*64,expected_entity_label_sha256=q.digest(e),expected_duplicate_label_sha256=q.digest(d))
    def test_private_export_no_leak_or_overwrite(self):
        _,f,s,src,p,e,d,v=run(self.root)
        self.root.chmod(0o700)
        dest=self.root/'packets';h=write_private_packets(dest,f,s,p)
        for name,sha in h.items():
            path=dest/name;self.assertEqual(path.stat().st_mode&0o777,0o600);self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),sha)
        for kind in ('entity','duplicate'):
            obj=json.loads((dest/'reviewer'/f'{kind}.json').read_text())
            self.assertTrue(all(set(r)<= {'blind_id','entity','refs'} for r in obj['rows']))
            self.assertTrue(all(set(r)=={'url','title','seen','slot'} for r in obj['source_refs'].values()))
            self.assertNotIn('predictions',obj);self.assertNotIn('body',json.dumps(obj))
        with self.assertRaises(ValueError):write_private_packets(dest,f,s,p)
    def test_post_cutoff_and_corrupt_extract(self):
        _,f,s,src,p,e,d,v=run(self.root)
        forbidden={r for r,v in f['records'].items() if v['url'].endswith(('state-2','state-3','routine-3','policy-0'))}
        self.assertFalse(forbidden&{x['chosen_ref'] for x in p['diagnostics'].values()})
        self.assertTrue(any(x['queued'] and x['chosen_ref'] is None for x in p['diagnostics'].values()))

    def test_review_form_and_strict_import(self):
        _,f,s,src,p,e,d,v=run(self.root)
        packet=reviewer_packet(f,s['entity']);form=blank_review(packet);h=q.digest(packet)
        form['reviewer']='fixture-reader'
        with self.assertRaises(ValueError):import_review(packet,form,expected_packet_sha256=h)
        for row in form['rows']:
            row.update(availability='unknown',topic='unknown',role='unknown',publication='missing',novelty='unknown',identity='unknown',label='unknown',reason='not established')
        result=import_review(packet,form,expected_packet_sha256=h)
        self.assertEqual(len(result['review']['labels']),len(s['entity']['rows']))
        self.assertEqual(result['form_sha256'],q.digest(form))
        form['rows'][0]['label']='no'
        with self.assertRaisesRegex(ValueError,'usable cited'):import_review(packet,form,expected_packet_sha256=h)
        form['rows'][0]['label']='unknown';form['rows'].pop()
        with self.assertRaisesRegex(ValueError,'denominator'):import_review(packet,form,expected_packet_sha256=h)
    def test_duplicate_review_requires_both_refs(self):
        _,f,s,src,p,e,d,v=run(self.root)
        packet=reviewer_packet(f,s['duplicate']);form=blank_review(packet);form['reviewer']='fixture-reader'
        row=form['rows'][0];bid=row['blind_id'];refs=packet['rows'][0]['refs']
        form['rows']=[row];row.update(availability='usable',label='no',reason='synthetic',evidence_refs=refs[:1])
        with self.assertRaisesRegex(ValueError,'both sources'):import_review(packet,form,expected_packet_sha256=q.digest(packet),only_ids=[bid])
        row['evidence_refs']=refs
        self.assertEqual(import_review(packet,form,expected_packet_sha256=q.digest(packet),only_ids=[bid])['review']['labels'][bid]['label'],'no')
