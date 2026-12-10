"""Publication date evidence, not a scoring rule. Never equate crawl or modified time with publication."""
import json,re
from datetime import date,datetime,timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

class Dates(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.values=[];self.ld=False;self.buf=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta':
            key=(a.get('property') or a.get('name') or a.get('itemprop') or '').lower()
            if key in {'article:published_time','datepublished','datecreated','pubdate','publishdate','publication_date','parsely-pub-date','article:modified_time','datemodified'}:
                kind='modified' if 'modified' in key else 'publication' if key!='datecreated' else 'created'
                self.values.append((kind,'meta:'+key,a.get('content','')))
        if tag=='script' and a.get('type','').lower()=='application/ld+json': self.ld=True;self.buf=[]
    def handle_data(self,data):
        if self.ld:self.buf.append(data)
    def handle_endtag(self,tag):
        if tag=='script' and self.ld:
            self.ld=False
            try:self.walk(json.loads(''.join(self.buf)))
            except (ValueError,RecursionError):pass
    def walk(self,v):
        if isinstance(v,list):
            for x in v:self.walk(x)
        elif isinstance(v,dict):
            types=v.get('@type',[]);types=[types] if isinstance(types,str) else types
            if isinstance(types,list) and any(isinstance(t,str) and (t.endswith('Article') or t.endswith('BlogPosting')) for t in types):
                for k,kind in [('datePublished','publication'),('dateModified','modified')]:
                    if isinstance(v.get(k),str):self.values.append((kind,'jsonld:'+k,v[k]))
            if '@graph' in v:self.walk(v['@graph'])

def iso_day(value):
    try:return date.fromisoformat(value[:10]) if re.match(r'^\d{4}-\d{2}-\d{2}(?:$|[Tt ])',value) else None
    except (TypeError,ValueError):return None

def assess(html,url,observed):
    p=Dates();p.feed(html)
    evidence=[dict(kind=k,source=s,value=v,day=d.isoformat() if (d:=iso_day(v)) else None) for k,s,v in p.values]
    m=re.search(r'/(20\d\d)[/-](\d\d)[/-](\d\d)(?:/|-|$)',urlsplit(url).path)
    if m:
        v='-'.join(m.groups());d=iso_day(v);evidence.append(dict(kind='url_hint',source='url_path',value=v,day=d.isoformat() if d else None))
    return assess_evidence(evidence,observed)


def assess_evidence(evidence, observed):
    # Compare aware timestamps on a common UTC calendar. Preserve the publisher's
    # original timestamp, and do not assume a zone for naive/date-only values.
    evidence=[dict(e) for e in evidence]
    aware=set();local=set();hints=set()
    for e in evidence:
        d=iso_day(e.get('value',''))
        if not d:continue
        if e['kind']=='url_hint':hints.add(d)
        if e['kind']!='publication':continue
        try:
            t=datetime.fromisoformat(e['value'].replace('Z','+00:00'))
        except (TypeError,ValueError):t=None
        if t is not None and t.tzinfo is not None:
            utc=t.astimezone(timezone.utc);e['utc']=utc.isoformat();aware.add(utc.date())
        else:local.add(d)
    # If naive evidence differs by a day from an aware value, it could be local
    # time; keep it uncertain, not a false definite conflict.
    pub=aware or local
    if len(pub)>1 or (aware and any(all(abs((x-y).days)>1 for y in aware) for x in local)):
        status='conflicting_publication_dates'
    elif aware and local and not local.issubset(aware):status='publication_timezone_ambiguous'
    elif pub:
        d=next(iter(pub));age=(observed-d).days
        if age < -1:status='future_date_needs_review'
        elif age>7:status='older_publication_candidate'
        elif any((observed-h).days>7 for h in hints):status='old_url_recent_metadata_conflict'
        else:status='recent_publication_candidate'
    elif any((observed-h).days>7 for h in hints):status='old_url_hint_needs_review'
    else:status='publication_unknown'
    return dict(status=status,evidence=evidence,observed_day=observed.isoformat(),policy='UTC-day diagnostic only; no scoring decision')
