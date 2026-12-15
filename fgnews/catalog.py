"""Local reference backend for immutable day shards and compare-and-swap catalog.
Not a remote/cloud writer. Never publish real news without approved field/rights policy.
"""
import json
import os
import re
import shutil
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from .checkpoint import pack, restore, hash_file, members, validate_store, sha, MAX_TOTAL, MAX_FILE, MAX_FILES
from .collector import Lock
from .store import Store, atomic_write, dumps, IntegrityError

VERSION='day-catalog-v1'
MAX_DAYS=180
MAX_RESTORE=8*1024**3
HEX=re.compile('[0-9a-f]{64}\\Z')

def day_ok(day):
    if date.fromisoformat(day).isoformat()!=day:raise ValueError('invalid UTC day')
    return day

def digest_ok(s):
    if not isinstance(s,str) or not HEX.fullmatch(s):raise ValueError('invalid digest')
    return s

def belongs(name,day):
    if name=='collector.json':return True
    compact=day.replace('-','');directory=day.replace('-','/')
    return (name==f'manifests/{day}.json' or name.startswith(f'derived/{directory}/') and name.split('/')[-1].startswith(compact)
            or name.startswith(f'quarantine/{compact}') or name.startswith(f'runs/{day}/'))

def encode(c):
    return dumps(c)

