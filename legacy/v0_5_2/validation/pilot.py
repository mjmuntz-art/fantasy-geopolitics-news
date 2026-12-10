"""Small public-page retrieval diagnostic; no login, paywall bypass, or claims of full-text truth."""
import csv,json,time,urllib.request,urllib.parse,urllib.robotparser,ipaddress,socket,hashlib,re
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parent;UA='FantasyGeopoliticsResearch/0.4.1';LIMIT=2_000_000
class Extract(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.depth=0;self.in_p=False;self.parts=[];self.current=[]
    def handle_starttag(self,tag,attrs):
        if tag=='article':self.depth+=1
        if tag=='p' and self.depth:self.in_p=True;self.current=[]
    def handle_data(self,data):
        if self.in_p:self.current.append(data)
    def handle_endtag(self,tag):
        if tag=='p' and self.in_p:
            self.parts.append(' '.join(' '.join(self.current).split()));self.in_p=False
        if tag=='article':self.depth=max(0,self.depth-1);self.in_p=False
    def result(self):return '\n\n'.join(x for x in self.parts if len(x)>=40)
def public(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme not in ('http','https') or p.username or p.password or not p.hostname or p.port not in (None,80,443):raise ValueError('nonpublic URL form')
    if not all(ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(p.hostname,p.port or (443 if p.scheme=='https' else 80))):raise ValueError('nonpublic address')
    return p
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
opener=urllib.request.build_opener(NoRedirect())
def request(url):
    public(url)
    with opener.open(urllib.request.Request(url,headers={'User-Agent':UA}),timeout=12) as r:
        data=r.read(LIMIT+1)
        if len(data)>LIMIT:raise ValueError('response exceeds pilot limit')
        return data.decode(r.headers.get_content_charset() or 'utf-8',errors='replace'),r.headers.get_content_type()
def fetch(url):
    p=public(url);roboturl=f'{p.scheme}://{p.netloc}/robots.txt';raw,_=request(roboturl);robots=urllib.robotparser.RobotFileParser();robots.parse(raw.splitlines())
    if not robots.can_fetch(UA,url):raise ValueError('robots disallows retrieval')
    time.sleep(max(1,robots.crawl_delay(UA) or robots.crawl_delay('*') or 0));html,typ=request(url)
    if typ!='text/html':raise ValueError('not HTML')
    parser=Extract();parser.feed(html);body=parser.result()
    if len(body)<500:raise ValueError('insufficient article-tag text; manual review needed')
    return body
if __name__=='__main__':
    out=ROOT/'pilot_output';out.mkdir(exist_ok=True);result=[]
    with (ROOT/'retrieval_pilot.csv').open(encoding='utf-8') as f:rows=list(csv.DictReader(f))
    for r in rows:
        item=dict(record_id=r['record_id'],url=r['url'],checked_at=datetime.now(timezone.utc).isoformat())
        try:
            body=fetch(r['url']);f=out/(r['record_id']+'.txt');f.write_text(body,encoding='utf8');item.update(status='candidate_text_needs_review',characters=len(body),sha256=hashlib.sha256(f.read_bytes()).hexdigest())
        except Exception as exc:item.update(status='unavailable_or_unverified',reason=str(exc))
        result.append(item); print(json.dumps(item),flush=True)
    (out/'retrieval_report.json').write_text(json.dumps(result,indent=2));print('Report:',out/'retrieval_report.json')
