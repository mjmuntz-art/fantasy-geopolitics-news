"""V0.4 experimental headline/metadata classifier. No official points or full-text claims."""
import argparse,csv,hashlib,html,io,json,re,zipfile,unicodedata
from collections import Counter,defaultdict
from pathlib import Path
from engine import parse_record, TOPICS
from geo_audit import attribution,slug,mentions
from optional_entities import OPTIONAL,draft_pool,optional_attribution
from registry import BY_ID
US='country:US'; DC='district:US-DC'
POL=r'\b(election\w*|vote\w*|government|governor\w*|mayor\w*|(?:city|district|dc|d\.c\.) council|parliament|congress|senat\w*|lawmakers|legislation|law\b|policy|policies|minister\w*|president\w*|diploma\w*|sanction\w*|tariff\w*|treaty|court|ruling|regulation\w*|statehood|cabinet|politic\w*|protest\w*|white house|capitol hill|administration|budget|federal reserve|supreme court|shutdown|deport\w*|trump|putin)\b'
ECON=r'\b(econom\w*|inflation|interest rates?|trade\b|tariff\w*|unemployment|jobs report|central bank|gdp|recession|currency|tax\w*|wage\w*|strike\b|investment\w*|redundancies|fuel shortage|debt\b|stock market|gasification|digital euro)\b'
MAJOR=r'\b(war|ceasefire|invasion|earthquake|hurricane|flood\w*|wildfire\w*|outbreak|pandemic|cyberattack\w*|refugee\w*|humanitarian|military|missile\w*|armed conflict|terror\w*|peace talks)\b'
ENTERTAIN=r'\b(football|basketball|baseball|cricket|soccer|nfl|nba|nhl|mlb|bowling|seamer|touchdown|movie|film|actor|actress|celebrity|cookbook\w*|recipe\w*|christmas castles|nativity cribs|avengers|thriller|netflix|air date|reality show|retiring from comedy)\b'
DC_LOCAL=r'\b(mayor|city council|district council|statehood|d\.c\. council|dc council|district residents|d\.c\. residents|dc residents|metro\b|local housing|district budget|district schools|local government|district government|public safety|local election|home rule|district infrastructure|district police|fund dc projects|fund d\.c\. projects)\b'
FEDERAL=r'\b(congress|senat\w*|white house|capitol hill|federal reserve|supreme court|fbi|doj|trump|president\w*|federal budget|us lawmakers|u\.s\. lawmakers|federal government|government shutdown|house interview)\b'
DC_NAME=r'\b(washington\s*,?\s*d\.?\s*c\.?|district of columbia|d\.c\.|dc)\b'
HOST=r'\b(?:in|at|from|to)\s+(?:the\s+)?(?:{alias})\b'
ALIASES={'country:UK':['britain','british','u.k.','uk','england','scotland','wales','northern ireland'],'country:RS':['russian','russians'],'country:UP':['ukrainian','ukrainians'],'country:CH':['chinese'],'country:JA':['japanese'],'country:IS':['israeli'],'country:IR':['iranian'],'country:IN':['indian'],'country:AS':['australian'],'country:CA':['canadian'],'country:FR':['french'],'country:GM':['german'],'country:IT':['italian'],'country:KS':['south korean'],'country:KN':['north korean'],'country:AE':['uae','emirati'],'country:VT':['vatican','holy see','pope'],'country:US':['u.s.','us','american','america'],'other:TW':['taiwanese','taiwan'],'territory:PR':['puerto rican','puerto rico'],'district:US-DC':['washington dc','washington d.c.','district of columbia','dc','d.c.']}
# Exact title + matching explicit wire attribution is a conservative candidate, not proof.
WIRE=r'\b(associated press|reuters|agence france.presse|press association|aap)\b'
def norm(s):
    s=unicodedata.normalize('NFKC',html.unescape(s)).casefold(); return ' '.join(re.findall(r'[^\W_]+',s,flags=re.UNICODE))
def has(p,s): return bool(re.search(p,s,re.I))
def tag(extra,key):
    m=re.search(r'<'+key+r'>(.*?)</'+key+r'>',extra,re.S);return html.unescape(m[1]).strip() if m else ''
