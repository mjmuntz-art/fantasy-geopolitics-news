"""Optional entity discovery and pre-draft selection, separate from frozen v0.3 ingestion."""
import argparse, csv, io, json, zipfile
from collections import defaultdict
from pathlib import Path
from engine import parse_record, TOPICS
from geo_audit import mentions, attribution
from registry import ENTITIES
OPTIONAL = {
    'district:US-DC': {'name':'Washington, D.C.','kind':'federal district','codes':'US/USDC'},
    'territory:PR': {'name':'Puerto Rico','kind':'US territory','codes':'RQ; US/USPR'},
    'other:TW': {'name':'Taiwan','kind':'self-governing entity','codes':'TW'},
}
VATICAN='country:VT'
def draft_pool(enabled=(), include_vatican=True):
    enabled=set(enabled)
    if not enabled <= OPTIONAL.keys(): raise ValueError('Unknown optional entity')
    return [dict(r) for r in ENTITIES if r['entity_id']!='country:US' and (include_vatican or r['entity_id']!=VATICAN)]+[dict(entity_id=e,**OPTIONAL[e]) for e in OPTIONAL if e in enabled]

def optional_attribution(raw):
    groups=defaultdict(list)
    for m in mentions(raw):
        if m['status']=='malformed': continue
        cc,adm,k=m['cc'],m['adm'],m['kind']; e=None
        if cc=='US' and adm=='USDC' and k in {'2','3'}: e='district:US-DC'
        elif (cc=='RQ' and k in {'1','4','5'}) or (cc=='US' and adm=='USPR' and k in {'2','3'}): e='territory:PR'
        elif cc=='TW' and k in {'1','4','5'}: e='other:TW'
        if e: groups[e].append(m)
    return {e:{'all_mapped':True,'explicit_only':any(m['kind'] in {'1','2'} for m in ms),'early_or_repeated':bool((off:={m['offset'] for m in ms if m['offset'] is not None}) and (min(off)<=600 or len(off)>=2)), 'tag_count':len(ms)} for e,ms in groups.items()}

def audit_optional(archives,out):
    docs={}
    for path in sorted(map(Path,archives)):
        with zipfile.ZipFile(path) as z:
            names=[n for n in z.namelist() if not n.endswith('/')]
            if len(names)!=1 or z.testzip() is not None: raise ValueError('invalid GKG archive')
            with z.open(names[0]) as f:
                for line in io.TextIOWrapper(f,encoding='utf-8',errors='replace'):
                    try: url,seen,source,rid,themes,loc,old=parse_record(line.rstrip('\r\n').split('\t'))
                    except (ValueError,IndexError): continue
                    doc=(seen,rid,url,source,themes,loc)
                    if url not in docs or doc[:2]<docs[url][:2]: docs[url]=doc
    ids=[*OPTIONAL,VATICAN]; results={e:dict(entity_id=e,name=(OPTIONAL[e]['name'] if e in OPTIONAL else 'Holy See (Vatican City)'),all_articles=0,topic_candidate_articles=0,explicit_only=0,early_or_repeated=0,also_US=0,also_China=0) for e in ids}; evidence=[]
    for seen,rid,url,source,themes,loc in sorted(docs.values()):
        base=attribution(loc); extra=optional_attribution(loc); good=bool(TOPICS.intersection(themes)); features={**extra,**({VATICAN:base[VATICAN]} if VATICAN in base else {})}
        for e,feat in features.items():
            r=results[e]; r['all_articles']+=1; r['topic_candidate_articles']+=good; r['explicit_only']+=good and feat['explicit_only']; r['early_or_repeated']+=good and feat['early_or_repeated']; r['also_US']+=good and 'country:US' in base; r['also_China']+=good and 'country:CH' in base
            evidence.append(dict(record_id=rid,entity_id=e,url=url,source=source,topic_candidate=int(good),explicit_only=int(feat['explicit_only']),early_or_repeated=int(feat['early_or_repeated']),also_US=int('country:US' in base),also_China=int('country:CH' in base)))
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    for name,rows in [('optional_entity_counts.csv',list(results.values())),('optional_article_evidence.csv',evidence)]:
        if rows:
            with (out/name).open('w',newline='',encoding='utf-8') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    report={'unique_articles':len(docs),'standard_pool':len(draft_pool()),'expanded_pool':len(draft_pool(OPTIONAL)), 'results':list(results.values()),'limitations':['Optional mappings are research candidates; no independent article relevance labels.','No changes to v0.3 ingestion or scoring. Teacher toggles are a local draft-pool function, not a deployed website.','Counts are metadata associations, not official fantasy points.']}
    (out/'optional_report.json').write_text(json.dumps(report,indent=2));return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archives',nargs='+');p.add_argument('--out',default='optional_audit');a=p.parse_args();print(json.dumps(audit_optional(a.archives,a.out),indent=2))
