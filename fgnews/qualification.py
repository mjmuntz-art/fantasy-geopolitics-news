"""Prospective qualification preparation, offline only. No scoring or network."""
import hashlib
import hmac
import heapq
import json
import math
import re
from collections import Counter, defaultdict
from bisect import bisect_right
from .gazetteer import POOL, US

VERSION='qualification-preparation-v1'
QUOTAS={'country:queued':70,'country:unqueued':40,'state:queued':70,'state:unqueued':40,'optional:queued':10,'optional:unqueued':10}
DUP_QUOTAS={'merge':60,'linked':30,'other':30}
CANDIDATES=('primary-original-role-ml-v1','conventional-topic-original-role','statistical-topic-curated-role')
MAX_GROUPS=8000
MAX_ARTICLES=8000
ID=re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
HASH=re.compile(r'[0-9a-f]{64}\Z')

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def require_id(x):
    if not isinstance(x,str) or not ID.fullmatch(x):raise ValueError('invalid opaque ID')
    return x

def seed_commitment(seed):
    if not isinstance(seed,bytes) or len(seed)!=32:raise ValueError('32-byte secret seed required')
    return hashlib.sha256(seed).hexdigest()

def key(seed,domain,parts):
    payload=json.dumps([VERSION,domain,*parts],separators=(',',':'),ensure_ascii=True).encode()
    return hmac.new(seed,payload,hashlib.sha256).hexdigest()

def group_kind(e):
    return 'country' if e.startswith('country:') else 'state' if e.startswith('state:') else 'optional'

def validate_frame(groups,eligible):
    if not isinstance(groups,list) or not 1<=len(groups)<=MAX_GROUPS:raise ValueError('frame size')
    if not isinstance(eligible,list) or len(eligible)!=len(set(eligible)) or not set(eligible)<=POOL.keys() or US in eligible or not eligible:raise ValueError('invalid eligible pool')
    if not {e for e in POOL if e.startswith(('country:','state:'))}<=set(eligible):raise ValueError('base entity missing')
    known=set();refs=set();out=[]
    for g in groups:
        if set(g)!={'group_id','refs','queued_entities'}:raise ValueError('unexpected frame fields')
        gid=require_id(g['group_id']);r=g['refs'];q=g['queued_entities']
        if gid in known or not isinstance(r,list) or not 1<=len(r)<=MAX_ARTICLES or len(set(r))!=len(r) or not isinstance(q,list) or len(q)!=len(set(q)) or not set(q)<=set(eligible):raise ValueError('invalid group')
        for ref in r:
            require_id(ref)
            if ref in refs:raise ValueError('article belongs to multiple groups')
            refs.add(ref)
        known.add(gid);out.append(dict(group_id=gid,refs=list(r),queued_entities=sorted(q)))
    if len(refs)>MAX_ARTICLES:raise ValueError('too many articles')
    return sorted(out,key=lambda g:g['group_id'])

def _retain(heaps,counts,stratum,rank,row,limit):
    counts[stratum]+=1
    h=heaps[stratum];item=(-int(rank,16),rank,row)
    if len(h)<limit:heapq.heappush(h,item)
    elif item[0]>h[0][0]:heapq.heapreplace(h,item)

def _finish(heaps,counts):
    rows=[]
    for s,h in sorted(heaps.items()):
        n=len(h);N=counts[s]
        for _,rank,row in sorted(h,key=lambda x:x[1]):
            rows.append(dict(row,stratum=s,population=N,sample_n=n))
    if len({r['blind_id'] for r in rows})!=len(rows):raise ValueError('blind ID collision')
    return sorted(rows,key=lambda x:x['blind_id'])

