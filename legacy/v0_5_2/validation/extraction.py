"""Conservative visible-main fallback. Extracts remain review candidates, not verified articles."""
from html.parser import HTMLParser
import re
try:
    from .pilot import Extract
except ImportError:
    from pilot import Extract

class Main(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.stack=[];self.parts=[];self.current=None;self.restricted=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); markers=' '.join(str(a.get(k,'')) for k in ('class','id')).lower()
        if a.get('itemprop')=='isAccessibleForFree' and str(a.get('content','')).lower()=='false':self.restricted=True
        if tag in ('meta','img','br','hr','input','link','source','wbr','area','base','col','embed','param','track'):return
        bad=tag in ('nav','aside','footer','header','script','style','form','noscript','template') or 'hidden' in a or a.get('aria-hidden')=='true' or bool(re.search(r'\b(paywall|advertisement|related|newsletter|sidebar|cookie)\b',markers))
        if 'paywall' in markers:self.restricted=True
        self.stack.append((tag,bad,tag=='main' or a.get('role')=='main'))
        if tag=='p' and any(x[2] for x in self.stack) and not any(x[1] for x in self.stack):self.current=[]
    def handle_data(self,data):
        if self.current is not None and not any(x[1] for x in self.stack):self.current.append(data)
    def handle_endtag(self,tag):
        if tag=='p' and self.current is not None:
            s=' '.join(' '.join(self.current).split());self.current=None
            if len(s)>=40:self.parts.append(s)
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                del self.stack[i:];break
    def result(self):return '\n\n'.join(self.parts)

def extract_candidate(html):
    primary=Extract();primary.feed(html);body=primary.result()
    if len(body)>=500:return body,'article_paragraphs'
    fallback=Main();fallback.feed(html)
    if fallback.restricted or re.search(r'"isAccessibleForFree"\s*:\s*(false|"false")',html,re.I):return None,'restriction_or_insufficient_text'
    body=fallback.result()
    if len(body)>=500 and len(fallback.parts)>=3:return body,'main_paragraphs_fallback'
    return None,'insufficient_text'
