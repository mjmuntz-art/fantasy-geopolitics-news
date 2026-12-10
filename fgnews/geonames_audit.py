"""Bounded GeoNames snapshot audit. Recognition research only.
Source data: GeoNames, https://www.geonames.org/, CC BY 4.0.
No publisher requests, data uploads, or scoring.
"""
import argparse
from collections import Counter
from hashlib import sha256
import http.client
import io
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import time
import zipfile
from .gazetteer import Gazetteer, ISO, STATES, POOL, BLOCKED, US, entity_for, tokens
from .classification import classify

HOST='download.geonames.org'
FILES={'cities1000.zip':24*1024**2,'admin1CodesASCII.txt':4*1024**2,'countryInfo.txt':2*1024**2}
MAX_EXPANDED=128*1024**2
VERSION='geonames-audit-v1'


def download(name, deadline):
    if name not in FILES:raise ValueError('unknown dataset')
    if time.monotonic()>=deadline:raise TimeoutError('dataset deadline')
    conn=http.client.HTTPSConnection(HOST,timeout=20,context=ssl.create_default_context())
    try:
        conn.request('GET','/export/dump/'+name,headers={'User-Agent':'FantasyGeopoliticsResearch/0.6','Accept-Encoding':'identity'})
        r=conn.getresponse()
        if r.status!=200:raise ValueError('GeoNames HTTP '+str(r.status))
        if r.getheader('Content-Encoding','identity').lower()!='identity':raise ValueError('unexpected encoding')
        cap=FILES[name]; length=r.getheader('Content-Length')
        if length is not None and (not length.isdecimal() or int(length)>cap):raise ValueError('dataset transfer limit')
        buf=bytearray()
        while True:
            if time.monotonic()>=deadline:raise TimeoutError('dataset deadline')
            chunk=r.read(min(65536,cap-len(buf)+1))
            if not chunk:break
            buf.extend(chunk)
            if len(buf)>cap:raise ValueError('dataset transfer limit')
        return bytes(buf)
    finally:conn.close()


def unpack(data):
    if len(data)>FILES['cities1000.zip']:raise ValueError('city archive limit')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members=[x for x in z.infolist() if not x.is_dir() and x.filename!='readme.txt']
        if len(members)!=1 or members[0].filename!='cities1000.txt' or members[0].file_size>MAX_EXPANDED:
            raise ValueError('unexpected city archive')
        with z.open(members[0]) as f:raw=f.read(MAX_EXPANDED+1)
        if len(raw)>MAX_EXPANDED:raise ValueError('expanded city limit')
        return raw


def index_digest(g):
    h=sha256()
    for key,entries in sorted(g.index.items()):
        h.update(json.dumps([key,sorted(entries)],ensure_ascii=False,separators=(',',':')).encode()+b'\n')
    return h.hexdigest()