def load(archives):
    docs={}; total=reject=0; manifests=[]
    for path in sorted(map(Path,archives)):
        manifests.append({'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        with zipfile.ZipFile(path) as z:
            members=[n for n in z.namelist() if not n.endswith('/')]
            if len(members)!=1 or z.testzip() is not None: raise ValueError('invalid archive')
            for line in io.TextIOWrapper(z.open(members[0]),encoding='utf-8',errors='replace'):
                total+=1; row=line.rstrip('\r\n').split('\t')
                try: url,seen,source,rid,themes,loc,_=parse_record(row)
                except (ValueError,IndexError): reject+=1;continue
                extra=row[26] if len(row)>26 else ''; d=dict(url=url,seen=seen,source=source,id=rid,themes=themes,loc=loc,title=tag(extra,'PAGE_TITLE'),author=tag(extra,'PAGE_AUTHORS'))
                if url not in docs or (seen,rid)<(docs[url]['seen'],docs[url]['id']): docs[url]=d
    return sorted(docs.values(),key=lambda d:(d['seen'],d['id'])),dict(input_rows=total,rejected=reject,archives=manifests)
def topic(d):
    t=d['title']; baseline=bool(TOPICS.intersection(d['themes'])); kinds=[k for k,p in [('politics',POL),('economics',ECON),('major_events',MAJOR)] if has(p,t)]
    entertainment=has(ENTERTAIN,t)
    # Mixed topics remain reviewable; no title is not a negative label.
    decision='candidate' if kinds and not entertainment else 'review' if (kinds or baseline or not t) else 'low_signal'
    return dict(topic_baseline=int(baseline),title_topics='|'.join(kinds),entertainment_signal=int(entertainment),topic_status=decision)
def names(e):
    name=(BY_ID[e]['name'] if e in BY_ID else OPTIONAL[e]['name']); return [name,*ALIASES.get(e,[])]
def match(alias,t):
    a=norm(alias); return bool(a and re.search(r'(?<!\w)'+re.escape(a)+r'(?!\w)',norm(t)))
ALIAS_PATTERNS={e:re.compile(r'(?<!\w)(?:'+ '|'.join(re.escape(norm(a)) for a in names(e) if norm(a))+r')(?!\w)') for e in [US,*[x['entity_id'] for x in draft_pool(OPTIONAL)]]}
def geo(d):
    base=attribution(d['loc']); ext=optional_attribution(d['loc']); feats={**base,**ext}; result=[]; title=d['title']; federal=has(FEDERAL,title)
    # Retain all metadata pairs, including reference-only US. For named title entities
    # absent from metadata, add review signals, never silently award points.
    normalized=norm(title)
    title_hits={e for e,p in ALIAS_PATTERNS.items() if p.search(normalized)}
    # US abbreviation is ambiguous with pronoun; do not infer reference solely from 'us'.
    if US not in feats and not (has(r'\b(United States|U\.S\.|USA|America|American)\b',title) or re.search(r'\bUS\b',title)): title_hits.discard(US)
    for e in sorted(set(feats)|title_hits):
        f=feats.get(e,{}); direct=e in title_hits; local=False; role='review'; jurisdiction='unresolved'; reason='metadata_only_or_missing_context'
        if e==US: role='reference_only'; jurisdiction='national_reference'; reason='US_not_draftable'
        elif e==DC:
            local=has(DC_LOCAL,title) and (direct or has(DC_NAME,title))
            if local and e in feats: role='candidate'; jurisdiction='district_local';reason='district_name_and_local_cue'
            elif federal and not local: role='host_or_federal_candidate';jurisdiction='national_reference';reason='federal_headline_without_district_local_cue'
            else: reason='district_local_relevance_unresolved'
        elif e in ('country:GG','state:US-GA') and {'country:GG','state:US-GA'}<=set(feats)|title_hits and direct:
            reason='ambiguous_georgia'
        elif e=='state:US-WA' and direct and (federal or has(DC_NAME,title)):
            reason='ambiguous_washington'
        elif direct and e in feats:
            # Host-only cannot be proved from title preposition; abstain instead.
            host=any(has(HOST.format(alias=re.escape(a)),title) for a in names(e) if len(a)>3)
            if host: reason='possible_host_or_affected_location';jurisdiction='unresolved'
            else: role='candidate';jurisdiction='state' if e.startswith('state:') else 'territory' if e.startswith('territory:') else 'entity_subject';reason='title_name_and_metadata'
        elif direct: reason='title_only_possible_missing_mapping'
        result.append(dict(entity=e,metadata=int(e in feats),title_match=int(direct),early_or_repeated=int(f.get('early_or_repeated',False)),role=role,jurisdiction=jurisdiction,reason=reason))
    return result

def dedup(docs):
    title_groups=defaultdict(list);slug_groups=defaultdict(list)
    for d in docs:
        key=norm(d['title']); s=slug(d['url'])
        if len(key.split())>=6: title_groups[key].append(d)
        if s: slug_groups[s].append(d)
    groups=[]; wire_ids={}; flagged=set()
    for method,table in [('exact_title',title_groups),('slug',slug_groups)]:
        for k,ds in sorted(table.items()):
            if len({d['source'] for d in ds})<2: continue
            gid=hashlib.sha256((method+'|'+k).encode()).hexdigest()[:20]; flagged.update(d['id'] for d in ds)
            groups.append(dict(group_id=gid,method=method,key=k,records=[{x:d[x] for x in ('id','title','author','source','url')} for d in ds]))
            if method=='exact_title':
                bywire=defaultdict(list)
                for d in ds:
                    m=re.search(WIRE,d['author'],re.I)
                    if m: bywire[norm(m[1])].append(d)
                for w,ws in bywire.items():
                    if len({d['source'] for d in ws})>=2:
                        wid=hashlib.sha256((gid+'|'+w).encode()).hexdigest()[:20]
                        for d in ws:wire_ids[d['id']]=wid
    return groups,wire_ids,flagged

def csvwrite(p,rows,fields=None):
    with Path(p).open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields or list(rows[0])); w.writeheader();w.writerows(rows)
def audit(archives,out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True); docs,meta=load(archives);groups,wire,flagged=dedup(docs)
    article=[];pairs=[]; counts=Counter(); unique=defaultdict(set); roles=Counter(); totals=Counter()
    for d in docs:
        t=topic(d); a=dict(record_id=d['id'],title=d['title'],author=d['author'],url=d['url'],source=d['source'],seen=d['seen'],**t,duplicate_flag=int(d['id'] in flagged),wire_candidate_group=wire.get(d['id'],''));article.append(a)
        for g in geo(d):
            e=g['entity']; combined=e!=US and t['topic_status']=='candidate' and g['role']=='candidate'; roles[g['role']]+=1
            if combined: counts[e]+=1;unique[e].add(wire.get(d['id'],'record:'+d['id']))
            if t['topic_baseline'] and g['metadata'] and e!=US: totals[e]+=1
            pairs.append(dict(record_id=d['id'],**g,topic_status=t['topic_status'],combined_candidate=int(combined),wire_candidate_group=wire.get(d['id'],'')))
    pool=draft_pool(OPTIONAL); ranking=[dict(entity_id=r['entity_id'],name=r['name'],baseline_metadata=totals[r['entity_id']],combined_candidate=counts[r['entity_id']],wire_collapsed_candidate=len(unique[r['entity_id']])) for r in pool]
    csvwrite(out/'articles.csv',article);csvwrite(out/'article_entity_decisions.csv',pairs);csvwrite(out/'entity_comparison.csv',ranking);(out/'duplicate_review_groups.json').write_text(json.dumps(groups,ensure_ascii=False,indent=2))
    report={**meta,'unique_articles':len(docs),'headlines_available':sum(bool(d['title']) for d in docs),'authors_available':sum(bool(d['author']) for d in docs),'baseline_topic_articles':sum(a['topic_baseline'] for a in article),'headline_topic_status':dict(Counter(a['topic_status'] for a in article)),'roles':dict(roles),'draft_pool_base':len(draft_pool()),'draft_pool_expanded':len(pool),'baseline_draftable_pairs':sum(totals.values()),'combined_candidate_pairs':sum(counts.values()),'wire_collapsed_pairs':sum(map(len,unique.values())),'combined_entities':len(counts),'duplicate_groups_by_signal':dict(Counter(g['method'] for g in groups)),'duplicate_flagged_articles':len(flagged),'wire_candidate_groups':len(set(wire.values())),'wire_candidate_articles':len(wire),'dc':next(r for r in ranking if r['entity_id']==DC),'official_points':False,'limitations':['English headline heuristic; mixed topics and missing titles require review.','Candidate associations, not verified relevance. Preposition/host detection abstains even for potentially affected entities.','Exact headline and wire byline are evidence of likely syndication, not article-body verification.','No full-text truth or representative independent labels; do not interpret reductions as accuracy.','Provider first-seen timestamps are not publication timestamps.']}
    (out/'report.json').write_text(json.dumps(report,indent=2)); return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archives',nargs='+');p.add_argument('--out',default='v04_audit');a=p.parse_args();print(json.dumps(audit(a.archives,a.out),indent=2))
