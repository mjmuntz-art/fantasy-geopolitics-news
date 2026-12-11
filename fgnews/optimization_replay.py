"""Development-only matched comparison using existing predictions and cached extracts.
Do not supply holdout labels. No new HTTP or official points.
"""
import argparse, csv, io, json, zipfile
from collections import Counter
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from .legacy_bridge import acquire, engine, geo_audit, optional_entities, relevance
from .gazetteer import Gazetteer
from .story_index import StoryIndex
from .verification import candidates, inspect
from .optimization import plan, confusion


def replay(archives, evidence_zip, labels):
    archives=sorted(map(Path,archives)); slots=[p.name.split('.')[0] for p in archives]
    if not slots:raise ValueError('archives required')
    geo=Gazetteer(); records={}; cache={}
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
                        row=dict(title=relevance.tag(cols[26],'PAGE_TITLE') if len(cols)>26 else '',url=u,seen=seen,rid=rid,themes=themes,locs={e:[1,0] for e in entities})
                        rows.append(row);records[rid]=dict(rid=rid,url=u,slot=slot)
                idx.ingest(slot,rows)
            end=acquire.fmt(acquire.stamp(slots[-1])+timedelta(minutes=15));q=candidates(idx,slots[0],end)
            root='validation/batch_output/'
            for r in json.loads(ev.read(root+'retrieval_report.json')):
                r['url']=engine.canonical_url(r['url']);k=(r['record_id'],r['url'])
                if k in cache:raise ValueError('duplicate cache record')
                if r['status']=='candidate_text_needs_review':r['body']=ev.read(root+r['record_id']+'.txt').decode('utf8')
                cache[k]=r
            pairs={};methods=('joint_gkg','frozen_combined','expanded','joint_rule','joint_ml','strict_content')
            predictions={m:[] for m in methods}; unknown=0
            for x in labels:
                if x['joint'] not in ('0','1'):unknown+=1;continue
                k=(x['record_id'],x['entity'])
                if k in pairs:raise ValueError('duplicate label')
                pairs[k]=True;truth=x['joint']=='1';r=records[k[0]]
                for m in methods[:-1]:
                    v=x[m];pred=True if v in ('1','True') else False if v in ('0','False') else None
                    predictions[m].append((truth,pred))
                res=inspect(r,k[1],cache.get((r['rid'],r['url']),{}),geo)
                predictions['strict_content'].append((truth,res.get('role_signal') if res.get('sha256') else None))
            metrics=[]
            for b in (100,300):
                p=plan(q,b);covered=set();usable=set();statuses=Counter()
                for item in p['selected']:
                    r=item['record'];source=cache.get((r['rid'],r['url']),{'status':'cache_miss_not_retrieved'});statuses[source['status']]+=1
                    for sid,e in item['pairs']:
                        covered.add((sid,e));x=inspect(r,e,source,geo)
                        if x.get('sha256'):usable.add((sid,e))
                metrics.append(dict(budget=b,attempts=len(p['selected']),attempt_status=statuses,pairs_attempted=len(covered),entities_attempted=len({e for _,e in covered}),pairs_with_extract=len(usable),entities_with_extract=len({e for _,e in usable})))
            return dict(evidence='reused development only; archived candidate predictions, strict content replay, offline cache',known=len(pairs),unknown=unknown,comparison={m:confusion(v) for m,v in predictions.items()},queue_pairs=len(q),queue_entities=len({e for _,e in q}),metrics=metrics,official=False)
        finally:idx.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--evidence-zip',required=True);p.add_argument('--development-predictions',required=True);p.add_argument('archives',nargs='+');a=p.parse_args()
    with open(a.development_predictions,newline='',encoding='utf8') as f:print(json.dumps(replay(a.archives,a.evidence_zip,csv.DictReader(f)),indent=2))
