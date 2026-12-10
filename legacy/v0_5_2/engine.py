"""Research-only GDELT GKG ingestion and scoring sandbox. Python 3.11+."""
import argparse, csv, hashlib, io, json, math, re, sqlite3, sys, zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.request import urlopen, Request
from zoneinfo import ZoneInfo
from registry import FIPS

STATES = set('AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split())
# Deliberately narrow first-pass topic rules; not validated against real articles.
TOPICS = {'ELECTION','GENERAL_GOVERNMENT','NEGOTIATIONS','SANCTIONS','ARMEDCONFLICT','TERROR','ECON_INFLATION','ECON_TRADE','ECON_STOCKMARKET','NATURAL_DISASTER','PROTEST','DIPLOMACY','LEGISLATION'}
SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS articles(url TEXT PRIMARY KEY, seen_utc TEXT NOT NULL, source TEXT NOT NULL, record_id TEXT NOT NULL, themes TEXT NOT NULL, locations TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(url TEXT REFERENCES articles(url) ON DELETE CASCADE, entity TEXT NOT NULL, PRIMARY KEY(url,entity));
CREATE TABLE IF NOT EXISTS batches(sha256 TEXT PRIMARY KEY, filename TEXT, rows_seen INTEGER, accepted INTEGER, rejected INTEGER, duplicates INTEGER);
CREATE INDEX IF NOT EXISTS article_time ON articles(seen_utc);
CREATE INDEX IF NOT EXISTS entity_idx ON evidence(entity);
'''
def connect(path):
    db=sqlite3.connect(path); db.executescript(SCHEMA); return db

def canonical_url(value):
    u=urlsplit(value.strip())
    if u.scheme.lower() not in ('http','https') or not u.hostname or u.username or u.password: raise ValueError('invalid article URL')
    q=[(k,v) for k,v in parse_qsl(u.query,keep_blank_values=True) if not (k.lower().startswith('utm_') or k.lower() in {'fbclid','gclid','mc_cid','mc_eid'})]
    return urlunsplit((u.scheme.lower(),u.netloc.lower(),u.path or '/',urlencode(sorted(q)),''))

def parse_locations(raw):
    found=set()
    for item in raw.split(';'):
        p=item.split('#')
        if len(p)<9 or p[0] not in {'1','2','3','4','5'}: continue
        kind, name, country, adm1=p[:4]; country=country.upper(); adm1=adm1.upper()
        if not re.fullmatch('[A-Z]{2}',country): continue
        if country=='US':
            if kind=='1': found.add('country:US')
            elif kind in {'2','3'}:
                state=adm1[2:] if adm1.startswith('US') and len(adm1)==4 else adm1
                if state in STATES: found.add('state:US-'+state)
        elif country in FIPS and kind in {'1','4','5'}: found.add(FIPS[country])
    return sorted(found)

def parse_record(row):
    if len(row)<11 or row[2]!='1': raise ValueError('not a web GKG record')
    seen=datetime.strptime(row[1],'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).isoformat()
    url=canonical_url(row[4]); source=urlsplit(url).hostname.lower().removeprefix('www.')
    themes=set(row[7].split(';')) | {x.rsplit(',',1)[0] for x in row[8].split(';') if x}
    themes.discard('')
    return url,seen,source,row[0],sorted(themes),row[10],parse_locations(row[10])

def ingest(db,path):
    path=Path(path)
    with path.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
    if db.execute('SELECT 1 FROM batches WHERE sha256=?',(digest,)).fetchone(): return {'status':'already ingested','file':path.name}
    counts=Counter()
    with zipfile.ZipFile(path) as z, db:
        members=[n for n in z.namelist() if not n.endswith('/')]
        if len(members)!=1: raise ValueError('expected single GKG member')
        with z.open(members[0]) as f:
            for line in io.TextIOWrapper(f,encoding='utf-8',errors='replace'):
                counts['rows_seen']+=1
                try: url,seen,source,rid,themes,loc,entities=parse_record(line.rstrip('\r\n').split('\t'))
                except (ValueError,IndexError): counts['rejected']+=1; continue
                old=db.execute('SELECT seen_utc,record_id FROM articles WHERE url=?',(url,)).fetchone()
                if old and tuple(old)<=(seen,rid): counts['duplicates']+=1; continue
                if old:
                    db.execute('DELETE FROM articles WHERE url=?',(url,)); counts['duplicates']+=1
                db.execute('INSERT INTO articles VALUES (?,?,?,?,?,?)',(url,seen,source,rid,json.dumps(themes),loc))
                db.executemany('INSERT INTO evidence VALUES (?,?)',[(url,e) for e in entities])
                counts['accepted']+=1
        db.execute('INSERT INTO batches VALUES (?,?,?,?,?,?)',(digest,path.name,counts['rows_seen'],counts['accepted'],counts['rejected'],counts['duplicates']))
    return {'status':'ingested','file':path.name,**{k:counts[k] for k in ('rows_seen','accepted','rejected','duplicates')}}

def period(db,start,end,tz='America/Chicago',cap=3):
    zone=ZoneInfo(tz)
    lo=datetime.combine(date.fromisoformat(start),datetime.min.time(),zone).astimezone(timezone.utc).isoformat()
    hi=datetime.combine(date.fromisoformat(end),datetime.min.time(),zone).astimezone(timezone.utc).isoformat()
    if hi<=lo: raise ValueError('end date must follow start date')
    counts=Counter(); buckets=Counter()
    for entity,seen,source,themes in db.execute('SELECT entity,seen_utc,source,themes FROM articles JOIN evidence USING(url) WHERE seen_utc>=? AND seen_utc<?',(lo,hi)):
        if entity=='country:US' or not TOPICS.intersection(json.loads(themes)): continue
        day=datetime.fromisoformat(seen).astimezone(zone).date().isoformat()
        counts[entity]+=1; buckets[entity,day,source]+=1
    capped=Counter()
    for (entity,day,source),n in buckets.items(): capped[entity]+=min(cap,n)
    return counts,capped

def compare(db,start,end,tz='America/Chicago'):
    raw,capped=period(db,start,end,tz)
    # A deliberately simple experimental model: past four equivalent windows, no lookahead.
    a=date.fromisoformat(start); b=date.fromisoformat(end); span=(b-a).days
    if span>7: raise ValueError('research scoring window must be 1–7 days')
    baseline=Counter()
    for w in range(1,5):
        r,_=period(db,str(a-timedelta(days=7*w)),str(b-timedelta(days=7*w)),tz)
        baseline.update(r)
    return [dict(entity=e,raw=raw[e],source_cap=capped[e],sqrt=round(math.sqrt(raw[e]),3),baseline_mean=baseline[e]/4,relative=round(raw[e]/max(5,baseline[e]/4),3)) for e in sorted(raw.keys()|baseline.keys(),key=lambda e:(-raw[e],e))]

def fetch_latest(folder):
    base='https://data.gdeltproject.org/gdeltv2/'
    with urlopen(Request(base+'lastupdate.txt',headers={'User-Agent':'FantasyGeopoliticsResearch/0.1'}),timeout=30) as f: lines=f.read().decode().splitlines()
    candidates=[s.split() for s in lines if s.strip() and s.split()[-1].endswith('.gkg.csv.zip')]
    if len(candidates)!=1: raise RuntimeError('could not identify GKG batch')
    size,md5,url=candidates[0]; name=url.rsplit('/',1)[-1]
    if not re.fullmatch(r'\d{14}\.gkg\.csv\.zip',name): raise ValueError('unexpected archive name')
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True); target=folder/name
    with urlopen(base+name,timeout=60) as f: data=f.read()
    if len(data)!=int(size) or hashlib.md5(data).hexdigest().lower()!=md5.lower(): raise ValueError('batch integrity mismatch')
    target.write_bytes(data); return target

def main():
    p=argparse.ArgumentParser(); p.add_argument('--db',default='research.sqlite'); sub=p.add_subparsers(dest='cmd',required=True)
    x=sub.add_parser('ingest'); x.add_argument('files',nargs='+')
    x=sub.add_parser('fetch'); x.add_argument('--folder',default='raw')
    x=sub.add_parser('score'); x.add_argument('start'); x.add_argument('end'); x.add_argument('--tz',default='America/Chicago'); x.add_argument('--output')
    a=p.parse_args(); db=connect(a.db)
    if a.cmd=='fetch': print(json.dumps(ingest(db,fetch_latest(a.folder)),indent=2))
    elif a.cmd=='ingest':
        for f in sorted(a.files): print(json.dumps(ingest(db,f)))
    else:
        result=compare(db,a.start,a.end,a.tz)
        if a.output:
            with open(a.output,'w',newline='') as f:
                writer=csv.DictWriter(f,fieldnames=['entity','raw','source_cap','sqrt','baseline_mean','relative']); writer.writeheader(); writer.writerows(result)
        print(json.dumps(result,indent=2))
if __name__=='__main__': main()
