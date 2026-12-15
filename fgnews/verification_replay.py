"""Offline development replay. Cache misses are not publisher failures."""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
from datetime import timedelta
from .legacy_bridge import acquire, engine, geo_audit, optional_entities, relevance
from .story_index import StoryIndex
from .verification import candidates, run


def replay(archives, evidence_zip, budgets=(100,300)):
    archives=sorted(map(Path,archives)); slots=[p.name.split('.')[0] for p in archives]
    if not slots:raise ValueError('development archives required')
    with TemporaryDirectory() as temp, zipfile.ZipFile(evidence_zip) as ev:
        idx=StoryIndex(Path(temp)/'index.sqlite',slots[0])
        try:
            for slot,path in zip(slots,archives):
                rows=[]
                with zipfile.ZipFile(path) as z:
                    members=[n for n in z.namelist() if not n.endswith('/')]
                    if len(members)!=1 or z.testzip() is not None:raise ValueError('invalid archive')
                    for line in io.TextIOWrapper(z.open(members[0]),encoding='utf8',errors='replace'):
                        cols=line.rstrip('\r\n').split('\t')
                        u,seen,_,rid,themes,loc,_=engine.parse_record(cols)
                        entities=(set(geo_audit.attribution(loc))|set(optional_entities.optional_attribution(loc)))-{'country:US'}
                        rows.append(dict(title=relevance.tag(cols[26],'PAGE_TITLE') if len(cols)>26 else '',url=u,seen=seen,rid=rid,themes=themes,locs={e:[1,0] for e in entities}))
                idx.ingest(slot,rows)
            end=acquire.fmt(acquire.stamp(slots[-1])+timedelta(minutes=15));q=candidates(idx,slots[0],end)
            root='validation/batch_output/'
            cached={}
            for r in json.loads(ev.read(root+'retrieval_report.json')):
                key=(r['record_id'],engine.canonical_url(r['url']))
                if key in cached:raise ValueError('duplicate cached record')
                if r['status']=='candidate_text_needs_review':
                    r['body']=ev.read(root+r['record_id']+'.txt').decode('utf8')
                r['url']=key[1];cached[key]=r
            def fetch(r):return cached.get((r['rid'],r['url']),{'status':'cache_miss_not_retrieved'})
            metrics=[]
            for b in budgets:
                out=run(q,fetch,budget=b)
                rows=out['results'];attempted=[r for r in rows if r['attempted']];extracted=[r for r in rows if r.get('sha256')]
                metrics.append(dict(budget=b,attempts=len(out['attempts']),attempt_status=dict(Counter(a['status'] for a in out['attempts'])),pairs_attempted=len(attempted),entities_attempted=len({r['entity'] for r in attempted}),pairs_with_extract=len(extracted),entities_with_extract=len({r['entity'] for r in extracted}),role_signals=sum(r['role_signal'] for r in extracted),freshness=dict(Counter(r['freshness'] for r in extracted))))
            return dict(evidence='reused nonrepresentative development cache; no new HTTP',queue_pairs=len(q),queue_entities=len({k[1] for k in q}),cached_records=len(cached),cached_extracts=sum('body' in x for x in cached.values()),metrics=metrics,official=False)
        finally:idx.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--evidence-zip',required=True);p.add_argument('--budgets',nargs='+',type=int,default=[100,300]);p.add_argument('archives',nargs='+');a=p.parse_args();print(json.dumps(replay(a.archives,a.evidence_zip,a.budgets),indent=2))
