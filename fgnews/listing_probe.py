"""One bounded latest-listing probe. No archive, article or master listing fetch."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from .cloud_transport import GdeltTransport
from .listing_cache import ListingCache,read_latest,parse_latest
from .slots import stamp

def run(opener=None,now=None):
    t=time.monotonic()
    net=opener if opener is not None else GdeltTransport(seconds=30,byte_limit=65537,request_limit=1)
    data=read_latest(net);now=now or datetime.now(timezone.utc)
    with TemporaryDirectory() as temp:
        c=ListingCache(Path(temp)/'latest.json')
        result=dict(official=False,mode='listing_only',requests=1,body_bytes=len(data),observed_at=now.isoformat(),archive_requests=0,cache_roundtrip=False)
        try:
            item=parse_latest(data);slot=item['slot']
            result.update(slot=slot,slot_age_minutes=round((now-stamp(slot)).total_seconds()/60,2))
            c.observe(data,now)
            if c.range_provider(now)({slot})[slot]!=item:raise ValueError('cache roundtrip mismatch')
            result.update(status='accepted',cache_roundtrip=True)
        except (ValueError,UnicodeError) as e:
            result.update(status='rejected',reason=str(e))
        result['seconds']=round(time.monotonic()-t,3)
        return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--authorize',required=True,choices=['LATEST_LISTING_ONLY']);p.parse_args()
    result=run();print(json.dumps(result,sort_keys=True));raise SystemExit(0 if result['cache_roundtrip'] else 2)
