"""Development-only retrieval planning and paired classifier comparison.
No networking, score writes, or use of labels in planning.
"""
from collections import Counter, defaultdict
from urllib.parse import urlsplit
from .gazetteer import POOL
from .legacy_bridge import engine


def plan(queue, budget, host_cap=4):
    """Select unique records by new entity coverage, then new pair coverage.
    Metadata-only planning; a covered pair is attempted, not verified.
    """
    if type(budget) is not int or budget<0 or type(host_cap) is not int or host_cap<1:
        raise ValueError('invalid limits')
    records={}; pairs=defaultdict(set); priorities=defaultdict(set)
    for pair, members in queue.items():
        if pair[1] not in POOL or not members:raise ValueError('invalid queue pair')
        for r in members:
            if engine.canonical_url(r['url'])!=r['url'] or r['route'] not in ('priority','review'):
                raise ValueError('invalid representative')
            k=(r['rid'],r['url']); old=records.setdefault(k,dict(r))
            if old['slot']!=r['slot']:raise ValueError('inconsistent record')
            pairs[k].add(pair)
            if r['route']=='priority':priorities[k].add(pair)
    hosts=Counter(); covered=set(); entities=set(); chosen=[]
    while len(chosen)<budget:
        eligible=[k for k in records if hosts[urlsplit(k[1]).hostname.removeprefix('www.')]<host_cap and pairs[k]-covered]
        if not eligible:break
        def rank(k):
            new=pairs[k]-covered
            return (-len({e for _,e in new}-entities),-len(new),-len(priorities[k]-covered),k)
        k=min(eligible,key=rank); r=records.pop(k); new=pairs[k]-covered
        covered.update(new);entities.update(e for _,e in new);hosts[urlsplit(k[1]).hostname.removeprefix('www.')]+=1
        chosen.append(dict(record=r,pairs=sorted(pairs[k])))
    return dict(official=False,selected=chosen,pairs_attempted=len(covered),entities_attempted=len(entities))


def confusion(rows):
    """Strict binary labeled comparison; None means abstention, not negative."""
    c=Counter(tp=0,fp=0,tn=0,fn=0,abstain_positive=0,abstain_negative=0)
    for truth,pred in rows:
        if type(truth) is not bool or (pred is not None and type(pred) is not bool):raise ValueError('invalid label')
        c['abstain_positive' if truth else 'abstain_negative']+=pred is None
        if pred is not None:c['tp' if truth and pred else 'fn' if truth else 'fp' if pred else 'tn']+=1
    return dict(c,precision=c['tp']/(c['tp']+c['fp']) if c['tp']+c['fp'] else None,
                recall=c['tp']/(c['tp']+c['fn']+c['abstain_positive']) if c['tp']+c['fn']+c['abstain_positive'] else None)