def sample_pairs(groups,eligible,seed,*,expected_frame_sha256,expected_seed_sha256):
    """Frame must be custodian-supplied independently grouped developments.
    Queued status is frozen discovery metadata, not a gold label. All group x entity
    pairs are eligible for sampling, including unqueued. No replacements/top-ups.
    """
    if seed_commitment(seed)!=expected_seed_sha256:raise ValueError('seed mismatch')
    groups=validate_frame(groups,eligible);eligible=sorted(eligible)
    frame=dict(groups=groups,eligible=eligible)
    if digest(frame)!=expected_frame_sha256:raise ValueError('frame mismatch')
    heaps={s:[] for s in QUOTAS};counts=Counter({s:0 for s in QUOTAS})
    for g in groups:
        queued=set(g['queued_entities'])
        for e in eligible:
            s=group_kind(e)+(':'+('queued' if e in queued else 'unqueued'))
            parts=[g['group_id'],e];rank=key(seed,'sample',parts)
            row=dict(blind_id=key(seed,'blind',parts),group_id=g['group_id'],entity=e,refs=g['refs'])
            _retain(heaps,counts,s,rank,row,QUOTAS[s])
    rows=_finish(heaps,counts)
    return dict(version=VERSION,kind='entity',official=False,frame_sha256=expected_frame_sha256,seed_sha256=expected_seed_sha256,populations=dict(counts),rows=rows)

def sample_duplicates(articles,merged,linked,seed,*,expected_frame_sha256,expected_seed_sha256):
    """Sample all unordered article pairs: predicted merge / review link / remaining.
    merged is mapping article -> frozen predicted cluster. linked is explicit
    article pair list derived from frozen review links by custodian. No gold here.
    """
    if seed_commitment(seed)!=expected_seed_sha256:raise ValueError('seed mismatch')
    if not isinstance(articles,list) or not 2<=len(articles)<=MAX_ARTICLES or len(set(articles))!=len(articles) or set(merged)!=set(articles):raise ValueError('invalid duplicate frame')
    articles=sorted(require_id(a) for a in articles)
    for c in merged.values():require_id(c)
    links=set()
    if len(linked)>100000:raise ValueError('too many links')
    for p in linked:
        if len(p)!=2 or p[0]==p[1] or not set(p)<=merged.keys():raise ValueError('invalid link')
        links.add(tuple(sorted(p)))
    if len(links)!=len(linked):raise ValueError('duplicate link')
    if digest(dict(articles=articles,merged=merged,linked=sorted(links)))!=expected_frame_sha256:raise ValueError('frame mismatch')
    # Exact ordinal sampling without materializing the O(n^2) pair universe.
    # Each unordered pair belongs to one row i and exactly one of three strata.
    positions={a:i for i,a in enumerate(articles)};by_cluster=defaultdict(list)
    for i,a in enumerate(articles):by_cluster[merged[a]].append(i)
    neighbors=defaultdict(list)
    for a,b in links:
        i,j=positions[a],positions[b]
        if merged[a]!=merged[b]:neighbors[i].append(j)
    for v in neighbors.values():v.sort()
    prefix={s:[0] for s in DUP_QUOTAS};N=len(articles)
    for i,a in enumerate(articles):
        g=by_cluster[merged[a]];m=len(g)-bisect_right(g,i);l=len(neighbors[i])
        for s,n in [('merge',m),('linked',l),('other',N-i-1-m-l)]:
            prefix[s].append(prefix[s][-1]+n)
    counts={s:p[-1] for s,p in prefix.items()};rows=[]
    for s,limit in DUP_QUOTAS.items():
        total=counts[s];n=min(total,limit)
        for ordinal in _sample_ordinals(seed,s,total,n):
            i=bisect_right(prefix[s],ordinal)-1;k=ordinal-prefix[s][i]
            g=by_cluster[merged[articles[i]]];offset=bisect_right(g,i);linked_j=neighbors[i]
            if s=='merge':j=g[offset+k]
            elif s=='linked':j=linked_j[k]
            else:
                # kth allowed j; cumulative count excludes merge and linked indices.
                left=i+1;right=N-1
                while left<right:
                    mid=(left+right)//2
                    available=mid-i-(bisect_right(g,mid)-offset)-bisect_right(linked_j,mid)
                    if available>=k+1:right=mid
                    else:left=mid+1
                j=left
            refs=[articles[i],articles[j]]
            rows.append(dict(blind_id=key(seed,'duplicate-blind',refs),refs=refs,stratum=s,population=total,sample_n=n))
    if len({r['blind_id'] for r in rows})!=len(rows):raise ValueError('duplicate blind ID collision')
    return dict(version=VERSION,kind='duplicate',official=False,frame_sha256=expected_frame_sha256,seed_sha256=expected_seed_sha256,populations=counts,rows=sorted(rows,key=lambda x:x['blind_id']))

