"""Offline qualification packet construction. Synthetic or diagnostic only.
No network, source discovery requests, official scoring or independent gold generation.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from . import qualification as q
from .collector import Lock
from .gazetteer import Gazetteer, POOL
from .geonames_audit import index_digest
from .model_candidate import FrozenTopic, role
from .reproduced_role import OriginalRole, MODEL_SHA256, ALIAS_SHA256
from .story_index import StoryIndex
from .slots import stamp, expected
from .verification import aware, inspect
from .topic_candidate import t_rule
from .pipeline import verify_freeze

VERSION='qualification-packets-v1'
GEO_SHA='7f9286a3a4a5286ea0371a256939ee26a63d7162e5b2ccb52de5d02fb41604cc'

def frame_from_store(store,start,end,geo,seed,*,root=None,synthetic=False):
    """Exactly one isolated complete four-slot window; no claim of prior-history coverage.
    Retain every derived web record, even rejected, untagged or unqueued.
    Raw archive non-web/malformed/excluded records are outside this derived frame.
    """
    q.seed_commitment(seed)
    if stamp(end)-stamp(start)!=timedelta(hours=1):raise ValueError('one-hour window required')
    if not synthetic and index_digest(geo)!=GEO_SHA:raise ValueError('unfrozen discovery geography')
    root=Path(root) if root is not None else Path(__file__).resolve().parents[1]
    freeze=verify_freeze(root,json.loads((root/'candidate_freeze.json').read_text()))
    slots=list(expected(start,end));records={};identities={};by_story=defaultdict(list)
    with Lock(store.root,'qualification-frame'):
        if (store.config() or {}).get('epoch')!=start:raise ValueError('isolated epoch required')
        manifests=store.records(slots)
        for slot in slots:
            r=manifests[slot]
            if not r or r.get('status')!='verified' or store.verify_payload(slot,r):raise ValueError('incomplete or corrupt archive window')
        idx=StoryIndex(':memory:',start,gazetteer=geo)
        try:
            for slot in slots:
                rows=store.read_derived(slot,verify=True)
                if len(records)+len(rows)>q.MAX_ARTICLES:raise ValueError('derived frame exceeds bound')
                idx.ingest(slot,rows)
                for r in rows:
                    ident=(slot,r['rid'],r['url']);ref=q.key(seed,'source-ref',ident)
                    if ref in records or ident in identities:raise ValueError('duplicate record identity')
                    identities[ident]=ref
                    records[ref]=dict(ref=ref,slot=slot,rid=r['rid'],url=r['url'],title=r['title'],seen=r['seen'],queued_entities=[],priority_entities=[])
            merged={}
            for slot,rid,url,sid,raw in idx.db.execute('SELECT slot,rid,url,story,decision FROM members'):
                ref=identities[slot,rid,url];dec=json.loads(raw)['decisions']
                records[ref]['queued_entities']=sorted(d['entity'] for d in dec if d['route'] in ('priority','review'))
                records[ref]['priority_entities']=sorted(d['entity'] for d in dec if d['route']=='priority')
                merged[ref]=sid;by_story[sid].append(ref)
            if set(merged)!=set(records):raise ValueError('unaccounted derived record')
            links=set()
            for a,b in idx.db.execute('SELECT story,prior FROM links'):
                for x in by_story[a]:
                    for y in by_story[b]:
                        links.add(tuple(sorted((x,y))))
                        if len(links)>100000:raise ValueError('review link frame exceeds bound')
            frame=dict(version=VERSION,official=False,synthetic=synthetic,freeze=freeze,geo_sha256=index_digest(geo),start=start,end=end,
                       input_hashes={s:manifests[s]['derived_sha256'] for s in slots},records=records,merged=merged,linked=sorted(links))
        finally:idx.close()
    return frame

def prepare(frame,groups,seed,*,expected_frame_sha256,expected_seed_sha256):
    """External groups are a complete ref partition; custodian must establish independence.
    groups=None uses algorithmic clusters and is explicitly diagnostic, never gold.
    """
    if q.digest(frame)!=expected_frame_sha256 or q.seed_commitment(seed)!=expected_seed_sha256:raise ValueError('frame or seed mismatch')
    if frame.get('version')!=VERSION or frame.get('official') is not False:raise ValueError('invalid frame')
    records=frame['records'];merged=frame['merged']
    mode='synthetic_rehearsal' if frame['synthetic'] else 'diagnostic_unqualified'
    if groups is None:
        by=defaultdict(list)
        for ref,sid in merged.items():by[sid].append(ref)
        groups=[dict(group_id=sid,refs=refs) for sid,refs in by.items()]
    if not isinstance(groups,list):raise ValueError('groups required')
    flat=[]
    for g in groups:
        if set(g)!={'group_id','refs'} or not isinstance(g['refs'],list):raise ValueError('invalid group fields')
        flat.extend(g['refs'])
    if len(flat)!=len(set(flat)) or set(flat)!=set(records):raise ValueError('group partition must cover entire frame')
    gs=[]
    for g in groups:
        refs=sorted(g['refs'],key=lambda r:(records[r]['seen'],records[r]['slot'],records[r]['rid'],r))
        queued=sorted({e for r in refs for e in records[r]['queued_entities']})
        gs.append(dict(group_id=g['group_id'],refs=refs,queued_entities=queued))
    eligible=sorted(POOL);gs=q.validate_frame(gs,eligible)
    eh=q.digest(dict(groups=gs,eligible=eligible));arts=sorted(records)
    dh=q.digest(dict(articles=arts,merged=merged,linked=frame['linked']))
    entity=q.sample_pairs(gs,eligible,seed,expected_frame_sha256=eh,expected_seed_sha256=expected_seed_sha256)
    duplicate=q.sample_duplicates(arts,merged,frame['linked'],seed,expected_frame_sha256=dh,expected_seed_sha256=expected_seed_sha256)
    return dict(version=VERSION,official=False,mode=mode,source_frame_sha256=expected_frame_sha256,entity=entity,duplicate=duplicate)

def predict(frame,samples,sources,model,original,cutoff,*,expected_sample_sha256,expected_sources_sha256):
    """Same preordered evidence for all candidates. Supplied offline extracts only.
    Three attempts max per group; no fetching. Queue-gated comparison is not the
    budgeted production retrieval planner. Novelty/eligibility not inferred.
    """
    if q.digest(samples)!=expected_sample_sha256 or samples['source_frame_sha256']!=q.digest(frame) or q.digest(sources)!=expected_sources_sha256:raise ValueError('prediction input seal mismatch')
    if not frame['synthetic'] and (model.sha256!=MODEL_SHA256 or original.sha256!=ALIAS_SHA256):raise ValueError('unfrozen candidate')
    cutoff=aware(cutoff)
    if cutoff<stamp(frame['end']):raise ValueError('cutoff before window end')
    records=frame['records'];curated=Gazetteer();e=samples['entity'];d=samples['duplicate']
    if not set(sources)<=set(records):raise ValueError('unknown source ref')
    direct={c:{} for c in q.CANDIDATES};gated={c:{} for c in q.CANDIDATES}
    diagnostic={};cache={};used=set()
    for row in e['rows']:
        bid=row['blind_id'];entity=row['entity'];chosen=None;tried=[]
        for ref in row['refs'][:3]:
            r=records[ref];source=sources.get(ref,{})
            if ref not in cache:
                # Identity, content SHA, observation and checked time verified by inspect.
                checked=source.get('checked_at') if isinstance(source,dict) else None
                try:valid_time=aware(checked)<=cutoff
                except (ValueError,TypeError,AttributeError):valid_time=False
                status=inspect(r,entity,source,curated) if valid_time else {'reason':'missing_or_after_cutoff'}
                cache[ref]=bool(status.get('sha256'))
            tried.append(ref)
            if cache[ref]:chosen=ref;break
        vals=['abstain']*3;diag=dict(chosen_ref=chosen,tried_refs=tried,new_development='unresolved')
        queued=row['stratum'].endswith(':queued') and not row['stratum'].endswith(':unqueued')
        if chosen:
            r=records[chosen];s=sources[chosen];body=s['body']
            p=round(model.probability(r['title'],r['url'],body),3)
            a=original.role(r['title'],body,entity)['signal'];b=role(r['title'],body,curated,entity)['signal']
            rule=t_rule(r['title'],r['url'],body)['topic']=='yes'
            vals=['yes' if v else 'no' for v in (p>=.5 and a,rule and a,p>=.5 and b)]
            i=inspect(r,entity,s,curated)
            diag.update(extract_sha256=s['sha256'],checked_at=i['checked_at'],freshness=i['publication_diagnostics']['status'],topic_probability=p,original_role=a,curated_role=b)
            used.add(chosen)
        for c,v in zip(q.CANDIDATES,vals):
            direct[c][bid]=v;gated[c][bid]=v if queued else 'abstain'
        diagnostic[bid]=dict(diag,queued=queued)
    dup={r['blind_id']:('yes' if frame['merged'][r['refs'][0]]==frame['merged'][r['refs'][1]] else 'no') for r in d['rows']}
    return dict(version=VERSION,official=False,mode=samples['mode'],sample_sha256=expected_sample_sha256,sources_sha256=expected_sources_sha256,
                model_sha256=model.sha256,alias_sha256=original.sha256,cutoff=cutoff.isoformat(),direct=q.seal_predictions(e,direct),queue_gated=q.seal_predictions(e,gated),
                duplicate=q.seal_predictions(d,{'frozen-story-index':dup}),diagnostics=diagnostic,usable_source_refs=len(used))

def reviewer_packet(frame,sample):
    """Positive allowlist; no scores, strata, group IDs, candidate names or text bodies.
    Custodian resolves source metadata privately and distributes only reviewer packet.
    Repeated references can reveal grouping; not a proof of actual blindness.
    """
    rows=q.blind_rows(sample);refs={r for row in rows for r in row['refs']}
    return dict(version=VERSION,official=False,kind=sample['kind'],rows=rows,
                source_refs={r:{k:frame['records'][r][k] for k in ('url','title','seen','slot')} for r in sorted(refs)})


ENTITY_FIELDS={
    'availability':('usable','partial','inaccessible','unknown'),
    'topic':('eligible','excluded','unknown'),
    'role':('substantive_actor','directly_affected','host_only','incidental','national_us_reference','unknown'),
    'publication':('confirmed','date_only','conflicting','missing'),
    'novelty':('new_development','recycled_or_unchanged','unknown'),
    'identity':('distinct','duplicate','unknown'),
    'label':('yes','no','unknown')
}
DUP_FIELDS={'availability':ENTITY_FIELDS['availability'],'label':('yes','no','unknown')}

def blank_review(packet):
    fields=ENTITY_FIELDS if packet['kind']=='entity' else DUP_FIELDS
    return dict(version=VERSION,official=False,kind=packet['kind'],packet_sha256=q.digest(packet),reviewer='',
                rows=[dict(blind_id=r['blind_id'],**{k:'' for k in fields},reason='',evidence_refs=[]) for r in packet['rows']],
                allowed_values={k:list(v) for k,v in fields.items()})

def import_review(packet,form,*,expected_packet_sha256,only_ids=None):
    """Validate completed rubric; return normalized labels plus full form digest.
    This does not determine truth or authenticate a reviewer. For adjudication a
    custodian supplies only disputed IDs, without predictions or prior votes.
    """
    if q.digest(packet)!=expected_packet_sha256 or form.get('packet_sha256')!=expected_packet_sha256:raise ValueError('review packet digest mismatch')
    if form.get('version')!=VERSION or form.get('official') is not False or form.get('kind')!=packet['kind']:raise ValueError('review form mismatch')
    reviewer=q.require_id(form['reviewer'])
    allowed={r['blind_id']:set(r['refs']) for r in packet['rows']}
    wanted=set(allowed) if only_ids is None else set(only_ids)
    if not wanted<=allowed.keys():raise ValueError('unknown adjudication ID')
    fields=ENTITY_FIELDS if packet['kind']=='entity' else DUP_FIELDS
    labels={}
    for r in form['rows']:
        bid=r['blind_id']
        if bid not in wanted or bid in labels or set(r)!={'blind_id','reason','evidence_refs',*fields}:raise ValueError('invalid review row')
        if any(r[k] not in opts for k,opts in fields.items()):raise ValueError('incomplete rubric')
        refs=r['evidence_refs']
        if not isinstance(refs,list) or len(refs)!=len(set(refs)) or not set(refs)<=allowed[bid]:raise ValueError('invalid evidence references')
        if not isinstance(r['reason'],str) or not 1<=len(r['reason'].strip())<=2000:raise ValueError('missing review reason')
        if r['label']!='unknown' and (r['availability']!='usable' or not refs):raise ValueError('definite judgment requires usable cited evidence')
        if packet['kind']=='duplicate' and r['label']!='unknown' and set(refs)!=allowed[bid]:raise ValueError('duplicate judgment requires both sources')
        if packet['kind']=='entity' and r['label']=='yes' and (r['topic']!='eligible' or r['role'] not in ('substantive_actor','directly_affected') or r['novelty']!='new_development' or r['publication']!='confirmed' or r['identity']=='unknown'):raise ValueError('positive judgment contradicts rubric')
        if packet['kind']=='entity' and r['label']=='no' and not (r['topic']=='excluded' or r['role'] in ('host_only','incidental','national_us_reference') or r['novelty']=='recycled_or_unchanged'):raise ValueError('negative judgment requires exclusion reason')
        labels[bid]=dict(label=r['label'],reason=r['reason'])
    if set(labels)!=wanted:raise ValueError('review denominator mismatch')
    return dict(review=dict(reviewer=reviewer,labels=labels),form_sha256=q.digest(form))

def write_private_packets(destination,frame,samples,predictions):
    """New restricted local directory only. Not a permission-separated reviewer portal.
    No plaintext extracts stored. Do not place in public repository or sync folder.
    """
    if predictions['sample_sha256']!=q.digest(samples) or samples['source_frame_sha256']!=q.digest(frame):raise ValueError('packet mismatch')
    dest=Path(destination).absolute()
    if dest.exists() or dest.is_symlink() or not dest.parent.is_dir() or dest.parent.is_symlink() or dest.parent.stat().st_mode&0o077:raise ValueError('new destination under private directory required')
    root=Path(__file__).resolve().parents[1]
    if dest.resolve().is_relative_to(root):raise ValueError('packet destination inside code tree')
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/'packets';stage.mkdir(mode=0o700)
        payloads={'operator/frame.json':frame,'operator/samples.json':samples,'operator/predictions.json':predictions,
                  'reviewer/entity.json':reviewer_packet(frame,samples['entity']),'reviewer/duplicate.json':reviewer_packet(frame,samples['duplicate'])}
        for kind in ('entity','duplicate'):
            payloads[f'reviewer/{kind}_blank_review.json']=blank_review(payloads[f'reviewer/{kind}.json'])
        hashes={}
        for name,obj in payloads.items():
            data=(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode()
            p=stage/name;p.parent.mkdir(mode=0o700,exist_ok=True)
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            hashes[name]=sha256(data).hexdigest()
        # Receipt contains file names/hashes only; owner must separately seal with custodian.
        p=stage/'receipt.json';fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:json.dump(dict(version=VERSION,official=False,mode=samples['mode'],files=hashes),f,sort_keys=True);f.flush();os.fsync(f.fileno())
        if dest.exists():raise ValueError('destination exists')
        stage.rename(dest)
    return hashes

def evaluate_packets(samples,predictions,entity_labels,duplicate_labels,*,expected_predictions_sha256,expected_entity_label_sha256,expected_duplicate_label_sha256):
    if q.digest(predictions)!=expected_predictions_sha256 or predictions['sample_sha256']!=q.digest(samples):raise ValueError('prediction packet seal mismatch')
    e=samples['entity'];d=samples['duplicate']
    out={}
    for name in ('direct','queue_gated','duplicate'):
        seal=predictions[name];sample,labels,h=(d,duplicate_labels,expected_duplicate_label_sha256) if name=='duplicate' else (e,entity_labels,expected_entity_label_sha256)
        out[name]=q.evaluate(sample,seal,labels,expected_prediction_sha256=seal['sha256'],expected_label_sha256=h)
    # Sample-weighted discovery and priority coverage; not full production top-K.
    pos=miss=priority=verified=0.
    for r in e['rows']:
        bid=r['blind_id'];w=r['population']/r['sample_n'];diag=predictions['diagnostics'][bid]
        if entity_labels['labels'][bid]=='yes':
            pos+=w
            if not diag['queued']:miss+=w
        if diag['queued']:
            priority+=w
            if diag['chosen_ref']:verified+=w
    return dict(version=VERSION,official=False,qualification_ready=False,mode=samples['mode'],reports=out,
                known_positive_discovery_recall=(pos-miss)/pos if pos else None,
                queued_sample_extract_coverage=verified/priority if priority else None,
                production_top_k_coverage=None)
