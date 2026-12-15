"""Stage 3C topic/role candidate routing. Metadata is not verified evidence."""
import re
from collections import defaultdict
from .gazetteer import Gazetteer, tokens, POOL
from .screen import screen
from .legacy_bridge import engine

VERSION = 'topic-role-v2'
TOPICS = {
    'elections_government': r'elections?|referendums?|ballots?|voting|voters?|government|governors?|parliament|legislature|lawmakers?|ministers?|president|mayors?|cabinet|council|constitution|legislation|regulations?|policies|policy|court rulings?|supreme court|impeachment',
    'international_affairs': r'sanctions?|tariffs?|treaties|treaty|ceasefire|diplomacy|diplomatic|summit|embassy|ambassador|invasion|military|troops|peace talks|armed conflict|war|refugees?|asylum|humanitarian aid',
    'public_economy': r'inflation|interest rates?|central bank|budget|taxes|taxation|unemployment|gdp|recession|trade|exports?|imports?|public spending|public debt|labor strike|union strike',
    'disaster': r'earthquakes?|hurricanes?|wildfires?|floods?|tornadoes?|typhoons?|tsunamis?|evacuation orders?|natural disaster',
    'public_health': r'outbreaks?|epidemics?|pandemics?|public health|vaccination campaign|health emergency|disease surveillance',
    'civil_society': r'protests?|demonstrations?|civil rights|human rights|migration policy|corruption investigation|public infrastructure',
}
PATTERNS = {k: re.compile(r'\b(?:'+v+r')\b') for k,v in TOPICS.items()}
EXCLUDE = re.compile(r'\b(?:nfl|nba|mlb|nhl|touchdowns?|playoffs?|box office|album|trailer|recipe|horoscope|giveaway|sponsored|advertorial|homes for sale|celebrity gossip|shopping deals|personal finance tips|fantasy football)\b')
ROUTINE_CRIME = re.compile(r'\b(?:arrested|charged|robbery|burglary|shoplifting|murder trial|traffic crash)\b')
STALE = re.compile(r'\b(?:on this day|anniversary|years ago|retrospective|archive photo|throwback)\b')
ACTION = re.compile(r'\b(?:approves?|approved|passes?|passed|adopts?|adopted|announces?|announced|proposes?|proposed|rejects?|rejected|signs?|signed|imposes?|imposed|lifts?|lifted|bans?|banned|votes?|voted|elects?|elected|holds?|held|launches?|launched|orders?|ordered|declares?|declared|issues?|issued|raises?|raised|cuts?|cut|agrees?|agreed|negotiates?|negotiated|sues?|sued|rules?|ruled|enacts?|enacted|resigns?|resigned|wins?|won)\b')
HOST = re.compile(r'^(?:(?:will|to|is|set|the|government|president|minister|city|council|capital) )*(?:hosts?|hosted|hosting|welcomes?|venue for)\b')
FEDERAL = re.compile(r'\b(?:white house|u s congress|us congress|federal reserve|pentagon|u s supreme court|us supreme court|federal government)\b')
DISASTER = PATTERNS['disaster']
HEALTH = PATTERNS['public_health']
AFFECTED = re.compile(r'\b(?:sanctions? (?:on|against)|tariffs? (?:on|against)|aid (?:to|for)|invasion of|evacuation orders? for)$')
DIRECT_LOCATION = re.compile(r'\b(?:in|across|hits?|strikes?)$')
LOCAL_ACTOR = re.compile(r'^(?:(?:state|city|local|regional|provincial) )?(?:government|governor|mayor|council|legislature|lawmakers|parliament|minister|president|cabinet)\b')


def classify(row, gazetteer=None):
    """Preserve discovery union. Candidate = review priority, never qualified credit.

    Entity-role patterns are conservative English headline heuristics. GKG observation
    time is not publication time: freshness remains unknown absent verified evidence.
    """
    if gazetteer is None:
        gazetteer = Gazetteer()
    legacy = screen(row)
    words = tokens(row['title']); title = ' '.join(words); tags = set(row['locs'])
    mentions = gazetteer.recognize(row['title'], tags)
    channels = defaultdict(set)
    for e in tags:
        channels[e].add('gkg')
    for d in legacy['decisions']:
        channels[d['entity']].add('screen_v1')
    for m in mentions:
        for e in m['candidates']:
            channels[e].add('gazetteer')
    hits = {k: sorted({m.group() for m in p.finditer(title)}) for k,p in PATTERNS.items() if p.search(title)}
    theme = bool(set(row['themes']) & engine.TOPICS)
    exclusion = EXCLUDE.search(title)
    stale = bool(STALE.search(title))
    if exclusion and not hits and not theme:
        topic = 'rejected'
    elif exclusion or stale or (ROUTINE_CRIME.search(title) and not hits):
        topic = 'uncertain'
    elif hits:
        topic = 'headline_signal'
    elif theme:
        topic = 'metadata_signal'
    else:
        topic = 'uncertain'
    decisions = []
    for e in sorted(channels):
        status = 'insufficient_evidence'; role = 'unresolved'; reason = 'no_explicit_role'
        relevant = [m for m in mentions if e in m['candidates']]
        if topic == 'rejected':
            status,reason = 'rejected','routine_content_signal'
        elif stale:
            reason = 'possible_stale_report'
        elif e not in tags:
            reason = 'no_geotag_corroboration'
        elif (e.startswith('state:') or e == 'district:US-DC') and FEDERAL.search(title):
            reason = 'federal_context_requires_local_evidence'
        elif topic == 'headline_signal':
            for m in relevant:
                if m['status'] != 'corroborated_mention':
                    reason = 'ambiguous_geography'; continue
                a,b = m['start_token'],m['end_token']; prefix=' '.join(words[:a]); suffix=' '.join(words[b:])
                if a == 0 and HOST.search(suffix):
                    role,reason='host_only','possible_host_only';continue
                if ((DISASTER.search(prefix) or HEALTH.search(prefix)) and DIRECT_LOCATION.search(prefix)) or AFFECTED.search(prefix):
                    role,reason='directly_affected','explicit_affected_pattern';status='provisional';break
                # Only an action near the subject, not anywhere in the headline.
                # For city/region names require a local governmental actor rather than metonymy.
                registry_name = ' '.join(tokens(POOL[e]['name']))
                actor_ok = m['text']==registry_name or bool(LOCAL_ACTOR.search(suffix))
                if a == 0 and actor_ok and (ACTION.match(suffix) or (LOCAL_ACTOR.search(suffix) and ACTION.search(' '.join(words[b:b+7])))):
                    role,reason='substantive_actor','explicit_subject_action';status='provisional';break
                if prefix.endswith((' in',' at',' near')):
                    role,reason='possible_incidental','location_without_direct_role'
        # Require article retrieval even for provisional roles: publication timing unknown.
        route = ('priority' if status=='provisional' else 'review' if topic in ('headline_signal','metadata_signal') or (topic=='uncertain' and (hits or theme)) else 'defer')
        decisions.append(dict(entity=e,status=status,role=role,reason=reason,route=route,channels=sorted(channels[e])))
    return dict(version=VERSION,official=False,freshness='possible_stale' if stale else 'unknown',topic=topic,
                categories=hits,metadata_topic=theme,decisions=decisions)
