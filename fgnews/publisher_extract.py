"""Conservative HTML article extraction; no hidden JSON article body or bypass."""
import json
import re
from html.parser import HTMLParser
from hashlib import sha256
from .publisher_transport import Refused,HTML_CAP

BLOCK={'script','style','nav','footer','header','aside','form','noscript','template','svg','iframe'}
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
GATE=re.compile(r'\b(?:subscribe to (?:continue|read|unlock)|sign in to (?:continue|read)|subscriber.only|enable javascript to continue|access denied|verify you are human)\b',re.I)
class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.stack=[];self.parts=[];self.dates=[];self.gated=False;self.visible=[];self.ld=[];self.ldbuf=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='meta':
            key=(a.get('property') or a.get('name') or a.get('itemprop') or '').lower()
            val=a.get('content') or ''
            if key in ('article:published_time','datepublished','citation_publication_date','article:modified_time','datemodified') and len(val)<=100:
                self.dates.append(dict(kind='modified' if 'modified' in key else 'publication',value=val,source=key))
            if key=='isaccessibleforfree' and val.lower()=='false':self.gated=True
        if tag=='time' and a.get('itemprop') in ('datePublished','dateModified') and a.get('datetime'):
            self.dates.append(dict(kind='publication' if a['itemprop']=='datePublished' else 'modified',value=a['datetime'][:100],source='time_itemprop'))
        hidden=('hidden' in a or a.get('aria-hidden')=='true' or bool(re.search(r'display\s*:\s*none|visibility\s*:\s*hidden',a.get('style') or '',re.I)))
        if tag=='script' and a.get('type')=='application/ld+json':self.ldbuf=[]
        if tag not in VOID:
            if len(self.stack)>=256:raise Refused('html_depth')
            self.stack.append((tag,hidden or tag in BLOCK))
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in VOID:self.handle_endtag(tag)
    def handle_endtag(self,tag):
        if tag=='script' and self.ldbuf is not None:
            self.ld.append(''.join(self.ldbuf));self.ldbuf=None
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                if tag=='p':self.parts.append('\n')
                del self.stack[i:];break
    def handle_data(self,data):
        if self.ldbuf is not None:self.ldbuf.append(data);return
        if any(h for _,h in self.stack):return
        self.visible.append(data)
        tags={t for t,_ in self.stack}
        if 'article' in tags and 'p' in tags:self.parts.append(data)

def json_objects(o,depth=0):
    if depth>12:return
    if isinstance(o,list):
        for x in o:yield from json_objects(x,depth+1)
    elif isinstance(o,dict):
        yield o
        if '@graph' in o:yield from json_objects(o['@graph'],depth+1)
        if 'mainEntity' in o:yield from json_objects(o['mainEntity'],depth+1)

def extract(data):
    if not isinstance(data,bytes) or len(data)>HTML_CAP:raise Refused('html_size')
    try:text=data.decode('utf8')
    except UnicodeError:raise Refused('html_encoding')
    p=Parser();p.feed(text);p.close()
    for raw in p.ld:
        try:objects=list(json_objects(json.loads(raw)))
        except (ValueError,RecursionError):continue
        for o in objects:
            free=o.get('isAccessibleForFree')
            if free is False or isinstance(free,str) and free.lower()=='false':p.gated=True
            typ=o.get('@type',[]);typ=[typ] if isinstance(typ,str) else typ
            if not isinstance(typ,list) or not any(t in ('Article','NewsArticle','Report','BlogPosting','WebPage') for t in typ):continue
            for key,kind in [('datePublished','publication'),('dateModified','modified')]:
                val=o.get(key)
                if isinstance(val,str) and len(val)<=100:p.dates.append(dict(kind=kind,value=val,source='jsonld_'+key))
    if p.gated or GATE.search(' '.join(p.visible)):raise Refused('access_gate_signal')
    body='\n'.join(' '.join(x.split()) for x in ''.join(p.parts).splitlines() if x.strip())
    if not 500<=len(body)<=200000:raise Refused('insufficient_article_text')
    if len(p.dates)>64:raise Refused('date_metadata_limit')
    return dict(body=body,sha256=sha256(body.encode()).hexdigest(),extract_chars=len(body),html_sha256=sha256(data).hexdigest(),freshness={'evidence':p.dates})
