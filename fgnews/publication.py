"""Publication timing diagnostics distinct from event/new-development verification."""
from datetime import date,datetime,timezone,timedelta
import re
from urllib.parse import urlsplit

def publication(evidence,url,observed,checked):
    if observed.tzinfo is None or checked.tzinfo is None:raise ValueError('aware timestamps required')
    observed=observed.astimezone(timezone.utc);checked=checked.astimezone(timezone.utc)
    stamps=set();days=set();bad=False;modified=[];hint=None
    match=re.search(r'/(20\d\d)[/-](\d\d)[/-](\d\d)(?:/|-|$)',urlsplit(url).path)
    if match:
        try:hint=date(*map(int,match.groups()))
        except ValueError:pass
    for e in evidence:
        if not isinstance(e,dict):bad=True;continue
        k=e.get('kind');v=e.get('value')
        if k not in ('publication','modified'):continue
        if not isinstance(v,str) or len(v)>100:
            if k=='publication':bad=True
            continue
        try:
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}',v):
                d=date.fromisoformat(v)
                if k=='publication':days.add(d)
                continue
            if not re.match(r'^\d{4}-\d{2}-\d{2}[Tt ]\d\d:\d\d',v):raise ValueError('invalid date')
            t=datetime.fromisoformat(v.replace('Z','+00:00'))
            if t.tzinfo is None or t.utcoffset() is None:
                if k=='publication':days.add(t.date())
            elif k=='publication':stamps.add(t.astimezone(timezone.utc))
            else:modified.append(t.astimezone(timezone.utc))
        except (ValueError,OverflowError):
            if k=='publication':bad=True
    status='publication_unknown';legacy='unknown_or_conflicting'
    if bad or len(stamps)>1 or len(days)>1:status='conflicting_or_invalid_publication'
    elif stamps and days:status='publication_timezone_ambiguous'
    elif stamps:
        p=next(iter(stamps))
        if p>min(observed+timedelta(minutes=15),checked):status='future_publication_signal';legacy='outside_observation_range'
        elif p<observed-timedelta(days=7):status='older_publication_signal';legacy='outside_observation_range'
        elif hint and (observed.date()-hint).days>7:status='old_url_recent_metadata_conflict'
        elif any(m<p for m in modified):status='publication_modification_conflict'
        else:status='recent_publication_signal';legacy=status
    elif days:
        d=next(iter(days));age=(observed.date()-d).days
        if age>8:status='older_date_only_signal';legacy='outside_observation_range'
        elif age< -1:status='future_date_only_signal';legacy='outside_observation_range'
        else:status='date_only_or_naive_needs_timezone'
    elif hint and (observed.date()-hint).days>7:status='old_url_hint_only'
    elif modified:status='modified_only'
    return dict(status=status,legacy=legacy,publication_instants=len(stamps),uncertain_days=len(days),
                modification_instants=len(set(modified)),url_date_hint=hint.isoformat() if hint else None,new_development='unresolved')
