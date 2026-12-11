"""Bounded, purposive Stage 4A.7 source pilot; never official or independent labels."""
from collections import Counter
from datetime import datetime,timezone
from hashlib import sha256
import math
import re
from .topic_candidate import ml_document,t_rule
from .model_candidate import role
from .gazetteer import Gazetteer,POOL
from .verification import inspect
from .publisher_transport import endpoint
from .legacy_bridge import acquire

VERSION='licensed-source-pilot-v1'

def feature_counts(title,url,body):
    w=re.findall(r'(?u)\b\w\w+\b',ml_document(title,url,body).lower())
    return dict(Counter(w+[' '.join(x) for x in zip(w,w[1:])]))

def infer_counts(model,counts):
    """Same TF-IDF/logistic calculation; actual fitted model stays private."""
    if not isinstance(counts,dict) or len(counts)>4096 or any(not isinstance(k,str) or len(k)>2048 or type(n) is not int or not 1<=n<=4096 for k,n in counts.items()):raise ValueError('invalid feature packet')
    m=model.model;v=m['vocab']
    vals={v[k]:(1+math.log(n))*m['idf'][v[k]] for k,n in counts.items() if k in v}
    norm=math.sqrt(sum(x*x for x in vals.values()))
    z=m['intercept']+sum(m['coef'][k]*x/norm for k,x in vals.items()) if norm else m['intercept']
    return 1/(1+math.exp(-z)) if z>=0 else math.exp(z)/(1+math.exp(z))

def evaluate(sample,fetch,geo,slot):
    """All selected records accounted for, including refusals; one callback per URL."""
    if not 1<=len(sample)<=6:raise ValueError('sample size')
    acquire.stamp(slot)
    ids=set();urls=set()
    for a in sample:
        endpoint(a['url'])
        if a['id'] in ids or a['url'] in urls or not a['entities'] or len(set(a['entities']))!=len(a['entities']) or not set(a['entities'])<=POOL.keys():raise ValueError('invalid sample')
        ids.add(a['id']);urls.add(a['url'])
    curated=Gazetteer();rows=[];features=[]
    for a in sample:
        record=dict(rid=a['id'],url=a['url'],slot=slot,route='review')
        s=fetch(record)
        if not isinstance(s,dict):s={'status':'invalid_response'}
        row=dict(id=a['id'],status=s.get('status','unknown'),strict_status=s.get('strict_extract_status','not_reached'),extract_chars=0,roles=[],freshness='unresolved',official=False)
        checks=[inspect(record,e,s,geo) for e in a['entities']]
        if all(c.get('sha256') and c['state']=='insufficient_evidence' for c in checks):
            body=s['body'];row.update(extract_chars=len(body),method=s.get('extraction_method','unknown'),freshness=checks[0]['publication_diagnostics']['status'],new_development='unresolved',topic_rule=t_rule(a['title'],a['url'],body)['topic']=='yes',extract_sha256=s['sha256'])
            for e,c in zip(a['entities'],checks):
                row['roles'].append(dict(entity=e,curated=role(a['title'],body,curated,e)['signal'],expanded=role(a['title'],body,geo,e)['signal'],strict_content=c['role_signal'],state='insufficient_evidence'))
            features.append(dict(id=a['id'],extract_sha256=s['sha256'],counts=feature_counts(a['title'],a['url'],body)))
        elif s.get('status')=='candidate_text_needs_review':
            row['status']='invalid_evidence'
        rows.append(row)
    return dict(version=VERSION,official=False,slot=slot,selection='purposive_manual_official_sources_not_GDELT',rows=rows),dict(version=VERSION,official=False,features=features)
