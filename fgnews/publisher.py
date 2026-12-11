"""Explicitly approved source adapter. Research diagnostics only."""
from datetime import datetime,timezone
from hashlib import sha256
from .publisher_transport import endpoint,robots_policy,Refused
from .publisher_extract import extract
from .legacy_bridge import acquire

class Publisher:
    def __init__(self,transport,approved):
        # Caller reviews terms for each exact URL. No discovery or arbitrary URL fetching.
        self.net=transport;self.journal=transport.journal;self.approved=dict(approved);self.robots={}
        for url,policy in self.approved.items():
            endpoint(url)
            if not isinstance(policy,str) or not policy:raise ValueError('missing source policy identifier')
    def __call__(self,r):
        url=r['url'];policy=self.approved.get(url)
        source=dict(status='unapproved_source',checked_at=datetime.now(timezone.utc).isoformat(),record_id=r['rid'],url=url)
        if not policy:return source
        acquire.stamp(r['slot'])
        old=self.journal.lookup(r)
        if old is not None:return dict(source,status='previous_evidence_metadata_only')
        source['policy_id']=policy
        try:
            host,path=endpoint(url)
            if host not in self.robots:self.robots[host]=self.net.get('https://'+host+'/robots.txt','robots')
            rules=self.robots[host];source['robots_sha256']=sha256(rules).hexdigest()
            delay=robots_policy(rules,path)
            data=self.net.get(url,'article',delay)
            source['html_sha256']=sha256(data).hexdigest()
            try:
                strict=extract(data,adaptive=False)
                source['strict_extract_status']='candidate_text_needs_review'
                source['strict_extract_chars']=strict['extract_chars']
            except Refused as e:
                source['strict_extract_status']=str(e);source['strict_extract_chars']=0
            source.update(extract(data),status='candidate_text_needs_review')
        except Refused as e:source['status']=str(e)
        except (OSError,ValueError,RuntimeError):source['status']='retrieval_error'
        source['checked_at']=datetime.now(timezone.utc).isoformat()
        self.journal.record(r,source)
        return source