class Catalog:
    """Local single-writer filesystem; immutable generations, expected-head CAS."""
    def __init__(self,root):
        self.root=Path(root).resolve()
    def head(self):
        p=self.root/'HEAD'
        return digest_ok(p.read_text().strip()) if p.exists() else None
    def load(self,head):
        if head is None:return None
        digest_ok(head);p=self.root/'catalogs'/(head+'.json')
        if p.stat().st_size>1024**2:raise IntegrityError('catalog size limit')
        data=p.read_bytes()
        if sha(data)!=head:raise IntegrityError('catalog checksum mismatch')
        c=json.loads(data)
        if c.get('version')!=VERSION or c.get('official') is not False or type(c.get('generation')) is not int or c['generation']<1 or not isinstance(c.get('days'),dict) or len(c['days'])>MAX_DAYS:raise IntegrityError('invalid catalog')
        from .slots import stamp
        stamp(c['epoch'])
        if c['previous'] is not None:digest_ok(c['previous'])
        for day,x in c['days'].items():
            day_ok(day);digest_ok(x['sha256'])
            if type(x['bytes']) is not int or not 0<x['bytes']<=MAX_TOTAL+4*1024**2:raise IntegrityError('invalid bundle size')
        return c
    def blob(self,digest):
        return self.root/'bundles'/(digest_ok(digest)+'.zip')
    def publish_day(self,source,day,expected_head):
        """Replace one day by immutable revision; preserve older catalog and bundle."""
        day_ok(day);source=Path(source).resolve()
        if self.root.is_relative_to(source) or source.is_relative_to(self.root):raise ValueError('separate source and catalog required')
        with Lock(self.root,'catalog-publish'):
            if self.head()!=expected_head:raise IntegrityError('stale catalog head')
            old=self.load(expected_head)
            with TemporaryDirectory(dir=self.root) as temp:
                work=Path(temp);stage=work/'shard';stage.mkdir()
                with Lock(source,'day-snapshot'):
                    s=Store(source);cfg=s.config()
                    if not cfg or day<cfg['epoch'][:4]+'-'+cfg['epoch'][4:6]+'-'+cfg['epoch'][6:8]:raise IntegrityError('invalid day for epoch')
                    if not s.manifest_path(day).is_file():raise IntegrityError('no day manifest')
                    count=total=0
                    for name,p in members_for_day(source,day):
                        size=p.stat().st_size;count+=1;total+=size
                        if size>MAX_FILE or count>MAX_FILES or total>MAX_TOTAL:raise IntegrityError('day snapshot size limit')
                        q=stage/name;q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,q)
                p=work/'bundle.zip';result=pack(stage,p)
                if old and old['epoch']!=result['epoch']:raise IntegrityError('epoch mismatch')
                days=dict(old['days']) if old else {}
                entry={k:result[k] for k in ('sha256','bytes')}
                if day in days:
                    prior=days[day];before=work/'prior'
                    restore(self.blob(prior['sha256']),prior['sha256'],before)
                    prev=Store(before).load_day(day)['slots'];curr=Store(stage).load_day(day)['slots']
                    if not set(prev)<=set(curr):raise IntegrityError('day revision removes historical slot')
                    for slot,r in prev.items():
                        if r['status'] in ('verified','review_required'):
                            n=curr[slot]
                            if n['status'] not in ('verified','review_required') or any(n.get(k)!=r.get(k) for k in ('archive_sha256','derived_sha256')):
                                raise IntegrityError('protected slot revision requires explicit correction policy')
                    if prior==entry:return expected_head
                days[day]=entry
                if len(days)>MAX_DAYS or sum(x['bytes'] for x in days.values())>MAX_RESTORE:raise IntegrityError('catalog capacity limit')
                dest=self.blob(entry['sha256']);dest.parent.mkdir(parents=True,exist_ok=True)
                if dest.exists():
                    if hash_file(dest)!=entry['sha256']:raise IntegrityError('existing bundle corrupt')
                else:os.link(p,dest)
                c=dict(version=VERSION,official=False,epoch=result['epoch'],generation=(old['generation']+1 if old else 1),previous=expected_head,days=days)
                data=encode(c);new=sha(data);path=self.root/'catalogs'/(new+'.json')
                if path.exists():
                    if path.read_bytes()!=data:raise IntegrityError('catalog collision')
                else:atomic_write(path,data)
                atomic_write(self.root/'HEAD',(new+'\n').encode())
                return new
    def restore(self,head,destination):
        """Restore an explicit trusted generation; missing days remain gaps."""
        c=self.load(digest_ok(head));dest=Path(destination).absolute()
        if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(self.root):raise ValueError('new external restore root required')
        if not c['days'] or sum(x['bytes'] for x in c['days'].values())>MAX_RESTORE:raise IntegrityError('invalid restore size')
        dest.parent.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as temp:
            work=Path(temp);stage=work/'state';stage.mkdir()
            for day,x in sorted(c['days'].items()):
                p=self.blob(x['sha256']);shard=work/'shard'
                if p.stat().st_size!=x['bytes']:raise IntegrityError('bundle length mismatch')
                r=restore(p,x['sha256'],shard)
                if r['epoch']!=c['epoch']:raise IntegrityError('shard epoch mismatch')
                for name,f in members(shard):
                    if not belongs(name,day):raise IntegrityError('cross-day shard member')
                    q=stage/name
                    if q.exists():
                        if name!='collector.json' or q.read_bytes()!=f.read_bytes():raise IntegrityError('shard overlap')
                    else:q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,q)
                shutil.rmtree(shard)
            result=validate_store(stage)
            if dest.exists():raise ValueError('destination exists')
            os.rename(stage,dest)
        return dict(result,catalog=head,days=len(c['days']))

def members_for_day(root,day):
    """Enumerate only selected day, not full semester (no global 256 MiB limit)."""
    compact=day.replace('-','');root=Path(root)
    candidates=[root/'collector.json',root/'manifests'/f'{day}.json']
    for p in [root/'derived'/day[:4]/day[5:7]/day[8:],root/'runs'/day]:
        if p.is_symlink():raise ValueError('symlink in state')
        if p.exists():candidates.extend(p.rglob('*'))
    candidates.extend((root/'quarantine').glob(compact+'*'))
    for p in candidates:
        if p.is_symlink() or any(a.is_symlink() for a in p.parents if a!=root and a.is_relative_to(root)):raise ValueError('symlink in state')
        if p.is_dir():continue
        name=p.relative_to(root).as_posix()
        if not p.is_file() or not belongs(name,day):raise IntegrityError('invalid day member')
        yield name,p
