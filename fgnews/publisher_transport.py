"""Opt-in publisher transport for individually reviewed HTTPS URLs only.
No redirects, authentication, cookies, proxy, browser emulation, or access bypass.
"""
import http.client
import ipaddress
import re
import socket
import ssl
import time
from urllib.parse import urlsplit
from fnmatch import fnmatchcase

AGENT='FantasyGeopoliticsResearch'
UA=AGENT+'/0.6 (educational research)'
HTML_CAP=2*1024**2
ROBOTS_CAP=512*1024

class Refused(ValueError):pass

def endpoint(url):
    if not isinstance(url,str) or len(url)>2048 or not url.isascii() or any(ord(c)<33 or ord(c)==127 for c in url):raise Refused('invalid_url')
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.netloc!=p.hostname or p.query or p.fragment or not re.fullmatch(r'[a-z0-9.-]+',p.hostname) or '.' not in p.hostname:
        raise Refused('noncanonical_https')
    if not re.fullmatch(r'/[A-Za-z0-9._~/-]*',p.path) or any(s in ('.','..') for s in p.path.split('/')) or '//' in p.path:
        raise Refused('unsupported_path')
    try:ipaddress.ip_address(p.hostname)
    except ValueError:pass
    else:raise Refused('literal_ip')
    return p.hostname,p.path

def public_address(host,resolver=socket.getaddrinfo):
    rows=resolver(host,443,type=socket.SOCK_STREAM)
    ips=set()
    for row in rows:
        ip=ipaddress.ip_address(row[4][0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified or getattr(ip,'ipv4_mapped',None) is not None or getattr(ip,'scope_id',None) is not None or getattr(ip,'sixtofour',None) is not None or getattr(ip,'teredo',None) is not None:
            raise Refused('nonpublic_dns')
        ips.add(str(ip))
    if not ips:raise Refused('empty_dns')
    return sorted(ips)[0]

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip,timeout):
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        # Connect directly to the checked numeric address; TLS verifies original hostname.
        raw=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:raw.close();raise

def robots_policy(data,path):
    """Conservative subset of REP: all matching groups including wildcard, deny wins.
    Reject unsupported encoded/non-ASCII rules and malformed applicable instructions.
    Never use this parser to override a disallow with an allow.
    """
    if len(data)>ROBOTS_CAP:raise Refused('robots_size')
    try:body=data.decode('utf-8-sig')
    except UnicodeError:raise Refused('robots_encoding')
    agents=[];rules=[];groups=[];seen_rules=False
    for raw in body.splitlines():
        line=raw.split('#',1)[0].strip()
        if not line:continue
        if ':' not in line:raise Refused('robots_invalid')
        k,v=(x.strip() for x in line.split(':',1));k=k.lower()
        if k=='user-agent':
            if seen_rules:groups.append((agents,rules));agents=[];rules=[];seen_rules=False
            if not v:raise Refused('robots_invalid')
            agents.append(v.lower())
        elif k in ('allow','disallow','crawl-delay','request-rate'):
            if not agents:raise Refused('robots_invalid')
            seen_rules=True;rules.append((k,v))
    if agents:groups.append((agents,rules))
    if not groups:raise Refused('robots_no_groups')
    delay=2.
    for agents,rules in groups:
        if not any(a=='*' or a in AGENT.lower() for a in agents):continue
        for k,v in rules:
            if k=='request-rate':raise Refused('unsupported_request_rate')
            if k=='crawl-delay':
                try:n=float(v)
                except ValueError:raise Refused('invalid_crawl_delay')
                if not 0<=n<=10:raise Refused('crawl_delay_outside_budget')
                delay=max(delay,n);continue
            if not v:continue
            if not v.isascii() or '%' in v or not v.startswith('/') or len(v)>512 or any(c in v for c in '[]') or '$' in v[:-1]:
                raise Refused('unsupported_robots_rule')
            pattern=v[:-1] if v.endswith('$') else v+'*'
            if k=='disallow' and fnmatchcase(path,pattern):raise Refused('robots_disallow')
    return delay

class Transport:
    def __init__(self,journal,*,request_limit=12,byte_limit=8*1024**2,host_limit=3,seconds=90,resolver=socket.getaddrinfo,connection=PinnedHTTPS):
        if not all(type(x) is int for x in (request_limit,byte_limit,host_limit,seconds)) or not (1<=request_limit<=20 and 1<=byte_limit<=16*1024**2 and 1<=host_limit<=4 and 1<=seconds<=120):raise ValueError('invalid bounds')
        self.journal=journal;self.limit=request_limit;self.bytes_limit=byte_limit;self.host_limit=host_limit
        self.deadline=time.monotonic()+seconds;self.resolver=resolver;self.connection=connection
    def remaining(self):
        n=self.deadline-time.monotonic()
        if n<=0:raise Refused('deadline')
        return n
    def get(self,url,kind,delay=2):
        host,path=endpoint(url)
        cap=ROBOTS_CAP if kind=='robots' else HTML_CAP
        if kind not in ('robots','article') or (kind=='robots')!=(path=='/robots.txt'):raise Refused('request_kind')
        # Persist a reservation before DNS or any network call. Charge maximum possible body
        # on interruption, failure or rejected responses; conservative across restarts.
        cap=min(cap,self.journal.remaining_bytes(self.bytes_limit))
        if cap<=0:raise Refused('byte_budget')
        last=self.journal.last_host(host)
        if last is not None:
            wait=delay-(time.time()-last)
            if wait>0:
                if wait>10 or wait>=self.remaining():raise Refused('host_cooldown')
                time.sleep(wait)
        attempt=self.journal.reserve(url,host,kind,cap,self.limit,self.host_limit,self.bytes_limit)
        conn=None;size=0;status=None;outcome='network_error';stage='dns'
        try:
            ip=public_address(host,self.resolver)
            stage='connection_setup'
            conn=self.connection(host,ip,min(15,self.remaining()))
            stage='connect_or_send'
            conn.request('GET',path,headers={'User-Agent':UA,'Accept':'text/plain' if kind=='robots' else 'text/html','Accept-Encoding':'identity','Connection':'close'})
            stage='response_headers'
            r=conn.getresponse();status=r.status
            if status!=200:raise Refused('http_'+str(status))
            if r.getheader('Content-Encoding','identity').lower()!='identity':raise Refused('unsupported_encoding')
            media=r.getheader('Content-Type','').split(';',1)[0].strip().lower()
            if media!=('text/plain' if kind=='robots' else 'text/html'):raise Refused('unsupported_content_type')
            length=r.getheader('Content-Length')
            if length is not None and (not length.isdecimal() or int(length)>cap):raise Refused('body_limit')
            stage='response_body'
            buf=bytearray()
            while True:
                self.remaining()
                chunk=r.read(min(65536,cap-len(buf)+1));size+=len(chunk)
                if not chunk:break
                if size>cap:raise Refused('body_limit')
                buf.extend(chunk)
            if length is not None and int(length)!=size:raise Refused('body_length_mismatch')
            outcome='received';return bytes(buf)
        except Refused as e:outcome=str(e);raise
        except (OSError,http.client.HTTPException) as e:
            kind='tls' if isinstance(e,ssl.SSLError) else 'timeout' if isinstance(e,TimeoutError) else 'network'
            outcome=kind+'_'+stage
            raise Refused(outcome) from None
        finally:
            if conn is not None:conn.close()
            self.journal.finish(attempt,outcome,status,size if outcome=='received' else cap)
