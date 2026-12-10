"""Non-production geographic attribution audit for GKG 2.1 archives.
No article text claims: offsets and URL slugs are proxies only.
"""
import argparse, csv, hashlib, io, json, re, sqlite3, zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit
from engine import parse_record, parse_locations, TOPICS, STATES
from registry import BY_ID, FIPS, ENTITIES

RULES = ('all_mapped','explicit_only','early_or_repeated')

def mentions(raw):
    for tag in raw.split(';'):
        if not tag: continue
        p=tag.split('#')
        if len(p)!=9 or p[0] not in {'1','2','3','4','5'}:
            yield {'status':'malformed','tag':tag}; continue
        kind,name,cc,adm=p[:4]
        cc,adm=cc.upper(),adm.upper()
        # Require documented country prefix for state tags; no automatic US rollup.
        entity=None
        if cc=='US':
            if kind=='1': entity='country:US'
            elif kind in {'2','3'} and adm.startswith('US') and adm[2:] in STATES:
                entity='state:US-'+adm[2:]
        elif kind in {'1','4','5'}: entity=FIPS.get(cc)
        try: offset=int(p[8]); offset=offset if offset>=0 else None
        except ValueError: offset=None
        yield {'status':'mapped' if entity else 'outside_pool_or_unmapped','entity':entity,'kind':kind,'name':name,'cc':cc,'adm':adm,'offset':offset}

def attribution(raw):
    grouped=defaultdict(list)
    for m in mentions(raw):
        if m.get('entity'): grouped[m['entity']].append(m)
    result={}
    for e,ms in grouped.items():
        offsets=sorted({m['offset'] for m in ms if m['offset'] is not None})
        explicit=any(m['kind']==('2' if e.startswith('state:') else '1') for m in ms)
        result[e]={'explicit':explicit,'distinct_offsets':len(offsets),'first_offset':min(offsets) if offsets else None,'names':sorted({m['name'] for m in ms}),'all_mapped':True,'explicit_only':explicit,'early_or_repeated':bool(offsets and (offsets[0]<=600 or len(offsets)>=2))}
    return result

def slug(url):
    # Exact long token sequence across different hosts is a review signal, not proof.
    parts=[unquote(p).lower() for p in urlsplit(url).path.split('/') if p]
    cand=[]
    for p in parts:
        p=re.sub(r'\.(html?|aspx|cms|php)$','',p)
        p=re.sub(r'(?:-article)?[_-][0-9a-f]{8}-[0-9a-f-]{27,}$','',p)
        p=re.sub(r'[-_][0-9]{5,}$','',p)
        tokens=re.findall(r'[a-z0-9]+',p)
        if len(tokens)>=7: cand.append(' '.join(tokens))
    return max(cand,key=len,default='')

