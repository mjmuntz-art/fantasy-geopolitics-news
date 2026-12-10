"""Resumable retrieval for frozen challenge samples. No bypass; only permitted public pages."""
import argparse,csv,json,hashlib,time,os,re
from pathlib import Path
from datetime import datetime,timezone,date
import urllib.robotparser,urllib.error
from urllib.parse import urlsplit
try:
    from .pilot import public,request,Extract,UA
    from .freshness import assess
    from .deadline import bounded
    from .extraction import extract_candidate
except ImportError:
    from pilot import public,request,Extract,UA
    from freshness import assess
    from deadline import bounded
    from extraction import extract_candidate
ROOT=Path(__file__).resolve().parent

def plan():
    result={}
    with (ROOT/'blind_entity_review.csv').open(encoding='utf8') as f:
        for r in csv.DictReader(f):
            result[r['record_id']]=r['url']
    with (ROOT/'blind_duplicate_review.csv').open(encoding='utf8') as f:
        for r in csv.DictReader(f):
            for s in ('a','b'):
                rid,url=r['record_'+s],r['url_'+s]
                if rid in result and result[rid]!=url:raise ValueError('Conflicting record URLs')
                result[rid]=url
    return sorted(result.items())

def fetch(url,observed,robots_cache,host_times,blocked):
    p=public(url);host=p.netloc.lower();origin=f'{p.scheme}://{p.netloc}'
    if host in blocked:raise ValueError('host suspended after restriction or rate limit')
    if origin not in robots_cache:
        raw,_=request(origin+'/robots.txt');rp=urllib.robotparser.RobotFileParser();rp.parse(raw.splitlines());robots_cache[origin]=rp;host_times[host]=time.monotonic()
    rp=robots_cache[origin]
    if not rp.can_fetch(UA,url):raise ValueError('robots disallows retrieval')
    delay=max(2,rp.crawl_delay(UA) or rp.crawl_delay('*') or 0);rate=rp.request_rate(UA) or rp.request_rate('*')
    if rate and rate.requests:delay=max(delay,rate.seconds/rate.requests)
    time.sleep(max(0,delay-(time.monotonic()-host_times.get(host,0))))
    try:html,typ=request(url)
    except urllib.error.HTTPError as e:
        if e.code in (401,403,429,451,503):blocked.add(host)
        raise
    finally:host_times[host]=time.monotonic()
    if typ!='text/html':raise ValueError('not HTML')
    dates=assess(html,url,observed);body,method=extract_candidate(html)
    return body,dates,method

def isolated_fetch(url,observed,robots,times,blocked):
    # Pass updated policy and rate-limit state back to the parent even on failure.
    try:
        body,dates,method=fetch(url,observed,robots,times,blocked)
        result={'body':body,'dates':dates,'extraction_method':method}
    except Exception as exc:
        result={'error':str(exc)}
    return result,robots,times,blocked


def load_checkpoint(out,items):
    report=out/'retrieval_report.json'
    rows=json.loads(report.read_text()) if report.exists() else []
    expected=dict(items);seen=set()
    for row in rows:
        rid=row['record_id']
        if rid in seen or expected.get(rid)!=row['url']:
            raise ValueError('checkpoint contains duplicate or unexpected record: '+rid)
        seen.add(rid)
        if row['status']=='candidate_text_needs_review':
            path=out/(rid+'.txt')
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row.get('sha256'):
                raise ValueError('checkpoint text missing or checksum mismatch: '+rid)
    return rows,seen


def save_checkpoint(report,rows):
    tmp=report.with_suffix('.tmp')
    with tmp.open('w',encoding='utf8') as f:
        json.dump(rows,f,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(tmp,report)


def load_queue(path):
    q=json.loads(path.read_text())
    items=[(r['record_id'],r['url']) for r in q]
    if len(dict(items))!=len(items) or any(not re.fullmatch(r'\d{14}-\d+',rid) for rid,_ in items):raise ValueError('invalid queue IDs')
    return sorted(items)


def main():
    p=argparse.ArgumentParser();p.add_argument('--limit',type=int,default=20,help='maximum new attempts this run');p.add_argument('--all',action='store_true');p.add_argument('--plan',action='store_true');p.add_argument('--deadline',type=float,default=45);p.add_argument('--out',type=Path,default=ROOT/'batch_output');p.add_argument('--status',action='store_true');p.add_argument('--queue',type=Path,help='separate frozen holdout retrieval queue JSON');args=p.parse_args()
    if not 1<=args.deadline<=120:p.error('--deadline must be between 1 and 120 seconds')
    items=plan() if args.queue is None else load_queue(args.queue); print('Unique frozen article IDs:',len(items),flush=True)
    if args.queue is not None and args.out==ROOT/'batch_output':p.error('custom queue requires separate --out')
    if args.plan:return
    out=args.out;out.mkdir(parents=True,exist_ok=True);report=out/'retrieval_report.json';rows,seen=load_checkpoint(out,items)
    remaining=[(rid,url) for rid,url in items if rid not in seen]
    print(f'Recovered {len(rows)}/{len(items)} checkpoint records; {len(remaining)} remaining',flush=True)
    if args.status:return
    robots={};times={};blocked=set()
    for rid,url in (remaining if args.all else remaining[:max(0,args.limit)]):
        if not re.fullmatch(r'\d{14}-\d+',rid):raise ValueError('Invalid record ID')
        item=dict(record_id=rid,url=url,checked_at=datetime.now(timezone.utc).isoformat());observed=datetime.strptime(rid[:14],'%Y%m%d%H%M%S').date();host=urlsplit(url).netloc.lower()
        print(f'[{len(rows)+1}/{len(items)}] {host} (deadline {args.deadline:g}s)',flush=True)
        start=time.monotonic()
        try:
            if host in blocked:raise ValueError('host suspended after restriction, rate limit or timeout')
            result,robots,times,blocked=bounded(isolated_fetch,(url,observed,robots,times,blocked),args.deadline)
            if 'error' in result:raise ValueError(result['error'])
            body=result['body'];item['freshness']=result['dates'];item['extraction_method']=result['extraction_method']
            if body is None:item.update(status='unavailable_or_unverified',reason='insufficient article-tag text')
            else:
                f=out/(rid+'.txt');tmp=f.with_suffix('.tmp');tmp.write_text(body,encoding='utf8');os.replace(tmp,f);item.update(status='candidate_text_needs_review',characters=len(body),sha256=hashlib.sha256(f.read_bytes()).hexdigest())
        except TimeoutError as exc:
            blocked.add(host);item.update(status='unavailable_or_unverified',reason=str(exc),failure_type='hard_timeout')
        except Exception as exc:item.update(status='unavailable_or_unverified',reason=str(exc))
        item['elapsed_seconds']=round(time.monotonic()-start,3)
        rows.append(item);save_checkpoint(report,rows)
        good=sum(x['status']=='candidate_text_needs_review' for x in rows)
        print(f'  {item["status"]}; saved {len(rows)}/{len(items)}, retrieved {good}/{len(rows)}; {item["elapsed_seconds"]}s',flush=True)
    print('Attempted:',len(rows),'of',len(items),'Report:',report,flush=True)
if __name__=='__main__':main()
