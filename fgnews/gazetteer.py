"""Stage 3B: offline place recognition, not substantive attribution.
GeoNames inputs (optional): https://www.geonames.org/ (CC BY 4.0).
"""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import unicodedata
from .legacy_bridge import optional_entities

VERSION = 'geo-v1'
BLOCKED = '@outside_pool'
US = 'country:US'
POOL = {r['entity_id']: r for r in optional_entities.draft_pool(optional_entities.OPTIONAL)}
ISO = {r['iso_code']: e for e,r in POOL.items() if r['kind']=='country'}
ISO.update(TW='other:TW', PR='territory:PR')
STATES = {e[-2:]:e for e in POOL if e.startswith('state:US-')}
# Only explicit spellings; bare two-letter codes are not geographic evidence.
ALIASES = {
    'country:UK': ('Britain','Great Britain','British','England','Scotland','Wales','Northern Ireland'),
    'country:CH': ('Chinese','Beijing','Shanghai'), 'country:JA': ('Japanese','Tokyo','Osaka'),
    'country:FR': ('French','Paris'), 'country:GM': ('German','Berlin'),
    'country:CA': ('Canadian','Ottawa','Ontario','Quebec'), 'country:UP': ('Ukrainian','Kyiv','Kiev'),
    'country:RS': ('Russian','Moscow'), 'country:IN': ('Indian','New Delhi'),
    'country:TU': ('Turkey','Turkish','Ankara'), 'country:GG': ('Georgian','Tbilisi'),
    'country:KS': ('South Korean','Seoul'), 'country:KN': ('North Korean','Pyongyang'),
    'country:EZ': ('Czech Republic','Czech','Prague'), 'country:IV': ('Ivory Coast',),
    'country:BM': ('Burma',), 'country:VT': ('Vatican City','Holy See'),
    'country:PALESTINE': ('Palestinian','Gaza','West Bank'),
    'state:US-IL': ('Chicago','Springfield'), 'state:US-MA': ('Boston','Springfield'),
    'state:US-MO': ('Springfield',), 'state:US-NY': ('New York City','Albany'),
    'state:US-CA': ('Los Angeles','San Francisco','Sacramento'), 'state:US-TX': ('Houston','Austin'),
    'state:US-GA': ('Atlanta','Georgia state'), 'state:US-WA': ('Seattle','Washington state'),
    'district:US-DC': ('Washington DC','Washington D C','District of Columbia'),
    'other:TW': ('Taiwanese','Taipei'), 'territory:PR': ('Puerto Rican','San Juan'),
}
# Ambiguous even with a single registered interpretation in a small gazetteer.
AMBIGUOUS = {'georgia','washington','springfield','paris','jordan','chad','turkey','india','indian','georgian','guinea','congo','korea','niger','new york','austin','san juan','albany','boston','berlin','ontario','quebec','gaza'}


def tokens(text):
    return tuple(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC',text).casefold()))


def entity_for(iso, admin=''):
    if iso=='US':
        return STATES.get(admin, {'DC':'district:US-DC','PR':'territory:PR'}.get(admin, BLOCKED))
    return ISO.get(iso, BLOCKED)


class Gazetteer:
    def __init__(self):
        self.index=defaultdict(set); self.sources=[]; self.max_words=1
        for e,r in POOL.items():
            self.add(r['name'],e,'registry')
            for name in ALIASES.get(e,()): self.add(name,e,'curated')
        for name in ('United States','United States of America','USA','U S A'):
            self.add(name,US,'reference')
        self.add('Washington',BLOCKED,'ambiguity')
        self.add('Washington','state:US-WA','ambiguity')
        self.add('Washington','district:US-DC','ambiguity')

    def add(self, name, entity, source):
        if entity not in POOL and entity not in (BLOCKED,US): raise ValueError('unknown entity')
        key=tokens(name)
        if not key or len(key)>12 or (len(key)==1 and len(key[0])<3) or not any(c.isalpha() for c in ''.join(key)):return
        self.index[key].add((entity,source));self.max_words=max(self.max_words,len(key))

    def import_geonames(self, path, kind, expected_sha256):
        """Load pinned, extracted UTF-8 cities/admin1 TSV. No network or alternate-name guessing."""
        if kind not in ('cities','admin1'):raise ValueError('unknown input kind')
        data=Path(path).read_bytes(); digest=sha256(data).hexdigest()
        if digest!=expected_sha256:raise ValueError('GeoNames digest mismatch')
        pending=[]
        for line in data.decode('utf-8').splitlines():
            if not line.strip():continue
            f=line.split('\t')
            if kind=='cities':
                if len(f)!=19 or not f[0].isdigit() or f[6]!='P' or not re.fullmatch('[A-Z]{2}',f[8]):raise ValueError('invalid city row')
                iso,admin,names=f[8],f[10],f[1:3]
            else:
                if len(f)!=4 or not f[3].isdigit() or not re.fullmatch(r'[A-Z]{2}\.[A-Za-z0-9]+',f[0]):raise ValueError('invalid admin1 row')
                iso,admin=f[0].split('.');names=f[1:3]
            for name in names:
                pending.append((name,entity_for(iso,admin),'geonames:'+kind))
        if not pending:raise ValueError('empty GeoNames input')
        for item in pending:self.add(*item)
        self.sources.append(dict(kind=kind,sha256=digest,source='https://www.geonames.org/',license='CC BY 4.0',rows=len(pending)//2))

    def recognize(self, text, tags=()):
        """Longest nonoverlapping token matches. No forced resolution of competing places."""
        tags=set(tags)
        if not tags<=POOL.keys():raise ValueError('invalid geographic tags')
        words=tokens(text); i=0; out=[]
        while i<len(words):
            match=None
            for n in range(min(self.max_words,len(words)-i),0,-1):
                key=words[i:i+n]
                if key in self.index:match=key;break
            if match is None:i+=1;continue
            entries=self.index[match]; entities={e for e,_ in entries}; eligible=entities&POOL.keys()
            label=' '.join(match); ambiguous=len(entities)>1 or label in AMBIGUOUS
            status=('ambiguous' if ambiguous else 'corroborated_mention' if eligible&tags else 'unconfirmed_mention') if eligible else 'reference_only'
            out.append(dict(text=label,start_token=i,end_token=i+len(match),candidates=sorted(eligible),
                            corroborated=sorted(eligible&tags),status=status,blocked=BLOCKED in entities or US in entities,
                            sources=sorted({s for _,s in entries})))
            i+=len(match)
        return out

    def manifest(self):
        return dict(version=VERSION,aliases=len(self.index),entities=len({e for entries in self.index.values() for e,_ in entries if e in POOL}),
                    sources=list(self.sources),external_loaded=bool(self.sources),official=False)


def discovery(row, gazetteer):
    """Broader review queue, deliberately not a replacement for screen-v1."""
    mentions=gazetteer.recognize(row['title'],row['locs'])
    return dict(version=VERSION,mentions=mentions,review_entities=sorted(set(row['locs'])|{e for m in mentions for e in m['candidates']}),official=False)
