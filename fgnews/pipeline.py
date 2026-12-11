"""Verified-input research pipeline; no automatic live transport or official scoring."""
import hashlib
import json
from pathlib import Path
from .legacy_bridge import acquire
from .story_index import StoryIndex, digest
from .verification import candidates, run
from .optimization import plan

VERSION = 'pipeline-research-v1'
MAX_SLOTS = 960


def git_blob(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()


def verify_freeze(root, manifest):
    """Check exact pinned code bytes; the manifest is trusted, not a signature."""
    root = Path(root).resolve()
    files = manifest.get('files')
    if manifest.get('official') is not False or not isinstance(files, dict) or not files:
        raise ValueError('invalid research freeze')
    for name, expected in files.items():
        p = (root/name).resolve()
        if not p.is_relative_to(root) or not p.is_file() or git_blob(p.read_bytes()) != expected:
            raise ValueError('candidate source mismatch: '+name)
    return digest(manifest)


def execute(store, start, end, fetch, *, budget=100, host_cap=4, strategy='coverage',
            root=None, lock_factory=None, geo_dir=None):
    """Read verified collector prefix, persist research index, return unresolved ledger.

    Caller supplies a trusted evidence callback. Live retrieval is separately opt-in,
    subject to individually approved source policies and bounded transport.
    Prefix replay is deliberately bounded; historical changes require a separate rebuild.
    """
    if strategy not in ('coverage','adaptive') or type(budget) is not int or not 0<=budget<=1000 or type(host_cap) is not int or not 1<=host_cap<=20:
        raise ValueError('invalid research limits')
    if acquire.stamp(start)>=acquire.stamp(end):raise ValueError('invalid window')
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    manifest = json.loads((root/'candidate_freeze.json').read_text())
    frozen = verify_freeze(root,manifest)
    from .gazetteer import Gazetteer
    from .geonames_audit import index_digest
    from .geo_snapshot import load
    geo=Gazetteer() if geo_dir is None else load(geo_dir,json.loads((root/'geonames_snapshot.json').read_text()))
    geo_hash=index_digest(geo)
    if lock_factory is None:
        from .collector import Lock
        lock_factory = Lock
    with lock_factory(store.root,'research-pipeline'):
        cfg=store.config()
        if not cfg or acquire.stamp(cfg['epoch'])>acquire.stamp(start):raise ValueError('missing epoch or target before epoch')
        epoch=cfg['epoch']; span=acquire.stamp(end)-acquire.stamp(epoch)
        if span.total_seconds()>MAX_SLOTS*900:raise ValueError('research prefix exceeds bounded span')
        slots=list(acquire.expected(epoch,end))
        try:records=store.records(slots)
        except (ValueError,OSError):
            return dict(version=VERSION,freeze=frozen,epoch=epoch,start=start,end_exclusive=end,official=False,
                        expected=len(slots),verified=0,status='incomplete',problems={'manifest':'unreadable or invalid'},results=[],attempts=[])
        problems={}
        for s in slots:
            r=records.get(s)
            if not r or r.get('status')!='verified':problems[s]='unverified'
            elif (p:=store.verify_payload(s,r)):problems[s]=p
        base=dict(version=VERSION,freeze=frozen,epoch=epoch,start=start,end_exclusive=end,official=False,
                  expected=len(slots),verified=len(slots)-len(problems),geo_sha256=geo_hash,geo_external=bool(geo.sources))
        if problems:return dict(base,status='incomplete',problems=problems,results=[],attempts=[])
        # Every prefix payload re-read and compared against the immutable index slot digest.
        # A research database is private local state, never a public Git artifact.
        path=Path(store.root)/'research'/('story-index-'+frozen+'-'+geo_hash+'.sqlite');path.parent.mkdir(parents=True,exist_ok=True)
        idx=StoryIndex(path,epoch,gazetteer=geo)
        try:
            for s in slots:idx.ingest(s,store.read_derived(s,verify=True))
            q=candidates(idx,start,end)
            if strategy=='coverage':
                selected=plan(q,budget,host_cap)['selected'];chosen={}
                for item in selected:
                    r=item['record']
                    for pair in item['pairs']:chosen.setdefault(pair,[]).append(r)
            else:chosen=q
            out=run(chosen,fetch,budget=budget,host_cap=host_cap,gazetteer=geo)
            results=out['results']+[
                dict(story_id=sid,entity=e,attempted=False,tried=0,state='insufficient_evidence',reason='not_selected')
                for sid,e in sorted(q.keys()-chosen.keys())]
            if len(results)!=len(q) or any(r['state']!='insufficient_evidence' for r in results):raise ValueError('invalid research result')
            return dict(base,status='research_only',strategy=strategy,queue_pairs=len(q),index_stats=idx.stats(),
                        input_hashes={s:records[s]['derived_sha256'] for s in slots},attempts=out['attempts'],
                        results=sorted(results,key=lambda r:(r['story_id'],r['entity'])))
        finally:idx.close()