def _sample_ordinals(seed,stratum,N,n):
    """Uniform distinct ordinals under pseudorandom HMAC; rejection removes modulo bias."""
    if n==N:return list(range(N))
    selected=set();counter=0;cutoff=(1<<256)-((1<<256)%N)
    while len(selected)<n:
        x=int(key(seed,'duplicate-ordinal',[stratum,counter]),16);counter+=1
        if x<cutoff:selected.add(x%N)
    return sorted(selected)

def blind_rows(sample):
    """No candidate name, score, queue/stratum, weight or group identifier."""
    return [{k:r[k] for k in ('blind_id','entity','refs') if k in r} for r in sample['rows']]

def _ids(sample):
    if sample.get('version')!=VERSION or sample.get('official') is not False or sample.get('kind') not in ('entity','duplicate'):raise ValueError('invalid sample')
    quotas=QUOTAS if sample['kind']=='entity' else DUP_QUOTAS
    pop=sample['populations']
    if set(pop)!=set(quotas) or any(type(n) is not int or n<0 for n in pop.values()):raise ValueError('invalid populations')
    ids=set();counts=Counter()
    for r in sample['rows']:
        bid=r['blind_id'];s=r['stratum']
        if not HASH.fullmatch(bid) or bid in ids or s not in quotas or r['population']!=pop[s] or r['sample_n']!=min(pop[s],quotas[s]):raise ValueError('invalid sample row')
        ids.add(bid);counts[s]+=1
    if any(counts[s]!=min(N,quotas[s]) for s,N in pop.items()):raise ValueError('incomplete sample')
    return ids

def seal_predictions(sample,predictions):
    ids=_ids(sample);names=CANDIDATES if sample['kind']=='entity' else ('frozen-story-index',)
    if set(predictions)!=set(names):raise ValueError('candidate mismatch')
    for name,rows in predictions.items():
        if set(rows)!=ids or any(v not in ('yes','no','abstain') for v in rows.values()):raise ValueError('incomplete predictions')
    payload=dict(version=VERSION,official=False,sample_sha256=digest(sample),predictions=predictions)
    return dict(payload,sha256=digest(payload))

def adjudicate(sample,first,second,third):
    """Identifiers alone do not prove independence; external custodian verifies people.
    Each reviewer submits exact complete IDs. Third review covers disagreements only.
    Unknowns remain explicit. No candidate predictions are inputs.
    """
    ids=_ids(sample)
    def verify(x,wanted):
        if set(x)!={'reviewer','labels'}:raise ValueError('review packet shape')
        require_id(x['reviewer'])
        if set(x['labels'])!=wanted:raise ValueError('label denominator mismatch')
        for v in x['labels'].values():
            if set(v)!={'label','reason'} or v['label'] not in ('yes','no','unknown') or not isinstance(v['reason'],str) or not 1<=len(v['reason'])<=2000:raise ValueError('invalid review')
    verify(first,ids);verify(second,ids)
    diff={i for i in ids if first['labels'][i]['label']!=second['labels'][i]['label']}
    verify(third,diff)
    if len({first['reviewer'],second['reviewer'],third['reviewer']})!=3:raise ValueError('reviewer separation required')
    labels={i:(third['labels'][i] if i in diff else first['labels'][i])['label'] for i in ids}
    return dict(version=VERSION,official=False,sample_sha256=digest(sample),review_sha256=[digest(first),digest(second),digest(third)],disagreements=len(diff),labels=labels)

