"""Latest-listing observation cache, offline-testable. Not an archive completeness claim."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from .legacy_bridge import acquire
from .store import atomic_write,dumps
from .limits import MAX_ARCHIVE_BYTES
MAX_BYTES=65536
MAX_ENTRIES=672

def aware(t):
    if not isinstance(t,datetime) or t.tzinfo is None or t.utcoffset() is None:raise ValueError('aware time required')
    return t.astimezone(timezone.utc)

def parse_latest(data):
    if not isinstance(data,bytes) or len(data)>MAX_BYTES:raise ValueError('latest listing size limit')
    items=acquire.parse_manifest(data.splitlines())
    if len(items)!=1:raise ValueError('latest listing must contain exactly one GKG slot')
    item=next(iter(items.values()))
    if item['bytes']>MAX_ARCHIVE_BYTES:raise ValueError('archive exceeds limit')
    return item

def read_latest(opener):
    with opener(acquire.BASE+'lastupdate.txt') as f:
        return f.read(MAX_BYTES+1)

class ListingCache:
    """Single serialized writer. Observations do not substitute for a fresh provider audit."""
    def __init__(self,path):
        self.path=Path(path)
    def load(self):
        if not self.path.exists():return {}
        if self.path.stat().st_size>1024**2:raise ValueError('listing cache size limit')
        d=json.loads(self.path.read_text())
        if d.get('version')!=1 or not isinstance(d.get('entries'),dict) or len(d['entries'])>MAX_ENTRIES:raise ValueError('invalid listing cache')
        for slot,r in d['entries'].items():
            acquire.stamp(slot);item=r['item']
            if item!=acquire.parse_manifest([f"{item['bytes']} {item['md5']} {acquire.BASE}{slot}.gkg.csv.zip"])[slot] or item['bytes']>MAX_ARCHIVE_BYTES:raise ValueError('invalid cache entry')
            aware(datetime.fromisoformat(r['observed_at']))
        return d['entries']
    def observe(self,data,now):
        now=aware(now);item=parse_latest(data);slot=item['slot']
        if not now-timedelta(hours=24)<=acquire.stamp(slot)<=now:raise ValueError('latest slot outside observation range')
        entries=self.load();old=entries.get(slot)
        if old and old['item']!=item:raise ValueError('provider listing conflict; use master listing and explicit review')
        if old and aware(datetime.fromisoformat(old['observed_at']))>now:raise ValueError('observation time moved backwards')
        entries[slot]=dict(item=item,observed_at=now.isoformat())
        entries={k:entries[k] for k in sorted(entries)[-MAX_ENTRIES:]}
        atomic_write(self.path,dumps(dict(version=1,entries=entries)));return slot
    def range_provider(self,now,max_age_hours=24):
        """Only for explicit range collection with no provider audit; fail if ANY slot absent/stale."""
        now=aware(now)
        if type(max_age_hours) is not int or not 1<=max_age_hours<=24:raise ValueError('invalid freshness bound')
        def provider(wanted):
            entries=self.load();out={}
            for slot in wanted:
                r=entries.get(slot)
                if not r or not timedelta(0)<=now-aware(datetime.fromisoformat(r['observed_at']))<=timedelta(hours=max_age_hours):
                    raise ValueError('cached listing incomplete; master listing recovery required')
                out[slot]=r['item']
            return out
        provider.name='cached-latest-explicit-range'
        return provider
