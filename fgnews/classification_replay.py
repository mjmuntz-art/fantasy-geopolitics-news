"""Offline descriptive development replay; never use an independent holdout here.
Requires caller-supplied local development archives and existing development labels.
No downloads, publisher text, label writes or scoring outputs.
"""
import argparse
import csv
import io
import json
import zipfile
from collections import Counter
from .legacy_bridge import engine, geo_audit, optional_entities, relevance
from .gazetteer import Gazetteer
from .screen import screen
from .classification import classify


def run(archives, labels):
    g = Gazetteer()
    totals, articles, categories, routes = (Counter() for _ in range(4))
    outcomes, urls, ids = {}, set(), set()
    for path in sorted(archives):
        with zipfile.ZipFile(path) as z:
            members = [n for n in z.namelist() if not n.endswith('/')]
            if len(members) != 1 or z.testzip() is not None:
                raise ValueError('invalid archive')
            for line in io.TextIOWrapper(z.open(members[0]), encoding='utf8', errors='replace'):
                cols = line.rstrip('\r\n').split('\t')
                try:
                    u,seen,_,rid,themes,loc,_ = engine.parse_record(cols)
                except (ValueError, IndexError):
                    totals['parse_rejected'] += 1
                    continue
                if rid in outcomes or u in urls:
                    raise ValueError('replay requires distinct URLs and record IDs')
                urls.add(u)
                entities = (set(geo_audit.attribution(loc)) | set(optional_entities.optional_attribution(loc))) - {'country:US'}
                row = dict(title=relevance.tag(cols[26],'PAGE_TITLE') if len(cols)>26 else '',url=u,seen=seen,rid=rid,themes=themes,locs={e:[1,0] for e in entities})
                a = {d['entity']:d for d in screen(row)['decisions']}
                new = classify(row,g)
                b = {d['entity']:d for d in new['decisions']}
                assert a.keys() <= b.keys()
                totals['articles'] += 1
                totals['old_pairs'] += len(a)
                totals['new_pairs'] += len(b)
                totals['old_provisional'] += sum(d['status']=='provisional' for d in a.values())
                totals['new_provisional'] += sum(d['status']=='provisional' for d in b.values())
                totals['new_pairs_added'] += len(b.keys()-a.keys())
                totals['articles_with_review'] += any(d['route'] in ('review','priority') for d in b.values())
                articles[new['topic']] += 1
                categories.update(new['categories'].keys())
                routes.update(d['route'] for d in b.values())
                ids.update(e for e,d in b.items() if d['status']=='provisional')
                outcomes[rid] = (a,b)
    cm = {m:Counter() for m in ('old_provisional','new_provisional','new_review_queue')}
    pairs = set()
    for x in labels:
        if x['joint'] not in ('0','1'):
            totals['labels_unknown'] += 1
            continue
        k = (x['record_id'],x['entity'])
        if k in pairs or k[0] not in outcomes:
            raise ValueError('duplicate or missing labeled pair')
        pairs.add(k)
        a,b = outcomes[k[0]]; e = k[1]; truth = x['joint']=='1'
        preds = (a.get(e,{}).get('status')=='provisional',b.get(e,{}).get('status')=='provisional',b.get(e,{}).get('route') in ('priority','review'))
        for m,pred in zip(cm,preds):
            cm[m]['tp' if truth and pred else 'fn' if truth else 'fp' if pred else 'tn'] += 1
    return dict(evidence='development only; not independent qualification',totals=totals,article_topic=articles,category_counts=categories,routes=routes,provisional_entities=len(ids),development_labels=cm)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--development-labels',required=True);p.add_argument('archives',nargs='+');a=p.parse_args()
    with open(a.development_labels,newline='',encoding='utf8') as f:
        print(json.dumps(run(a.archives,csv.DictReader(f)),indent=2))
