import io
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fgnews.publisher_transport import endpoint,public_address,robots_policy,Transport,Refused
from fgnews.publisher_extract import extract
from fgnews.publisher_journal import Journal
from fgnews.publisher import Publisher
from fgnews.verification import inspect
from fgnews.gazetteer import Gazetteer

URL='https://example.com/news/story'
ROBOTS=b'User-agent: *\nDisallow: /private/*\n'
BODY='Japan government approves new national election rules. '*18
HTML=('<html><meta property="article:published_time" content="2026-12-10T11:00:00Z"><article><p>'+BODY+'</p></article></html>').encode()
R=dict(rid='1',url=URL,slot='20261210120000',route='review')
def dns(host,port,**kw):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))]
class Response(io.BytesIO):
    def __init__(self,body,kind,status=200):super().__init__(body);self.kind=kind;self.status=status
    def getheader(self,k,default=None):return self.kind if k=='Content-Type' else default
class Conn:
    def __init__(self,*args):pass
    def request(self,method,path,headers):self.path=path
    def getresponse(self):return Response(ROBOTS,'text/plain') if self.path=='/robots.txt' else Response(HTML,'text/html')
    def close(self):pass
class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.p=Path(self.t.name)/'private'/'test.sqlite'
        self.j=Journal(self.p,'test');self.addCleanup(self.j.close)
    def net(self,**kw):return Transport(self.j,resolver=dns,connection=Conn,**kw)
    def test_endpoint_and_dns(self):
        for x in ('http://example.com/news','https://127.0.0.1/news','https://example.com:443/news','https://example.com/a/../b','https://example.com/%2f','https://example.com/a?x=1','https://user@example.com/a'):
            with self.assertRaises(Refused):endpoint(x)
        with self.assertRaises(Refused):public_address('example.com',lambda *a,**k:dns(*a,**k)+[(2,1,6,'',('10.0.0.1',443))])
        self.assertEqual(public_address('example.com',dns),'93.184.216.34')
    def test_robots(self):
        self.assertEqual(robots_policy(ROBOTS,'/news/story'),2)
        with self.assertRaises(Refused):robots_policy(ROBOTS,'/private/story')
        with self.assertRaises(Refused):robots_policy(b'User-agent: *\nDisallow: /a%2fb','/news')
        with self.assertRaises(Refused):robots_policy(b'User-agent: *\nCrawl-delay: 60','/news')
    def test_gate_and_extraction(self):
        e=extract(HTML);self.assertGreater(e['extract_chars'],500)
        with self.assertRaises(Refused):extract(HTML.replace(b'<article>',b'<meta name="isAccessibleForFree" content="false"><article>'))
        with self.assertRaises(Refused):extract(b'<script type="application/ld+json">'+BODY.encode()+b'</script>')
    def test_unapproved_no_requests(self):
        self.assertEqual(Publisher(self.net(),{})(R)['status'],'unapproved_source')
        self.assertEqual(self.j.stats()['requests'],0)
    def test_retrieval_and_restart(self):
        with patch.object(self.j,'last_host',return_value=None):
            p=Publisher(self.net(),{URL:'fixture-policy'});s=p(R)
        self.assertEqual(s['status'],'candidate_text_needs_review')
        self.assertEqual(self.j.stats()['requests'],2)
        old=self.j.lookup(R);self.assertNotIn('body',old);self.assertEqual(old['sha256'],s['sha256'])
        self.assertEqual(inspect(R,'country:JA',s,Gazetteer())['state'],'insufficient_evidence')
        j=Journal(self.p,'test')
        try:
            q=Publisher(Transport(j,resolver=dns,connection=Conn),{URL:'fixture-policy'})
            self.assertEqual(q(R)['status'],'previous_evidence_metadata_only');self.assertEqual(j.stats()['requests'],2)
        finally:j.close()
    def test_reserved_budget_survives_interruption(self):
        self.j.reserve(URL,'example.com','article',100,1,1,100)
        with self.assertRaises(Refused):self.net(request_limit=1).get('https://other.example/robots.txt','robots')
        self.assertEqual(self.j.stats()['charged_bytes'],100)
    def test_redirect_denied(self):
        class Redirect(Conn):
            def getresponse(self):return Response(b'','text/html',302)
        net=Transport(self.j,resolver=dns,connection=Redirect)
        with self.assertRaisesRegex(Refused,'http_302'):net.get(URL,'article')
        self.assertEqual(self.j.stats()['requests'],1)
    def test_body_budget(self):
        net=self.net(byte_limit=2)
        with self.assertRaisesRegex(Refused,'body_limit'):net.get('https://example.com/robots.txt','robots')
        self.assertEqual(self.j.stats()['charged_bytes'],2)

    def test_dns_failure_diagnostic_no_retry(self):
        def fail(*args,**kwargs):raise socket.gaierror('synthetic resolver failure')
        net=Transport(self.j,resolver=fail,connection=Conn)
        source=Publisher(net,{URL:'fixture-policy'})(R)
        self.assertEqual(source['status'],'network_dns')
        self.assertEqual(self.j.stats()['request_outcomes'],{'network_dns':1})
        self.assertEqual(Publisher(net,{URL:'fixture-policy'})(R)['status'],'previous_evidence_metadata_only')
        self.assertEqual(self.j.stats()['requests'],1)
