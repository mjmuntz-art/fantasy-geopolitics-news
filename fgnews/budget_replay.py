"""Offline replay of existing coverage planner + bounded verifier on a sealed frame."""
from collections import Counter,defaultdict
from urllib.parse import urlsplit
from . import qualification as q
from .qualification_packets import VERSION
from .optimization import plan
from .verification import run,aware
from .gazetteer import Gazetteer
from .model_candidate import role
from .reproduced_role import MODEL_SHA256,ALIAS_SHA256
from .topic_candidate import t_rule
from .geonames_audit import index_digest
from .slots import stamp

def replay(frame,samples,sources,model,original,geo,cutoff,*,budget,host_cap,expected_sample_sha256,expected_sources_sha256):
    if q.digest(samples)!=expected_sample_sha256 or samples['source_frame_sha256']!=q.digest(frame) or q.digest(sources)!=expected_sources_sha256:raise ValueError('input seal mismatch')
    if frame['geo_sha256']!=index_digest(geo) or not frame['synthetic'] and (model.sha256!=MODEL_SHA256 or original.sha256!=ALIAS_SHA256):raise ValueError('candidate identity mismatch')
    if type(budget) is not int or not 0<=budget<=1000 or type(host_cap) is not int or not 1<=host_cap<=20:raise ValueError('invalid limits')
    t=aware(cutoff)
    if t<stamp(frame['end']):raise ValueError('cutoff before window end')
    refs=frame['records'];ids={(r['slot'],r['rid'],r['url']):ref for ref,r in refs.items()}
    if len(ids)!=len(refs) or not set(sources)<=set(refs):raise ValueError('invalid source identities')
    queue=defaultdict(list);priority=set()
    for ref,r in refs.items():
        for e in r['queued_entities']:
            k=(frame['merged'][ref],e);route='priority' if e in r['priority_entities'] else 'review'
            if route=='priority':priority.add(k)
            queue[k].append(dict(slot=r['slot'],rid=r['rid'],url=r['url'],route=route))
    planned=plan(queue,budget,host_cap)
    chosen=defaultdict(list)
    for item in planned['selected']:
        for k in item['pairs']:chosen[k].append(item['record'])
    fetched=set()
    def fetch(r):
        ref=ids[r['slot'],r['rid'],r['url']]
        if ref in fetched:raise ValueError('repeated callback')
        fetched.add(ref)
        src=sources.get(ref,{'status':'offline_evidence_missing'})
        try:
            if aware(src['checked_at'])>t:return {'status':'after_cutoff'}
        except (KeyError,TypeError,ValueError,AttributeError):return {'status':'offline_evidence_unavailable'}
        return src
    v=run(chosen,fetch,budget=budget,host_cap=host_cap,gazetteer=geo)
    verified={};attempted=set();reason_counts=Counter()
    for x in v['results']:
        k=(x['story_id'],x['entity'])
        if x['attempted']:attempted.add(k)
        reason_counts[x['reason']]+=1
        if x.get('sha256'):
            r=x['evidence_record'];verified[k]=ids[r['slot'],r['rid'],r['url']]
    reason_counts['not_selected']+=len(set(queue)-set(chosen))
    hosts=Counter(urlsplit(refs[r]['url']).hostname.removeprefix('www.') for r in fetched)
    if len(fetched)!=len(v['attempts']) or len(fetched)>budget or any(n>host_cap for n in hosts.values()):raise ValueError('budget invariant')
    curated=Gazetteer();preds={c:{} for c in q.CANDIDATES};sampled=0
    for row in samples['entity']['rows']:
        e=row['entity'];bid=row['blind_id'];usable=set()
        # Map frozen algorithmic pair results into supplied custodian groups without
        # borrowing evidence from an article outside that group or another entity.
        for ref in row['refs']:
            found=verified.get((frame['merged'][ref],e))
            if found in row['refs']:usable.add(found)
        vals=['abstain']*3
        if usable:
            ref=min(usable,key=lambda x:(refs[x]['seen'],refs[x]['slot'],refs[x]['rid'],x));r=refs[ref];body=sources[ref]['body']
            p=round(model.probability(r['title'],r['url'],body),3)
            a=original.role(r['title'],body,e)['signal'];b=role(r['title'],body,curated,e)['signal']
            vals=['yes' if z else 'no' for z in (p>=.5 and a,t_rule(r['title'],r['url'],body)['topic']=='yes' and a,p>=.5 and b)]
            sampled+=1
        for c,val in zip(q.CANDIDATES,vals):preds[c][bid]=val
    return dict(version='budgeted-replay-v1',official=False,mode=samples['mode'],sample_sha256=expected_sample_sha256,sources_sha256=expected_sources_sha256,
                budget=budget,host_cap=host_cap,planned_records=len(planned['selected']),callback_attempts=len(fetched),max_host_attempts=max(hosts.values(),default=0),
                queue_pairs=len(queue),planned_pairs=len(chosen),attempted_pairs=len(attempted),usable_pairs=len(verified),priority_pairs=len(priority),
                priority_pairs_usable=len(priority&verified.keys()),priority_pair_extract_coverage=len(priority&verified.keys())/len(priority) if priority else None,
                sampled_pairs=len(samples['entity']['rows']),sampled_usable=sampled,reason_counts=dict(reason_counts),prediction=q.seal_predictions(samples['entity'],preds),
                network_requests=0,novelty='unresolved')
