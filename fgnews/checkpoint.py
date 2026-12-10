"""Bounded immutable collector checkpoint; storage backend deliberately external.
Only collector state, never publisher bodies, raw archives, or student data.
Do not publish real metadata until rights and storage policy are approved.
"""
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import zipfile
from .collector import Lock
from .store import Store, IntegrityError
from .slots import stamp

MAX_TOTAL=256*1024**2
MAX_FILE=32*1024**2
MAX_FILES=4096
VERSION='collector-checkpoint-v1'
PATH=re.compile(r'(?:collector\.json|manifests/\d{4}-\d{2}-\d{2}\.json|derived/\d{4}/\d{2}/\d{2}/\d{14}\.jsonl\.gz|quarantine/\d{14}\.\d+\.jsonl\.gz|runs/\d{4}-\d{2}-\d{2}/[A-Za-z0-9_-]+\.json)\Z')

def sha(data):return hashlib.sha256(data).hexdigest()

def hash_file(path):
    p=Path(path)
    if p.stat().st_size>MAX_TOTAL+4*1024**2:raise ValueError('bundle too large')
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def validate_store(root):
    s=Store(root);cfg=s.config()
    if not cfg:raise IntegrityError('missing collector epoch')
    counts={}
    for day in s.all_days():
        for slot,r in s.load_day(day)['slots'].items():
            if stamp(slot)<stamp(cfg['epoch']):raise IntegrityError('slot before epoch')
            status=r['status'];counts[status]=counts.get(status,0)+1
            if status=='verified':
                problem=s.verify_payload(slot,r)
                if problem:raise IntegrityError(slot+': '+problem)
    return dict(epoch=cfg['epoch'],statuses=counts,official=False)

def members(root):
    root=Path(root)
    files=[]
    for top in ('collector.json','manifests','derived','quarantine','runs'):
        p=root/top
        if p.is_symlink():raise ValueError('symlink in state')
        if not p.exists():continue
        paths=[p] if p.is_file() else sorted(p.rglob('*'))
        for f in paths:
            if f.is_symlink():raise ValueError('symlink in state')
            if f.is_dir():continue
            name=f.relative_to(root).as_posix()
            if not f.is_file() or not PATH.fullmatch(name):raise ValueError('unexpected state member')
            if f.stat().st_size>MAX_FILE:raise ValueError('checkpoint member too large')
            files.append((name,f))
    if len(files)>MAX_FILES or sum(p.stat().st_size for _,p in files)>MAX_TOTAL:
        raise ValueError('checkpoint size limit')
    return sorted(files)

def pack(root,destination):
    root=Path(root).resolve();dest=Path(destination).resolve()
    if dest.is_relative_to(root) or dest.exists():raise ValueError('new external checkpoint required')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with Lock(root,'checkpoint'):
        files=members(root);summary=validate_store(root)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            work=Path(tmp)/'checkpoint.zip';entries={}
            with zipfile.ZipFile(work,'w',compression=zipfile.ZIP_STORED) as z:
                for name,p in files:
                    data=p.read_bytes();entries[name]=dict(bytes=len(data),sha256=sha(data))
                    z.writestr(zipfile.ZipInfo(name),data)
                header=dict(version=VERSION,summary=summary,files=entries)
                z.writestr(zipfile.ZipInfo('checkpoint.json'),json.dumps(header,sort_keys=True,separators=(',',':')).encode())
            checksum=hash_file(work);os.link(work,dest)
    return dict(sha256=checksum,bytes=dest.stat().st_size,files=len(files),**summary)

def restore(bundle,expected_sha256,destination):
    """Never merge or overwrite a prior state. Outer digest must be independently trusted."""
    bundle=Path(bundle);dest=Path(destination).absolute()
    if dest.exists() or dest.is_symlink():raise ValueError('restore destination must not exist')
    if hash_file(bundle)!=expected_sha256:raise IntegrityError('checkpoint digest mismatch')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as temp:
        stage=Path(temp)/'state';stage.mkdir()
        with zipfile.ZipFile(bundle) as z:
            info=z.infolist();names=[i.filename for i in info]
            if len(names)!=len(set(names)) or len(names)>MAX_FILES+1 or 'checkpoint.json' not in names:
                raise ValueError('invalid bundle directory')
            if any(i.compress_type!=zipfile.ZIP_STORED or i.file_size>MAX_FILE or i.is_dir() or (i.filename!='checkpoint.json' and not PATH.fullmatch(i.filename)) for i in info):
                raise ValueError('invalid checkpoint member')
            if sum(i.file_size for i in info)>MAX_TOTAL+MAX_FILE:raise ValueError('checkpoint expanded limit')
            h=json.loads(z.read('checkpoint.json'))
            if h.get('version')!=VERSION or not isinstance(h.get('files'),dict) or set(h['files'])!=set(names)-{'checkpoint.json'}:raise ValueError('checkpoint manifest mismatch')
            total=0
            for name,entry in h['files'].items():
                data=z.read(name);total+=len(data)
                if total>MAX_TOTAL or entry!={'bytes':len(data),'sha256':sha(data)}:raise IntegrityError('checkpoint member checksum or size mismatch')
                p=stage/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        summary=validate_store(stage)
        if summary!=h['summary']:raise IntegrityError('checkpoint summary mismatch')
        if dest.exists():raise ValueError('restore destination exists')
        os.rename(stage,dest)
    return summary
