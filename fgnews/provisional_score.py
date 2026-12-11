"""Proposed one-reviewed-development-per-entity prototype contract.
Only complete synthetic packets may cross the existing A2 settlement gate.
"""
from datetime import timedelta
from .qualification import digest,require_id,HASH
from .gazetteer import POOL
from .verification import aware

VERSION='provisional-score-v1'
MODEL='reviewed-development-count-v1'
OPTIONAL={'other:TW','district:US-DC','territory:PR'}

def window_slots(start,end):
    a,b=aware(start),aware(end)
    if a>=b or b-a>timedelta(days=6) or any(x.second or x.microsecond or x.minute%15 for x in (a,b)):raise ValueError('invalid window')
    return a,b,[(a+timedelta(minutes=15*i)).strftime('%Y%m%d%H%M%S') for i in range(int((b-a).total_seconds())//900)]

def build(start,end,pool,groups,decisions,verified_slots,*,mode,round_number,expected_input_sha256):
    """Explicit supplied frame and decisions, not automated official event classification.
    Missing group/entity decisions remain unresolved. A manifest receipt is not proof
    that the story frame covers all news. Real packets never authorize settlement.
    """
    if mode not in ('synthetic','diagnostic') or type(round_number) is not int or round_number<1:raise ValueError('invalid mode or round')
    if not isinstance(pool,list) or len(pool)!=len(set(pool)) or not set(pool)<=POOL.keys() or not set(POOL)-OPTIONAL<=set(pool):raise ValueError('invalid pool')
    if not isinstance(groups,list) or len(groups)>8000 or len(set(groups))!=len(groups):raise ValueError('invalid story frame')
    for g in groups:require_id(g)
    if not isinstance(decisions,list) or len(decisions)>len(groups)*len(pool):raise ValueError('invalid decision count')
    a,b,slots=window_slots(start,end)
    if not isinstance(verified_slots,dict) or not set(verified_slots)<=set(slots) or any(not isinstance(h,str) or not HASH.fullmatch(h) for h in verified_slots.values()):raise ValueError('invalid coverage receipts')
    obj=dict(start=a.isoformat(),end=b.isoformat(),pool=sorted(pool),groups=sorted(groups),decisions=decisions,verified_slots=verified_slots,mode=mode,round_number=round_number)
    if digest(obj)!=expected_input_sha256:raise ValueError('input digest mismatch')
    seen=set();allowed=set(pool);gset=set(groups)
    rows={e:dict(accepted=0,rejected=0,unresolved=len(groups),points=None) for e in pool}
    for d in decisions:
        if set(d)!={'group','entity','label','evidence_id'} or d['group'] not in gset or d['entity'] not in allowed or d['label'] not in ('yes','no','unknown'):raise ValueError('invalid decision')
        k=(d['group'],d['entity'])
        if k in seen:raise ValueError('duplicate development/entity decision')
        seen.add(k);require_id(d['evidence_id'])
        r=rows[d['entity']]
        if d['label']!='unknown':
            r['unresolved']-=1;r['accepted' if d['label']=='yes' else 'rejected']+=1
    archive_complete=len(verified_slots)==len(slots)
    # In a diagnostic frame, zero groups is not evidence that nothing happened.
    complete=archive_complete and (mode=='synthetic' or bool(groups)) and all(not r['unresolved'] for r in rows.values())
    for r in rows.values():
        r['points']=r['accepted'] if complete else None
    return dict(version=VERSION,official=False,model=MODEL,provenance=mode,round=round_number,start=a.isoformat(),end_exclusive=b.isoformat(),
                frame_scope='supplied_development_frame',story_count=len(groups),expected_slots=len(slots),verified_slots=len(verified_slots),
                archive_complete=archive_complete,complete=complete,settlement_allowed=complete and mode=='synthetic',
                input_sha256=expected_input_sha256,rows=rows)
