"""Deterministic fictional A1->A2 season packets, never real news or scores."""
from datetime import date,datetime,time,timedelta,timezone
from zoneinfo import ZoneInfo
from hashlib import sha256
import json
import sys
from pathlib import Path
from .gazetteer import POOL
from .qualification import digest
from .provisional_score import build,window_slots,OPTIONAL

VERSION='synthetic-season-v1'
SCENARIOS=(
    dict(id='class30',teams=30,regular=12,playoffs=16,flex=1,optional=[],first='2027-01-06',skip=['2027-02-10']),
    dict(id='odd25',teams=25,regular=10,playoffs=16,flex=1,optional=sorted(OPTIONAL),first='2027-01-06',skip=[]),
    dict(id='fixed40',teams=40,regular=8,playoffs=16,flex=0,optional=[],first='2027-01-06',skip=[]),
)
def make_packet(cfg,n,day):
    zone=ZoneInfo('America/Chicago')
    start=datetime.combine(day,time(),zone).astimezone(timezone.utc).isoformat()
    end=datetime.combine(day+timedelta(days=5),time(),zone).astimezone(timezone.utc).isoformat()
    pool=sorted(set(POOL)-OPTIONAL|set(cfg['optional']))
    groups=[f'dev-{i:02}' for i in range(24)]
    decisions=[]
    for g in groups:
        for e in pool:
            # Deliberately fictional, heterogeneous counts; no calibration or fairness claim.
            k=sha256(f"{cfg['id']}|{n}|{g}|{e}".encode()).digest()
            yes=k[0]<24+(sha256(e.encode()).digest()[0]%48)
            decisions.append(dict(group=g,entity=e,label='yes' if yes else 'no',evidence_id='fixture-'+g))
    slots={s:sha256(('synthetic:'+s).encode()).hexdigest() for s in window_slots(start,end)[2]}
    data=dict(start=start,end=end,pool=pool,groups=groups,decisions=decisions,verified_slots=slots,mode='synthetic',round_number=n)
    p=build(**data,expected_input_sha256=digest(data))
    return dict(sha256=digest(p),packet=p)

def generate():
    scenarios=[]
    for cfg in SCENARIOS:
        day=date.fromisoformat(cfg['first']);skip=set(cfg['skip']);packets=[]
        for n in range(1,cfg['regular']+cfg['playoffs'].bit_length()):
            while day.isoformat() in skip:day+=timedelta(days=7)
            packets.append(make_packet(cfg,n,day));day+=timedelta(days=7)
        scenarios.append(dict(config=cfg,packets=packets))
    return dict(version=VERSION,official=False,scenarios=scenarios)

if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('usage: python -m fgnews.synthetic_season OUTPUT.json')
    data=generate();p=Path(sys.argv[1])
    with p.open('x',encoding='utf8') as f:json.dump(data,f,sort_keys=True,separators=(',',':'))
    print(json.dumps(dict(official=False,sha256=sha256(p.read_bytes()).hexdigest(),scenarios=len(data['scenarios']),packets=sum(len(s['packets']) for s in data['scenarios'])),sort_keys=True))
