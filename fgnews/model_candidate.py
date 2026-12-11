"""Frozen research-only topic inference and geographic prominence signals."""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from .topic_candidate import ml_document, t_rule
from .gazetteer import POOL

VERSION='topic-role-research-v1'

class FrozenTopic:
    def __init__(self,path,expected_sha256):
        p=Path(path)
        if p.stat().st_size>2_000_000:raise ValueError('model size limit')
        raw=p.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise ValueError('model digest mismatch')
        m=json.loads(raw)
        if m['version']!='tfidf-logistic-v1' or m['official'] is not False or m['classes']!=[0,1] or m['threshold']!=.5 or m['round_digits']!=3:raise ValueError('invalid model config')
        vocab=m['vocab'];n=len(vocab)
        if not 0<n<=20000 or any(not isinstance(k,str) or type(i) is not int for k,i in vocab.items()) or set(vocab.values())!=set(range(n)):raise ValueError('invalid vocabulary')
        if len(m['idf'])!=n or len(m['coef'])!=n or any(not math.isfinite(x) for x in m['idf']+m['coef']+[m['intercept']]) or any(x<=0 for x in m['idf']):raise ValueError('invalid coefficients')
        self.model=m;self.sha256=expected_sha256
    def probability(self,title,url,body):
        doc=ml_document(title,url,body)
        words=re.findall(r'(?u)\b\w\w+\b',doc.lower());counts=Counter(words+[' '.join(x) for x in zip(words,words[1:])]);m=self.model;v=m['vocab']
        vals={v[k]:(1+math.log(n))*m['idf'][v[k]] for k,n in counts.items() if k in v}
        norm=math.sqrt(sum(x*x for x in vals.values()));z=m['intercept']+sum(m['coef'][k]*x/norm for k,x in vals.items()) if norm else m['intercept']
        return 1/(1+math.exp(-z)) if z>=0 else math.exp(z)/(1+math.exp(z))

def role(title,body,geo,entity):
    """Adapt original prominence rule to current collision-aware gazetteer; not causal role."""
    if entity not in POOL:raise ValueError('ineligible entity')
    def unique(text):
        return [m['candidates'][0] for m in geo.recognize(text) if m['status']=='unconfirmed_mention' and not m['blocked'] and len(m['candidates'])==1]
    title_ids=set(unique(title));counts=Counter(unique(body));early=set(unique(body[:400]));n=counts[entity]
    top=counts.most_common(2);single=bool(top and top[0][0]==entity and (len(top)==1 or top[0][1]>top[1][1]))
    reason='named_in_title' if entity in title_ids else 'early_and_repeated' if n>=2 and entity in early else 'most_mentioned_entity' if single else 'no_prominence_signal'
    return dict(signal=reason!='no_prominence_signal',reason=reason,mentions=n)

def assess(title,url,body,entity,geo,model):
    if not isinstance(body,str) or not 500<=len(body)<=200000:raise ValueError('unusable extract')
    r=role(title,body,geo,entity);p=round(model.probability(title,url,body),3);rule=t_rule(title,url,body)['topic']=='yes'
    return dict(version=VERSION,official=False,state='insufficient_evidence',model_sha256=model.sha256,topic_probability=p,topic_rule=rule,role=r,joint_ml=p>=.5 and r['signal'],joint_rule=rule and r['signal'])
