"""Fixed-host metadata-only transport for a bounded manual smoke run.
No arbitrary URLs, proxy use, redirects, publisher retrieval or retries.
"""
import http.client
import re
import ssl
import time
from .limits import MAX_MANIFEST_LINE, MAX_SMOKE_BYTES, MAX_SMOKE_REQUESTS
from .legacy_bridge import acquire

HOST = 'data.gdeltproject.org'
PATH = re.compile(r'(?:masterfilelist\.txt|lastupdate\.txt|\d{14}\.gkg\.csv\.zip)\Z')


class LimitedResponse:
    def __init__(self, response, connection, budget):
        self.response=response; self.connection=connection; self.budget=budget
    def __enter__(self):return self
    def __exit__(self,*exc):self.connection.close()
    def _consume(self, method, n):
        self.budget.check()
        remaining=self.budget.byte_limit-self.budget.bytes
        data=method(min(n,remaining+1))
        self.budget.bytes+=len(data)
        if self.budget.bytes>self.budget.byte_limit:raise ValueError('smoke transfer limit exceeded')
        self.budget.check()
        return data
    def read(self,n=-1):
        if n<0:raise ValueError('unbounded read not allowed')
        return self._consume(self.response.read,n)
    def __iter__(self):
        while True:
            line=self._consume(self.response.readline,MAX_MANIFEST_LINE+1)
            if not line:break
            if len(line)>MAX_MANIFEST_LINE:raise ValueError('manifest line too long')
            yield line


class GdeltTransport:
    def __init__(self, seconds=180, byte_limit=MAX_SMOKE_BYTES, request_limit=MAX_SMOKE_REQUESTS, connection_factory=None):
        if not 0<seconds<=180 or not 0<byte_limit<=MAX_SMOKE_BYTES or not 0<request_limit<=MAX_SMOKE_REQUESTS:
            raise ValueError('invalid smoke limits')
        self.deadline=time.monotonic()+seconds
        self.byte_limit=byte_limit;self.request_limit=request_limit;self.bytes=0;self.requests=0
        self.factory=connection_factory or http.client.HTTPSConnection
    def check(self):
        if time.monotonic()>=self.deadline:raise TimeoutError('smoke deadline exceeded')
    def __call__(self,url,*args,**kwargs):
        self.check()
        if not isinstance(url,str) or not url.startswith(acquire.BASE) or not PATH.fullmatch(url[len(acquire.BASE):]):
            raise ValueError('only fixed GDELT metadata endpoints allowed')
        if self.requests>=self.request_limit:raise ValueError('smoke request limit exceeded')
        self.requests+=1
        conn=self.factory(HOST, timeout=min(20,max(.1,self.deadline-time.monotonic())),context=ssl.create_default_context())
        try:
            conn.request('GET','/gdeltv2/'+url[len(acquire.BASE):],headers={'User-Agent':'FantasyGeopoliticsResearch/0.6','Accept-Encoding':'identity'})
            response=conn.getresponse()
            if response.status!=200:raise ValueError('provider HTTP status '+str(response.status))
            if response.getheader('Content-Encoding','identity').lower()!='identity':raise ValueError('unexpected content encoding')
            length=response.getheader('Content-Length')
            if length is not None and (not length.isdecimal() or int(length)>self.byte_limit-self.bytes):
                raise ValueError('declared transfer exceeds smoke budget')
            return LimitedResponse(response,conn,self)
        except BaseException:
            conn.close();raise
