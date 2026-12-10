"""Manifest-backed, bounded acquisition; Python 3.11+, standard library only."""
import argparse, csv, hashlib, json, re, time, zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from engine import connect, ingest, TOPICS, parse_locations
from registry import ENTITIES
BASE='https://data.gdeltproject.org/gdeltv2/'
PAT=re.compile(r'(\d{14})\.gkg\.csv\.zip\Z')
STEP=timedelta(minutes=15)
DDL='''CREATE TABLE IF NOT EXISTS verified_slots(slot TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES batches(sha256), bytes INTEGER NOT NULL, md5 TEXT NOT NULL, verified_at TEXT NOT NULL);'''
def now(): return datetime.now(timezone.utc).isoformat()
def stamp(s):
    d=datetime.strptime(s,'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    if d.minute%15 or d.second: raise ValueError('slot must be a UTC quarter-hour')
    return d
def fmt(d): return d.strftime('%Y%m%d%H%M%S')
def expected(start,end):
    d=stamp(start); stop=stamp(end)
    if stop<=d: raise ValueError('end must be after start (exclusive)')
    while d<stop:
        yield fmt(d); d+=STEP
def parse_manifest(lines,wanted=None):
    result={}
    for line in lines:
        if isinstance(line,bytes): line=line.decode('ascii')
        p=line.split()
        if len(p)!=3: continue
        size,md5,url=p; name=url.rsplit('/',1)[-1]; m=PAT.fullmatch(name)
        if not m or (wanted is not None and m[1] not in wanted): continue
        slot=m[1]; stamp(slot)
        if not size.isdecimal() or int(size)<=0 or not re.fullmatch('[a-fA-F0-9]{32}',md5): raise ValueError('invalid manifest metadata')
        item=dict(slot=slot,name=name,bytes=int(size),md5=md5.lower())
        if slot in result and result[slot]!=item: raise ValueError('conflicting manifest entries')
        result[slot]=item
    return result
def request(url,timeout=60): return urlopen(Request(url,headers={'User-Agent':'FantasyGeopoliticsResearch/0.2'}),timeout=timeout)
def valid(path,item):
    if not path.is_file() or path.stat().st_size!=item['bytes']: return False
    with path.open('rb') as f: return hashlib.file_digest(f,'md5').hexdigest()==item['md5']
def fetch(item,folder,opener=request):
    folder.mkdir(parents=True,exist_ok=True); target=folder/item['name']; tmp=target.with_suffix('.part')
    if valid(target,item): return target,'cached'
    try:
        with opener(BASE+item['name']) as source,tmp.open('wb') as f:
            total=0
            while chunk:=source.read(1024*1024):
                total+=len(chunk)
                if total>item['bytes']: raise ValueError('archive exceeds declared length')
                f.write(chunk)
        if not valid(tmp,item): raise ValueError('manifest size/checksum mismatch')
        tmp.replace(target); return target,'downloaded'
    finally:
        tmp.unlink(missing_ok=True)
def process(db,item,folder,opener=request):
    db.executescript(DDL)
    old=db.execute('SELECT bytes,md5,sha256 FROM verified_slots WHERE slot=?',(item['slot'],)).fetchone()
    if old:
        if tuple(old[:2])!=(item['bytes'],item['md5']): raise ValueError('verified slot changed at provider; review required')
        path=folder/item['name']
        if not valid(path,item) or hashlib.sha256(path.read_bytes()).hexdigest()!=old[2]:raise ValueError('verified slot archive missing or changed; restore original raw archive')
        return {'slot':item['slot'],'status':'verified previously','sha256':old[2],'bytes':item['bytes'],'file':item['name']}
    t=time.monotonic(); path,origin=fetch(item,folder,opener)
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None: raise ValueError('ZIP CRC failed')
    with path.open('rb') as f: sha=hashlib.file_digest(f,'sha256').hexdigest()
    out=ingest(db,path)
    with db: db.execute('INSERT INTO verified_slots VALUES (?,?,?,?,?)',(item['slot'],sha,item['bytes'],item['md5'],now()))
    return {'slot':item['slot'],'origin':origin,'bytes':item['bytes'],'sha256':sha,'seconds':round(time.monotonic()-t,3),**out}
def coverage(db,slots):
    db.executescript(DDL)
    got={r[0] for r in db.execute('SELECT v.slot FROM verified_slots v JOIN batches b USING(sha256)')}
    missing=sorted(set(slots)-got)
    return {'expected':len(slots),'verified':len(slots)-len(missing),'missing':missing,'complete':not missing and bool(slots)}
def diagnostics(db):
    counts=Counter(); themes=Counter(); sources=Counter(); unknown=Counter(); eligible=0
    for url,seen,source,t,loc in db.execute('SELECT url,seen_utc,source,themes,locations FROM articles'):
        tags=json.loads(t); themes.update(tags); sources[source]+=1
        if TOPICS.intersection(tags):
            eligible+=1; counts.update(parse_locations(loc))
        for item in loc.split(';'):
            if item and not parse_locations(item):
                p=item.split('#'); unknown['|'.join(p[:1]+p[2:4]) if len(p)>=4 else 'malformed']+=1
    rows=db.execute('SELECT count(*),min(seen_utc),max(seen_utc) FROM articles').fetchone()
    return {'unique_articles':rows[0],'earliest_observation':rows[1],'latest_observation':rows[2],'candidate_topic_articles':eligible,'candidate_entity_count':len(counts),'candidate_entities':[{'entity':r['entity_id'],'name':r['name'],'observed_candidate_articles':counts[r['entity_id']]} for r in ENTITIES],'top_themes':themes.most_common(30),'top_hostnames':sources.most_common(20),'unmapped_location_tags':unknown.most_common(40),'warning':'Diagnostics for whole database, not complete-period scores. Topic/geo validity unverified; zeros only mean no observed candidate articles.'}
def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',default='research_v02.sqlite'); p.add_argument('--raw',default='raw'); p.add_argument('--report',default='acquisition_report.json'); p.add_argument('--manifest-file',help='optional saved official manifest'); p.add_argument('--retries',type=int,default=2)
    sub=p.add_subparsers(dest='cmd',required=True); sub.add_parser('latest'); x=sub.add_parser('range'); x.add_argument('start'); x.add_argument('end'); x.add_argument('--max-batches',type=int,default=8); sub.add_parser('diagnose'); a=p.parse_args()
    db=connect(a.db); db.executescript(DDL); report={'started':now(),'mode':a.cmd,'outcomes':[]}; slots=[]
    try:
        if a.cmd!='diagnose':
            wanted=None if a.cmd=='latest' else list(expected(a.start,a.end))
            if wanted is not None and (len(wanted)>a.max_batches or a.max_batches<1): raise ValueError('requested range exceeds max-batches; use smaller ranges or explicitly increase limit')
            slots=wanted or []
            manifest_name='lastupdate.txt' if a.cmd=='latest' else 'masterfilelist.txt'
            if a.manifest_file:
                with open(a.manifest_file,'rb') as f: items=parse_manifest(f,None if wanted is None else set(wanted))
            else:
                with request(BASE+manifest_name) as f: items=parse_manifest(f,None if wanted is None else set(wanted))
            if a.cmd=='latest':
                if len(items)!=1: raise ValueError('latest manifest must contain exactly one GKG archive')
                slots=sorted(items)
            for slot in slots:
                if slot not in items:
                    report['outcomes'].append({'slot':slot,'status':'not listed in manifest'}); continue
                for attempt in range(max(0,a.retries)+1):
                    try:
                        r=process(db,items[slot],Path(a.raw)); report['outcomes'].append(r); print(json.dumps(r),flush=True); break
                    except Exception as e:
                        report['outcomes'].append({'slot':slot,'attempt':attempt+1,'status':'failed','error':str(e)})
                        if attempt<a.retries: time.sleep(min(2**attempt,8))
                if len(slots)>1: time.sleep(1)
    except Exception as e: report['fatal_error']=str(e)
    report['coverage']=coverage(db,slots); report['diagnostics']=diagnostics(db); report['finished']=now()
    Path(a.report).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('mode','coverage','outcomes')},indent=2)); print('Report:',a.report)
    return int('fatal_error' in report or (a.cmd!='diagnose' and not report['coverage']['complete']))
if __name__=='__main__': raise SystemExit(main())
