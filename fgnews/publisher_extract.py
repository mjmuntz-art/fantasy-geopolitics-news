"""Adaptive visible-paragraph extraction, research only. No hidden body or access bypass."""
import json
import re
from html.parser import HTMLParser
from hashlib import sha256
from .publisher_transport import Refused,HTML_CAP

VERSION='visible-regions-v2'
BLOCK={'script','style','nav','footer','header','aside','form','noscript','template','svg','iframe','dialog','figure','button'}
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
GATE=re.compile(r'\b(?:subscribe to (?:continue|read|unlock)|sign in to (?:continue|read)|subscriber.only|enable javascript to continue|access denied|verify you are human)\b',re.I)
RESTRICT=re.compile(r'(?:^|[\s_-])(?:paywall|subscriber-only|subscription-required|metered-content)(?:$|[\s_-])',re.I)
NOISE=re.compile(r'(?:^|[\s_-])(?:advertisement|related|newsletter|sidebar|cookie|social-share|breadcrumb|visually-hidden|sr-only|hidden)(?:$|[\s_-])',re.I)
PUBLICATION={'article:published_time','datepublished','citation_publication_date','pubdate','publishdate','publication_date','parsely-pub-date'}
MODIFIED={'article:modified_time','datemodified'}
BODY_CLASSES={'article-body','article-content','field--name-body'}

class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.regions={};self.current=None;self.dates=[];self.gated=False;self.visible=[];self.ld=[];self.ldbuf=None;self.seq=0
    def date(self,kind,val,source):
        if isinstance(val,str) and val and len(val)<=100:
            self.dates.append(dict(kind=kind,value=val,source=source))
            if len(self.dates)>64:raise Refused('date_metadata_limit')
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);markers=' '.join((a.get(k) or '') for k in ('class','id'))
        if RESTRICT.search(markers):self.gated=True
        if (a.get('itemprop') or '').lower()=='isaccessibleforfree' and (a.get('content') or '').lower()=='false':self.gated=True
        if tag=='meta':
            key=(a.get('property') or a.get('name') or a.get('itemprop') or '').lower()
            val=a.get('content') or ''
            if key in PUBLICATION|MODIFIED|{'datecreated'}:self.date('modified' if key in MODIFIED else 'created' if key=='datecreated' else 'publication',val,key)
            if key=='isaccessibleforfree' and val.lower()=='false':self.gated=True
        if tag=='time' and a.get('datetime'):
            prop=(a.get('itemprop') or '').lower()
            if prop in ('datepublished','datemodified'):self.date('publication' if prop=='datepublished' else 'modified',a['datetime'],'time_itemprop')
        if tag=='script' and (a.get('type') or '').lower()=='application/ld+json':self.ldbuf=[]
        hidden=('hidden' in a or 'inert' in a or (a.get('aria-hidden') or '').lower()=='true' or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style') or '',re.I)))
        bad=hidden or tag in BLOCK or bool(NOISE.search(markers))
        if tag in VOID:return
        if len(self.stack)>=256:raise Refused('html_depth')
        parent_bad=any(x[1] for x in self.stack)
        kind=None
        if not bad and not parent_bad:
            if tag=='article':kind='article_paragraphs'
            elif (a.get('itemprop') or '').lower()=='articlebody':kind='semantic_body'
            elif set(markers.split())&BODY_CLASSES and any(x[2] is not None and self.regions[x[2]]['kind']=='main_paragraphs' for x in self.stack):kind='named_body_in_main'
            elif tag=='main' or a.get('role')=='main':kind='main_paragraphs'
        region=None
        if kind:
            self.seq+=1;region=self.seq;self.regions[region]={'kind':kind,'parts':[]}
        self.stack.append((tag,bad,region))
        if tag=='p':
            if self.current is not None:raise Refused('malformed_paragraph')
            if not bad and not parent_bad:
                ids=[x[2] for x in self.stack if x[2] is not None]
                if ids:self.current=(ids,[])
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID:self.handle_endtag(tag)
    def handle_endtag(self,tag):
        if tag=='script' and self.ldbuf is not None:self.ld.append(''.join(self.ldbuf));self.ldbuf=None
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                if self.current is not None and any(x[0]=='p' for x in self.stack[i:]):
                    ids,parts=self.current;self.current=None
                    if tag!='p':raise Refused('malformed_paragraph')
                    s=' '.join(''.join(parts).split())
                    if len(s)>=40:
                        for rid in ids:self.regions[rid]['parts'].append(s)
                del self.stack[i:];break
    def handle_data(self,data):
        if self.ldbuf is not None:self.ldbuf.append(data);return
        if any(x[1] for x in self.stack):return
        self.visible.append(data)
        if self.current is not None:self.current[1].append(data)

def json_objects(o,depth=0):
    if depth>12:return
    if isinstance(o,list):
        for x in o:yield from json_objects(x,depth+1)
    elif isinstance(o,dict):
        yield o
        for k in ('@graph','mainEntity','hasPart'):
            if k in o:yield from json_objects(o[k],depth+1)

def extract(data,*,adaptive=True):
    if not isinstance(data,bytes) or len(data)>HTML_CAP:raise Refused('html_size')
    try:text=data.decode('utf8')
    except UnicodeError:raise Refused('html_encoding')
    p=Parser();p.feed(text);p.close()
    if p.current is not None:raise Refused('malformed_paragraph')
    for raw in p.ld:
        try:objects=list(json_objects(json.loads(raw)))
        except (ValueError,RecursionError):continue
        for o in objects:
            free=o.get('isAccessibleForFree')
            if free is False or isinstance(free,str) and free.lower()=='false':p.gated=True
            typ=o.get('@type',[]);typ=[typ] if isinstance(typ,str) else typ
            if not isinstance(typ,list) or not any(t in ('Article','NewsArticle','Report','BlogPosting','WebPage') for t in typ):continue
            for key,kind in [('datePublished','publication'),('dateModified','modified')]:p.date(kind,o.get(key),'jsonld_'+key)
    if p.gated or GATE.search(' '.join(p.visible)):raise Refused('access_gate_signal')
    levels=['article_paragraphs']
    if adaptive:levels+=['semantic_body','named_body_in_main','main_paragraphs']
    for method in levels:
        candidates=[]
        for region in p.regions.values():
            if region['kind']!=method:continue
            raw=region['parts'];parts=list(dict.fromkeys(raw));body='\n'.join(parts)
            if not 500<=len(body)<=200000:continue
            if method!='article_paragraphs' and (len(parts)<3 or not any(x['kind']=='publication' for x in p.dates)):continue
            candidates.append((body,len(parts),len(raw)-len(parts)))
        # Never combine distinct article/main regions or silently choose the longest.
        distinct={x[0]:x for x in candidates}
        if len(distinct)>1:raise Refused('ambiguous_content_regions')
        if distinct:
            body,n,dupes=next(iter(distinct.values()))
            return dict(body=body,sha256=sha256(body.encode()).hexdigest(),extract_chars=len(body),html_sha256=sha256(data).hexdigest(),
                        extraction_method=method,extractor_version=VERSION,paragraph_count=n,duplicate_paragraphs_removed=dupes,
                        freshness={'evidence':p.dates},quality='layout_candidate_only')
    raise Refused('insufficient_article_text')