def ratio(a,b):
    return a/(a+b) if a+b else None

def evaluate(sample,seal,labels,*,expected_prediction_sha256,expected_label_sha256):
    """Finite-frame stratified estimates and conservative simultaneous bounds.
    Unknown truth is partially identified; positive abstentions are misses.
    Hoeffding + union bound (6 event totals x nonempty strata), exact for censuses.
    Does not infer future news, verify external custody, or authorize scoring.
    """
    ids=_ids(sample)
    payload={k:v for k,v in seal.items() if k!='sha256'}
    if digest(payload)!=expected_prediction_sha256 or seal.get('sha256')!=expected_prediction_sha256 or digest(labels)!=expected_label_sha256:raise ValueError('seal mismatch')
    if payload!= {k:v for k,v in seal_predictions(sample,payload['predictions']).items() if k!='sha256'} or labels.get('sample_sha256')!=digest(sample) or labels.get('official') is not False or set(labels['labels'])!=ids or any(v not in ('yes','no','unknown') for v in labels['labels'].values()):raise ValueError('invalid joined records')
    out={};strata=[s for s,N in sample['populations'].items() if N]
    for name,preds in payload['predictions'].items():
        cells=Counter();weighted=Counter();per={s:Counter() for s in strata};by_kind={}
        for r in sample['rows']:
            i=r['blind_id'];p=preds[i];t=labels['labels'][i]
            cell=('uy' if p=='yes' else 'un') if t=='unknown' else ('tp' if p=='yes' else 'fn') if t=='yes' else ('fp' if p=='yes' else 'tn')
            cells[cell]+=1;w=r['population']/r['sample_n'];weighted[cell]+=w;per[r['stratum']][cell]+=1
            if p=='abstain':cells['abstain']+=1
            if sample['kind']=='entity':
                k=group_kind(r['entity']);z=by_kind.setdefault(k,Counter());z[cell]+=1
        # Conservative confidence bounds on finite-population event totals.
        events={'tp':('tp',),'badp':('fp','uy'),'badr':('fn','un'),'possible_tp':('tp','uy'),'fp':('fp',),'fn':('fn',)}
        lo=Counter();hi=Counter()
        for s,z in per.items():
            N=sample['populations'][s];n=sum(z.values())
            eps=0 if n==N else math.sqrt(math.log(2*len(events)*len(strata)/.05)/(2*n))
            for event,keys in events.items():
                x=sum(z[k] for k in keys)/n
                lo[event]+=N*max(0,x-eps);hi[event]+=N*min(1,x+eps)
        w=weighted
        out[name]=dict(counts=dict(cells),weighted_cells=dict(weighted),stratum_cells={s:dict(z) for s,z in per.items()},entity_kind_cells={k:dict(z) for k,z in by_kind.items()},
            known_precision=ratio(w['tp'],w['fp']),known_recall=ratio(w['tp'],w['fn']),
            unknown_precision_bounds=[ratio(w['tp'],w['fp']+w['uy']),ratio(w['tp']+w['uy'],w['fp'])],
            unknown_recall_bounds=[ratio(w['tp'],w['fn']+w['un']),ratio(w['tp']+w['uy'],w['fn'])],
            conservative_95_precision=[ratio(lo['tp'],hi['badp']),ratio(hi['possible_tp'],lo['fp'])],
            conservative_95_recall=[ratio(lo['tp'],hi['badr']),ratio(hi['possible_tp'],lo['fn'])],
            resolved=sum(cells[k] for k in ('tp','fp','tn','fn')),total=len(ids))
    return dict(version=VERSION,official=False,qualification_ready=False,scope='sealed_finite_frame_only',results=out)
