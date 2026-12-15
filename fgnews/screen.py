"""Stage 3 conservative metadata candidate screening; never official attribution."""
import re
import unicodedata
from collections import defaultdict
from .legacy_bridge import engine, optional_entities

VERSION = 'screen-v1'
POOL = {r['entity_id']: r['name'] for r in optional_entities.draft_pool(optional_entities.OPTIONAL)}
assert 'country:US' not in POOL
EXTRA = {'country:JA': ('Japanese',), 'country:CH': ('Chinese',), 'country:UK': ('British', 'Britain'),
         'country:FR': ('French',), 'country:GM': ('German',), 'country:CA': ('Canadian', 'Ontario', 'Quebec'),
         'country:RS': ('Russian',), 'country:UP': ('Ukrainian',), 'country:IN': ('Indian',),
         'country:GG': ('Georgian',), 'state:US-GA': ('Georgia state',), 'state:US-WA': ('Washington state',),
         'country:VT': ('Vatican City', 'Holy See'), 'country:PALESTINE': ('Palestine', 'Palestinian'),
         'district:US-DC': ('District of Columbia', 'Washington D.C.'), 'other:TW': ('Taiwanese',),
         'territory:PR': ('Puerto Rican',)}
AMBIGUOUS = {'georgia', 'washington', 'jordan', 'chad', 'niger', 'congo', 'korea', 'guinea', 'turkey', 'india'}
STOP = re.compile(r'\b(nfl|nba|mlb|nhl|touchdown|playoffs|box office|album|recipe|horoscope|giveaway|sponsored|advertorial|homes for sale)\b')
ACTION = re.compile(r'\b(election|elections|vote[sd]?|voting|government|governor|parliament|legislature|lawmakers|minister|president|sanctions?|tariffs?|treaty|ceasefire|invasion|diplomacy|budget|inflation|trade|regulation|policy|protest[s]?|earthquake|hurricane|wildfire|flood[s]?|outbreak|epidemic|public health)\b')
DISASTER = re.compile(r'\b(earthquake|hurricane|wildfire|flood[s]?|outbreak|epidemic)\b')
HOST = re.compile(r'^(?:will |to |is set to )?(?:hosts?|hosting|welcomes?|venue for)\b')
STALE = re.compile(r'\b(on this day|anniversary|years ago|retrospective|archive photo)\b')
FEDERAL = re.compile(r'\b(white house|u s congress|federal reserve|pentagon|u s supreme court|federal government)\b')


def normalize(text):
    return ' '.join(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold(), re.UNICODE))


def _aliases():
    a = defaultdict(set)
    for entity, name in POOL.items():
        for alias in (name, *EXTRA.get(entity, ())):
            key = normalize(alias)
            if key and key not in AMBIGUOUS:
                a[key].add(entity)
    return {k: next(iter(v)) for k, v in a.items() if len(v) == 1}


ALIASES = _aliases()
PATTERN = re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(a) for a in sorted(ALIASES, key=lambda a:(-len(a),a))) + r')(?!\w)')


def screen(row):
    """Only joint title+geotag evidence can produce a provisional candidate.

    No city guessing, no automatic country parent rollup, no credit based on prominence alone.
    """
    title = normalize(row['title']); tags = row['locs']; themes = set(row['themes'])
    if not set(tags) <= POOL.keys():
        raise ValueError('invalid entity tags')
    hits = [(ALIASES[m.group()], m.start(), m.end()) for m in PATTERN.finditer(title)]
    action = ACTION.search(title)
    topic = 'candidate' if action and themes.intersection(engine.TOPICS) else 'insufficient_evidence'
    if STALE.search(title):
        topic = 'insufficient_evidence'
    if STOP.search(title):
        topic = 'insufficient_evidence' if action else 'rejected'
    decisions = []
    for entity in sorted(set(tags) | {e for e,_,_ in hits}):
        status, reason = 'insufficient_evidence', 'role_or_topic_uncertain'
        if topic == 'rejected':
            status, reason = 'rejected', 'routine_content_signal'
        elif entity not in tags:
            reason = 'title_without_geotag'
        elif entity == 'district:US-DC' and FEDERAL.search(title):
            reason = 'federal_activity_not_local'
        elif topic == 'candidate':
            for e, start, end in hits:
                if e != entity:
                    continue
                prefix = title[:start].strip(); suffix = title[end:].strip()
                # Prefer explicit subject at start; direct disaster location must be named.
                if start == 0 and HOST.search(suffix):
                    reason = 'possible_host_or_location_only'
                    continue
                if (start == 0 and ACTION.search(suffix)) or (DISASTER.search(prefix) and prefix.endswith(' in')):
                    status, reason = 'provisional', 'title_subject_or_disaster_and_topic_geotag'
                    break
                if prefix.endswith((' in', ' at')):
                    reason = 'possible_host_or_location_only'
        decisions.append(dict(entity=entity, status=status, reason=reason))
    return dict(topic=topic, decisions=decisions, version=VERSION)
