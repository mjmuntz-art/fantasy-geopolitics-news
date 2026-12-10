"""Deterministic bounded candidate clustering across archive slots; research only."""
from collections import defaultdict, deque
from datetime import timedelta
import hashlib
from .legacy_bridge import acquire
from .screen import normalize, screen

VERSION = 'stories-v1'
HORIZON = timedelta(hours=48)


def cluster(rows):
    """Rows are (slot, metadata); compare to original anchor, never chain similarities.

    Same URL or same substantial normalized headline within horizon, with compatible entity tags.
    Near-headline candidates are intentionally deferred until duplicate labels support thresholds.
    """
    active = defaultdict(deque); stories = []; seen = set()
    for slot, row in sorted(rows, key=lambda x:(x[0], x[1]['seen'], x[1]['rid'], x[1]['url'])):
        ts = acquire.stamp(slot)
        identity = (slot, row['url'], row['rid'])
        if identity in seen:
            continue
        seen.add(identity)
        title = normalize(row['title'])
        entities = tuple(sorted(row['locs']))
        keys = [('url', row['url'])]
        if len(title.split()) >= 6 and entities:
            keys.append(('title', title, entities))
        matches = []
        for key in keys:
            q = active[key]
            while q and ts-q[0][0] > HORIZON:
                q.popleft()
            matches.extend((idx,key[0]) for _,idx in q)
        if matches:
            idx, basis = min(matches)
        else:
            idx = len(stories); basis = 'anchor'
            sid = hashlib.sha256((VERSION+'|'+slot+'|'+row['url']).encode()).hexdigest()
            stories.append(dict(story_id=sid, first_slot=slot, members=[], version=VERSION))
            for key in keys:
                active[key].append((ts,idx))
        stories[idx]['members'].append(dict(slot=slot, rid=row['rid'], url=row['url'], basis=basis, **screen(row)))
    return stories


def summarize(stories, start, end):
    """Count only anchor-window provisional entity pairs; later copies never add credit.

    An earlier story can suppress a later-window copy. Requires caller-supplied complete context.
    """
    if acquire.stamp(start) >= acquire.stamp(end):
        raise ValueError('invalid scoring interval')
    pairs = []
    for story in stories:
        if start <= story['first_slot'] < end:
            anchor = story['members'][0]
            pairs.extend(dict(story_id=story['story_id'], entity=d['entity'], status='provisional', slot=story['first_slot'])
                         for d in anchor['decisions'] if d['status']=='provisional')
    return pairs
