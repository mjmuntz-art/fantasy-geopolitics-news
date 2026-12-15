"""Descriptive development archive replay only; no independent labels or official scoring."""
import argparse
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
from collections import Counter
from .legacy_bridge import acquire, engine, geo_audit, optional_entities, relevance
from .story_index import StoryIndex
from datetime import timedelta


def run(archives):
    archives=sorted(map(Path,archives));slots=[p.name.split('.')[0] for p in archives]
    if not slots:raise ValueError('development archives required')
    rejected=0
    with TemporaryDirectory() as temp:
        idx=StoryIndex(Path(temp)/'research.sqlite',slots[0])
        try:
            for slot,path in zip(slots,archives):
                rows=[]
                with zipfile.ZipFile(path) as z:
                    members=[n for n in z.namelist() if not n.endswith('/')]
                    if len(members)!=1 or z.testzip() is not None:raise ValueError('invalid archive')
                    for line in io.TextIOWrapper(z.open(members[0]),encoding='utf8',errors='replace'):
                        cols=line.rstrip('\r\n').split('\t')
                        try:u,seen,_,rid,themes,loc,_=engine.parse_record(cols)
                        except (ValueError,IndexError):rejected+=1;continue
                        entities=(set(geo_audit.attribution(loc))|set(optional_entities.optional_attribution(loc)))-{'country:US'}
                        rows.append(dict(title=relevance.tag(cols[26],'PAGE_TITLE') if len(cols)>26 else '',url=u,seen=seen,rid=rid,themes=themes,locs={e:[1,0] for e in entities}))
                idx.ingest(slot,rows)
            end=acquire.fmt(acquire.stamp(slots[-1])+timedelta(minutes=15));report=idx.review(slots[0],end)
            decisions=[json.loads(x[0])['decisions'] for x in idx.db.execute('SELECT decision FROM members')]
            queued=[d for ds in decisions for d in ds if d['route'] in ('priority','review')]
            links=dict(idx.db.execute('SELECT reason,count(*) FROM links GROUP BY reason'))
            return dict(evidence='development metadata only; no duplicate ground truth',start=slots[0],end=end,parse_rejected=rejected,**idx.stats(),review_links=links,article_review_pairs=len(queued),articles_routed=sum(any(d['route'] in ('priority','review') for d in ds) for ds in decisions),story_review_pairs=len(report['items']),representative_urls=len({d['representative_url'] for d in report['items']}),story_review_routes=dict(Counter(d['route'] for d in report['items'])),official=False)
        finally:idx.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('archives',nargs='+');a=p.parse_args();print(json.dumps(run(a.archives),indent=2))