def audit(cities,admin,countries):
    """Strict input parsing; report registry coverage rather than assert all entities have cities."""
    if len(cities)>MAX_EXPANDED or len(admin)>FILES['admin1CodesASCII.txt'] or len(countries)>FILES['countryInfo.txt']:
        raise ValueError('dataset size limit')
    info={}
    for line in countries.decode('utf8').splitlines():
        if not line.strip() or line.startswith('#'):continue
        f=line.split('\t')
        if len(f)<17 or len(f[0])!=2 or f[0] in info:raise ValueError('invalid country info')
        info[f[0]]=f[3]
    city_counts=Counter();admin_counts=Counter();city_iso=Counter();blocked_iso=Counter();city_states=set()
    for line in cities.decode('utf8').splitlines():
        if not line.strip():continue
        f=line.split('\t')
        if len(f)!=19:raise ValueError('invalid city columns')
        iso,a=f[8],f[10];e=entity_for(iso,a)
        city_iso[iso]+=1;city_counts[e]+=1
        if e==BLOCKED:blocked_iso[iso]+=1
        if e in STATES.values():city_states.add(e)
    for line in admin.decode('utf8').splitlines():
        if not line.strip():continue
        f=line.split('\t')
        if len(f)!=4 or '.' not in f[0]:raise ValueError('invalid admin columns')
        iso,a=f[0].split('.',1);admin_counts[entity_for(iso,a)]+=1
    g=Gazetteer();baseline=len(g.index)
    with TemporaryDirectory() as d:
        for name,data,kind in [('cities1000.txt',cities,'cities'),('admin1CodesASCII.txt',admin,'admin1')]:
            p=Path(d)/name;p.write_bytes(data);g.import_geonames(p,kind,sha256(data).hexdigest())
    collisions=sum(len({e for e,_ in entries})>1 for entries in g.index.values())
    blocked_collisions=sum(BLOCKED in {e for e,_ in entries} and bool({e for e,_ in entries}&POOL.keys()) for entries in g.index.values())
    probes=[('Nagoya','country:JA'),('Lyon','country:FR'),('Peoria','state:US-IL'),('Kyiv','country:UP'),('Taipei','other:TW'),('San Juan','territory:PR'),('Washington','district:US-DC'),('Gaza','country:PALESTINE'),('Springfield','state:US-IL'),('Vatican City','country:VT')]
    checks=[]
    for name,e in probes:
        mentions=g.recognize(name,[e]);checks.append(dict(name=name,expected=e,found=any(e in m['candidates'] for m in mentions),statuses=sorted({m['status'] for m in mentions}),candidates=sorted({x for m in mentions for x in m['candidates']})))
    absent_iso=sorted(set(ISO)-set(info))
    states_missing=sorted(set(STATES.values())-city_states)
    us_ok=US not in POOL and all(US not in {e for e,_ in entries} or all(US not in m['candidates'] for m in g.recognize(' '.join(key))) for key,entries in g.index.items())
    if not us_ok:raise ValueError('US eligibility violation')
    out=dict(version=VERSION,official=False,license='CC BY 4.0',attribution='GeoNames (https://www.geonames.org/), normalized names and entity crosswalk',
             baseline_aliases=baseline,aliases=len(g.index),index_sha256=index_digest(g),city_rows=sum(city_counts.values()),admin_rows=sum(admin_counts.values()),
             city_iso_codes=len(city_iso),eligible_city_entities=len(set(city_counts)&POOL.keys()),eligible_admin_entities=len(set(admin_counts)&POOL.keys()),
             eligible_entities_with_external_rows=len((set(city_counts)|set(admin_counts))&POOL.keys()),missing_city_entities=sorted(POOL.keys()-city_counts.keys()),
             missing_country_info_iso=absent_iso,missing_us_states=states_missing,blocked_city_rows=city_counts[BLOCKED],blocked_city_iso_codes=sorted(blocked_iso),
             multi_entity_aliases=collisions,blocked_eligible_collisions=blocked_collisions,probes=checks,us_exclusion=us_ok,
             country_crosswalk_fips_differences=sorted(iso for iso,e in ISO.items() if iso in info and info[iso] and e.startswith('country:') and e!='country:PALESTINE' and info[iso]!=e.split(':')[1]),
             sample_classification=classify(dict(title='Peoria city council approves new budget today',locs={'state:US-IL':[1,0]},themes=['ELECTION']),g))
    return out


def run():
    deadline=time.monotonic()+180;t=time.monotonic()
    files={name:download(name,deadline) for name in FILES}
    cities=unpack(files['cities1000.zip'])
    result=audit(cities,files['admin1CodesASCII.txt'],files['countryInfo.txt'])
    result['datasets']={name:dict(bytes=len(data),sha256=sha256(data).hexdigest(),url='https://'+HOST+'/export/dump/'+name) for name,data in files.items()}
    result['city_text_sha256']=sha256(cities).hexdigest();result['city_text_bytes']=len(cities)
    result['seconds']=round(time.monotonic()-t,3)
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--authorize',required=True,choices=['GEONAMES_SNAPSHOT_AUDIT']);p.parse_args()
    print(json.dumps(run(),indent=2,sort_keys=True))
