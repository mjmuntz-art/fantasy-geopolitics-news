"""Opt-in geographic authority view for research role signals, not scoring.
Preserve raw discovery separately; contextual resolution never establishes causal involvement.
"""
import re
import unicodedata
from collections import defaultdict
from .gazetteer import POOL, AMBIGUOUS, US, tokens

VERSION='geo-authority-v1'
# Explicit national adjectives only, not arbitrary city aliases.
DEMONYMS={
    'country:UK':('British',), 'country:CA':('Canadian',), 'country:IR':('Iranian',),
    'country:EI':('Irish',), 'country:GM':('German',), 'country:PO':('Portuguese',),
    'country:CH':('Chinese',), 'country:JA':('Japanese',), 'country:FR':('French',),
    'country:UP':('Ukrainian',), 'country:RS':('Russian',), 'country:TU':('Turkish',),
    'country:KS':('South Korean',), 'country:KN':('North Korean',),
    'country:PALESTINE':('Palestinian',), 'other:TW':('Taiwanese',), 'territory:PR':('Puerto Rican',),
}
NATIONAL_ALIASES={'country:UK':('Britain','Great Britain'),'country:TU':('Turkey',)}
ACTOR=re.compile(r'^(?:(?:national|federal|state|regional|local|foreign|prime|finance|security|defence|defense|interior|health|trade) )*(?:government|minister|ministry|parliament|legislature|governor|president|cabinet|officials|authorities|lawmakers|central bank|military|forces|individuals|entities|citizens|workers|companies|elections)\b')
ACTION=re.compile(r'^(?:announces?|announced|approves?|approved|imposes?|imposed|passes?|passed|adopts?|adopted|launches?|launched|votes?|voted|signs?|signed|agrees?|agreed|rejects?|rejected|declares?|declared|raises?|raised|cuts?|cut)\b')
TARGET=re.compile(r'\b(?:sanctions? (?:on|against)|tariffs? (?:on|against)|aid (?:to|for)|invasion of|evacuation orders? for)$')
LOCAL=re.compile(r'^(?:(?:local|city|municipal|regional|provincial|state) )?(?:council|mayor|government|governor|legislature|authorities)\b')

class AuthorityView:
    """Use the frozen raw index, but restrict which matches support prominence.
    Does not change Gazetteer, its hash, the discovery queue or default pipeline.
    """
    def __init__(self,geo):
        self.geo=geo;self.authority=defaultdict(set);self.demonyms=defaultdict(set)
        for e,r in POOL.items():
            self.authority[tokens(r['name'])].add(e)
            for name in NATIONAL_ALIASES.get(e,()):self.authority[tokens(name)].add(e)
            for name in DEMONYMS.get(e,()):self.demonyms[tokens(name)].add(e)
    def recognize(self,text,tags=()):
        tags=set(tags)
        if not tags<=POOL.keys():raise ValueError('invalid geographic tags')
        # Retain original capitalization and punctuation to reject common-word and list collisions.
        norm=unicodedata.normalize('NFKC',text)
        spans=list(re.finditer(r'[^\W_]+',norm));words=tokens(text)
        if len(spans)!=len(words):raise ValueError('token alignment')
        raw=self.geo.recognize(text,tags);out=[]
        # Explicit demonyms can be absent from the raw curated index. Add only nonoverlapping ones.
        occupied={i for m in raw for i in range(m['start_token'],m['end_token'])}
        for i in range(len(words)):
            for n in (2,1):
                key=words[i:i+n]
                if len(key)==n and key in self.demonyms and not any(x in occupied for x in range(i,i+n)):
                    raw.append(dict(text=' '.join(key),start_token=i,end_token=i+n,candidates=sorted(self.demonyms[key]),corroborated=[],status='ambiguous',blocked=False,sources=['authority:demonym']))
                    occupied.update(range(i,i+n));break
        for m in sorted(raw,key=lambda x:x['start_token']):
            a,b=m['start_token'],m['end_token'];key=words[a:b];label=' '.join(key)
            left=a;right=b
            while left>max(0,a-5) and not re.search(r'[.!?;,:\n]',norm[spans[left-1].end():spans[left].start()]):left-=1
            while right<min(len(words),b+5) and not re.search(r'[.!?;,:\n]',norm[spans[right-1].end():spans[right].start()]):right+=1
            before=' '.join(words[left:a]);after=' '.join(words[b:right]);capital=spans[a].group()[0].isupper()
            official=self.authority.get(key,set());demonym=self.demonyms.get(key,set())
            possible=set(m['candidates'])|official|demonym;resolved=None;reason='unresolved'
            # National US reference remains outside the pool, never assigned to a state.
            reference=any(e==US for e,_ in self.geo.index.get(key,()))
            if not reference and capital:
                if label not in AMBIGUOUS and len(official)==1 and (ACTOR.match(after) or ACTION.match(after) or TARGET.search(before)):
                    resolved=next(iter(official));reason='registry_in_explicit_context'
                elif label not in AMBIGUOUS and len(demonym)==1 and ACTOR.match(after):
                    resolved=next(iter(demonym));reason='demonym_in_explicit_context'
                # An unambiguous registry name is stronger than a generic city token.
                elif label not in AMBIGUOUS and len(official)==1 and len(possible)==1 and not m['blocked']:
                    resolved=next(iter(official));reason='unique_registry'
                # Explicit city, country/state qualifier (not a distant geotag or population guess).
                elif not official and not demonym and b<len(words) and norm[spans[b-1].end():spans[b].start()].strip()==',':
                    for n in range(min(6,len(words)-b),0,-1):
                        q=words[b:b+n];target=self.authority.get(q,set())
                        if len(target)==1 and len(possible&target)==1 and ' '.join(q) not in AMBIGUOUS and spans[b].group()[0].isupper():
                            resolved=next(iter(target));reason='explicit_adjacent_qualifier';break
                if resolved is None and label not in AMBIGUOUS and len(possible)==1 and not m['blocked'] and LOCAL.match(after):
                    resolved=next(iter(possible));reason='unique_local_actor'
            result=dict(m,raw_candidates=sorted(possible),authority_reason=reason)
            if resolved is not None:
                result.update(candidates=[resolved],corroborated=[resolved] if resolved in tags else [],blocked=False,status='corroborated_mention' if resolved in tags else 'unconfirmed_mention')
            else:
                result.update(candidates=sorted(possible),corroborated=sorted(possible&tags),status='ambiguous' if possible else 'reference_only')
            out.append(result)
        return out