def audit(archives,out):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    docs={}; statuses=Counter(); unknown=Counter(); input_rows=0; rejects=0; archive_info=[]
    for path in sorted(map(Path,archives)):
        archive_info.append({'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        with zipfile.ZipFile(path) as z:
            members=[n for n in z.namelist() if not n.endswith('/')]
            if len(members)!=1 or z.testzip() is not None: raise ValueError('invalid GKG archive')
            with z.open(members[0]) as f:
                for line in io.TextIOWrapper(f,encoding='utf-8',errors='replace'):
                    input_rows+=1
                    try: url,seen,source,rid,themes,loc,old=parse_record(line.rstrip('\r\n').split('\t'))
                    except (ValueError,IndexError): rejects+=1; continue
                    doc=(seen,rid,url,source,themes,loc,old)
                    if url not in docs or doc[:2]<docs[url][:2]: docs[url]=doc
    eligible=0; counts={r:Counter() for r in RULES}; all_counts=Counter(); groups=defaultdict(list); rows=[]; diffs=[]; neg=[]
    for seen,rid,url,source,themes,loc,old in sorted(docs.values()):
        geo=attribution(loc); topics=sorted(TOPICS.intersection(themes)); good=bool(topics)
        eligible+=good; all_counts.update(geo.keys())
        if set(old)!=set(geo): diffs.append({'url':url,'old':old,'new':sorted(geo)})
        for m in mentions(loc):
            statuses[m['status']]+=1
            if m['status']=='outside_pool_or_unmapped': unknown[(m['cc'],m['adm'],m['kind'],m['name'])]+=1
        key=slug(url)
        if key: groups[key].append((url,source,good))
        for entity,feat in geo.items():
            if good:
                for rule in RULES:
                    if feat[rule]: counts[rule][entity]+=1
            rows.append({'record_id':rid,'url':url,'source':source,'entity':entity,'name':BY_ID[entity]['name'],'topic_candidate':int(good),'matched_themes':'|'.join(topics),'explicit':int(feat['explicit']),'distinct_offsets':feat['distinct_offsets'],'first_offset':feat['first_offset'],'location_names':'|'.join(feat['names']),'early_or_repeated':int(feat['early_or_repeated'])})
        if not geo or not good: neg.append({'record_id':rid,'url':url,'source':source,'entity':'','name':'','topic_candidate':int(good),'matched_themes':'|'.join(topics),'explicit':'','distinct_offsets':'','first_offset':'','location_names':'','early_or_repeated':''})
    candidates=[{'slug':k,'urls':[u for u,s,g in a],'distinct_hosts':len({s for u,s,g in a}),'topic_candidate_urls':sum(g for u,s,g in a)} for k,a in groups.items() if len({s for u,s,g in a})>1]
    candidates.sort(key=lambda a:(-len(a['urls']),a['slug']))
    def write(name,data,fields):
        with (out/name).open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(data)
    results=[{'entity':r['entity_id'],'name':r['name'],'kind':r['kind'],'all_articles':all_counts[r['entity_id']],**{k:counts[k][r['entity_id']] for k in RULES}} for r in ENTITIES]
    write('entity_rule_comparison.csv',results,list(results[0]))
    pair_fields=['record_id','url','source','entity','name','topic_candidate','matched_themes','explicit','distinct_offsets','first_offset','location_names','early_or_repeated']
    write('article_entity_evidence.csv',rows,pair_fields)
    # Deterministic stratified sample; independent full text labels not supplied.
    strata=defaultdict(list)
    for r in rows:
        if r['topic_candidate']:
            strata[('state' if r['entity'].startswith('state:') else 'country',r['explicit'],r['early_or_repeated'])].append(r)
    sample=[]
    for key,items in sorted(strata.items()):
        for r in sorted(items,key=lambda r:hashlib.sha256((r['url']+'|'+r['entity']).encode()).hexdigest())[:12]:
            sample.append({**r,'stratum':str(key),'article_topic_label':'','entity_relevance_label':'','review_notes':''})
    for r in sorted(neg,key=lambda r:hashlib.sha256(r['url'].encode()).hexdigest())[:24]: sample.append({**r,'stratum':'negative_control','article_topic_label':'','entity_relevance_label':'','review_notes':''})
    write('review_sample.csv',sample,pair_fields+['stratum','article_topic_label','entity_relevance_label','review_notes'])
    write('unmapped_tags.csv',[dict(cc=k[0],adm=k[1],kind=k[2],name=k[3],mentions=v) for k,v in unknown.most_common()],['cc','adm','kind','name','mentions'])
    (out/'suspected_duplicate_groups.json').write_text(json.dumps(candidates,indent=2))
    report={'archives':archive_info,'input_rows':input_rows,'unique_articles':len(docs),'rejected_rows':rejects,'candidate_topic_articles':eligible,'mapped_article_entity_pairs':len(rows),'distinct_entities_all':len(all_counts),'mention_status_counts':dict(statuses),'rules':{k:{'pairs':sum(v.values()),'entities':len(v),'countries':sum(e.startswith('country:') for e in v),'states':sum(e.startswith('state:') for e in v)} for k,v in counts.items()},'v02_mapping_disagreements':diffs,'suspected_cross_host_slug_groups':len(candidates),'urls_in_groups':sum(len(c['urls']) for c in candidates),'review_sample_rows':len(sample),'limitations':['No full article text labels or independent geocoding truth; rules are experiments, not approved scoring.','Cross-host slug similarity is only a duplicate review signal.','Unknown provider codes are not automatically added to the draft pool.','Sample is intentionally stratified; unweighted precision is not a population estimate.']}
    (out/'geo_audit_report.json').write_text(json.dumps(report,indent=2)); return report

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('archives',nargs='+'); p.add_argument('--out',default='geo_audit'); a=p.parse_args(); print(json.dumps(audit(a.archives,a.out),indent=2))
