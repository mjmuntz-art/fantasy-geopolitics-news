"""Stage 3E bounded research retrieval routing and evidence diagnostics.
Transport injected by caller; no live HTTP, scoring or publisher text persistence.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit
from .gazetteer import Gazetteer, POOL, tokens
from .classification import classify, PATTERNS, EXCLUDE, STALE
from .legacy_bridge import acquire, engine

VERSION = 'verification-v1'


def aware(value):
    t = datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None or t.utcoffset() is None: raise ValueError('aware timestamp required')
    return t.astimezone(timezone.utc)


def candidates(index, start, end):
    """All eligible representatives per queued story/entity, not only the first URL."""
    report = index.review(start,end)
    if report['status'] != 'provisional': raise ValueError('incomplete index')
    wanted = {(x['story_id'],x['entity']) for x in report['items']}
    out = defaultdict(list)
    sql = 'SELECT s.id,m.slot,m.rid,m.url,m.decision FROM stories s JOIN members m ON m.story=s.id WHERE s.slot>=? AND s.slot<? AND m.slot<? ORDER BY m.slot,m.rid,m.url'
    for sid,slot,rid,url,raw in index.db.execute(sql,(start,end,end)):
        for d in json.loads(raw)['decisions']:
            key = (sid,d['entity'])
            if key in wanted and d['route'] in ('priority','review'):
                out[key].append(dict(slot=slot,rid=rid,url=url,route=d['route']))
    return dict(out)


def inspect(record, entity, source, geo):
    """Local evidence diagnostics; even a positive signal is not verification."""
    if not isinstance(source,dict):return dict(state='insufficient_evidence',reason='invalid_response')
    if source.get('status') != 'candidate_text_needs_review':
        return dict(state='insufficient_evidence',reason=source.get('status','unavailable'))
    body = source.get('body'); expected = source.get('sha256')
    if not isinstance(body,str) or not 500<=len(body)<=200000 or sha256(body.encode()).hexdigest()!=expected:
        return dict(state='insufficient_evidence',reason='invalid_extract')
    if source.get('record_id')!=record['rid'] or source.get('url')!=record['url']:
        return dict(state='insufficient_evidence',reason='source_mismatch')
    try: checked=aware(source['checked_at'])
    except (ValueError,TypeError,KeyError,AttributeError):return dict(state='insufficient_evidence',reason='invalid_retrieval_time')
    observed=acquire.stamp(record['slot'])
    if checked<observed:return dict(state='insufficient_evidence',reason='retrieved_before_observation')
    pub=set();bad=False
    fresh=source.get('freshness',{})
    evidence=fresh.get('evidence',[]) if isinstance(fresh,dict) else None
    if not isinstance(evidence,list) or len(evidence)>64:return dict(state='insufficient_evidence',reason='invalid_date_metadata')
    for e in evidence:
        if not isinstance(e,dict):bad=True;continue
        if e.get('kind')!='publication':continue
        try:pub.add(aware(e['value']))
        except (ValueError,TypeError,KeyError,AttributeError):bad=True
    freshness='unknown_or_conflicting'
    if len(pub)==1 and not bad:
        p=next(iter(pub))
        freshness='recent_publication_signal' if observed-timedelta(days=7)<=p<=observed+timedelta(minutes=15) else 'outside_observation_range'
    lead=' '.join(tokens(body[:1800])); topics=sorted(k for k,p in PATTERNS.items() if p.search(lead))
    mentions=geo.recognize(body[:12000],[entity]); count=sum(m['status']=='corroborated_mention' and entity in m['corroborated'] for m in mentions)
    # Test explicit role in individual sentences rather than prominence alone.
    role=False
    for sentence in re.split(r'(?<=[.!?])\s+|\n+',body[:12000])[:60]:
        if not sentence.strip():continue
        d=classify(dict(title=sentence,locs={entity:[1,0]},themes=[]),geo)
        role |= any(x['entity']==entity and x['status']=='provisional' for x in d['decisions'])
    conflict=bool(EXCLUDE.search(lead) or STALE.search(lead))
    signal=bool(topics and count and role and not conflict)
    return dict(state='insufficient_evidence',reason='content_needs_review',sha256=expected,checked_at=checked.isoformat(),freshness=freshness,topics=topics,mention_count=count,role_signal=signal,conflict=conflict)


def run(queue, fetch, *, budget, host_cap=4, per_pair=2, gazetteer=None):
    """Fetch callback gets a record and returns evidence. Budget counts calls, not HTTP.
    Balance across entities by served-pair count. Cache by record identity in this run.
    No retries of identical record, no bypass of restricted/failed retrieval.
    """
    if any(type(x) is not int or x<0 for x in (budget,host_cap,per_pair)) or not host_cap or not per_pair:raise ValueError('invalid limits')
    geo=gazetteer if gazetteer is not None else Gazetteer(); cache={}; hosts=Counter(); served=Counter(); attempts=[]; results=[]
    pending={}
    for (sid,e),records in queue.items():
        if e not in POOL:raise ValueError('ineligible entity')
        if not records:raise ValueError('missing representatives')
        unique={}
        for r in sorted(records,key=lambda x:(x['route']!='priority',x['slot'],x['rid'],x['url'])):
            if engine.canonical_url(r['url'])!=r['url'] or r['route'] not in ('priority','review'):raise ValueError('invalid candidate')
            unique.setdefault((r['rid'],r['url']),r)
        pending[sid,e]=list(unique.values())
    while pending:
        key=min(pending,key=lambda k:(served[k[1]],not any(r['route']=='priority' for r in pending[k]),k))
        sid,e=key; records=pending.pop(key); tried=[]; last=dict(state='insufficient_evidence',reason='budget_or_host_limit')
        # Prefer a different publisher for fallback.
        used=set()
        for _ in range(per_pair):
            opts=[r for r in records if (r['rid'],r['url']) not in tried and ((r['rid'],r['url']) in cache or (len(attempts)<budget and hosts[urlsplit(r['url']).hostname.removeprefix('www.')]<host_cap))]
            if not opts:break
            r=min(opts,key=lambda x:(urlsplit(x['url']).hostname in used,x['route']!='priority',x['slot'],x['rid'],x['url']))
            k=(r['rid'],r['url']);host=urlsplit(r['url']).hostname;used.add(host);tried.append(k)
            if k not in cache:
                hosts[host.removeprefix('www.')]+=1
                try:source=fetch(dict(r))
                except Exception:source={'status':'retrieval_error'}
                if not isinstance(source,dict):source={'status':'invalid_response'}
                cache[k]=source;attempts.append(dict(rid=r['rid'],url=r['url'],status=source.get('status','unknown')))
            last=inspect(r,e,cache[k],geo)
            if last.get('sha256'):break
        served[e]+=bool(tried)
        results.append(dict(story_id=sid,entity=e,attempted=bool(tried),tried=len(tried),**last))
    return dict(version=VERSION,official=False,budget=budget,attempts=attempts,results=results)
