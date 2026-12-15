"""Frozen original E-RULE mention prominence, using a verified alias snapshot.
GeoNames CC BY 4.0; geonamescache MIT. Research only; no scoring.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from .gazetteer import POOL, US

ALIAS_SHA256='55d13ec95a93b96207591807400954f681b45279c67b0b010b764b233e30d1dd'
MODEL_SHA256='7b9d3b76e1900eeca607b252d20db5011dde7e64be48c363d5ee97a68d8b9660'
GEORGIA_STATE_CUES = re.compile(r'\b(Atlanta|Savannah|Augusta|Ga\.|Georgia (?:governor|lawmakers|legislature|Senate|House|voters|Republicans|Democrats)|Kemp|Raffensperger)\b')
GEORGIA_COUNTRY_CUES = re.compile(r"\b(Tbilisi|Georgian Dream|Georgian government|Georgia's parliament|Kobakhidze|Kavelashvili)\b")
WA_STATE_CUES = re.compile(r'\b(Washington state|Washington State|Seattle|Olympia|Spokane|Tacoma)\b')

class OriginalRole:
    def __init__(self,path,expected_sha256=ALIAS_SHA256):
        p=Path(path)
        if p.stat().st_size>128*1024:raise ValueError('alias snapshot too large')
        raw=p.read_bytes()
        if sha256(raw).hexdigest()!=expected_sha256:raise ValueError('alias snapshot digest mismatch')
        m=json.loads(raw)
        if m['version']!='original-role-aliases-v1' or m['official'] is not False:raise ValueError('alias schema')
        al=m['aliases']
        if not 0<len(al)<=2000 or any(len(a)!=3 or not isinstance(a[0],str) or not 0<len(a[0])<=200 or a[1] not in POOL and a[1]!=US or a[2] not in ('name','demonym','capital','city','subnational','reference') for a in al):raise ValueError('invalid aliases')
        if len({a[0] for a in al})!=len(al):raise ValueError('duplicate aliases')
        self.lookup={a[0]:a for a in sorted(al,key=lambda a:-len(a[0]))}
        self.pattern=re.compile(r'(?<![\w.])('+'|'.join(re.escape(a) for a in self.lookup)+r")(?:'s|’s)?(?![\w])")
        self.sha256=expected_sha256
    def mentions(self,text):
        text=(text or '').replace('’',"'").replace('\u00a0',' ')
        found=[]
        for m in self.pattern.finditer(text):
            a,e,k=self.lookup[m.group(1)];found.append(dict(entity=e,alias=a,kind=k,offset=m.start()))
        for m in re.finditer(r'\bGeorgia\b',text):
            if GEORGIA_COUNTRY_CUES.search(text) and not GEORGIA_STATE_CUES.search(text):e='country:GG'
            elif GEORGIA_STATE_CUES.search(text) and not GEORGIA_COUNTRY_CUES.search(text):e='state:US-GA'
            else:continue
            found.append(dict(entity=e,alias='Georgia',kind='name_disambiguated',offset=m.start()))
        if WA_STATE_CUES.search(text):
            for m in re.finditer(r'\bWashington\b(?!,? D\.C\.)',text):found.append(dict(entity='state:US-WA',alias='Washington',kind='name_disambiguated',offset=m.start()))
        return sorted(found,key=lambda x:x['offset'])
    def features(self,title,body):
        tm=self.mentions(title);bm=self.mentions(body)
        counts=Counter(m['entity'] for m in bm if m['entity'] in POOL);title_ents={m['entity'] for m in tm if m['entity'] in POOL}
        top=counts.most_common(2);single=top[0][0] if top and (len(top)==1 or top[0][1]>top[1][1]) else None
        out={}
        for e in set(counts)|title_ents:
            offs=[m['offset'] for m in bm if m['entity']==e]
            out[e]=dict(in_title=e in title_ents,mentions=counts.get(e,0),first_offset=min(offs) if offs else None,share=round(counts.get(e,0)/max(1,sum(counts.values())),3),single_top=e==single,aliases=sorted({m['alias'] for m in bm+tm if m['entity']==e})[:6])
        return out
    def role(self,title,body,entity):
        if entity not in POOL:raise ValueError('ineligible entity')
        f=self.features(title,body).get(entity)
        reason='not_mentioned' if not f else 'named_in_title' if f['in_title'] else 'early_and_repeated' if f['first_offset'] is not None and f['first_offset']<400 and f['mentions']>=2 else 'most_mentioned_entity' if f['single_top'] else 'incidental_or_minor_mention'
        return dict(signal=reason in ('named_in_title','early_and_repeated','most_mentioned_entity'),reason=reason,features=f)
    def assess(self,title,url,body,entity,model):
        if self.sha256!=ALIAS_SHA256 or model.sha256!=MODEL_SHA256:raise ValueError('unfrozen candidate input')
        if not isinstance(body,str) or not 500<=len(body)<=200000:raise ValueError('unusable extract')
        from .topic_candidate import t_rule
        p=round(model.probability(title,url,body),3);r=self.role(title,body,entity)
        return dict(candidate='primary-original-role-ml-v1',official=False,state='insufficient_evidence',topic_probability=p,role=r,joint_ml=p>=.5 and r['signal'],joint_rule=t_rule(title,url,body)['topic']=='yes' and r['signal'],model_sha256=model.sha256,alias_sha256=self.sha256)
