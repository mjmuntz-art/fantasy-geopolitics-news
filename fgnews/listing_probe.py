"""One bounded latest-listing probe. No archive, article or master listing fetch."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from .cloud_transport import GdeltTransport
from .listing_cache import ListingCache,read_latest
from .slots import stamp

def run(opener=None,now=None):
    t=time.monotonic()
    net=opener if opener is not None else GdeltTransport(seconds=30,byte_limit=65537,request_limit=1)
    data=read_latest(net);now=now or datetime.now(timezone.utc)
    with TemporaryDirectory() as temp:
        c=ListingCache(Path(temp)/'latest.json')
        slot=c.observe(data,now)
        assert c.range_provider(now)({slot})[slot]['slot']==slot
        return dict(official=False,mode='listing_only',requests=1,body_bytes=len(data),slot=slot,observed_at=now.isoformat(),slot_age_minutes=round((now-stamp(slot)).total_seconds()/60,2),seconds=round(time.monotonic()-t,3),archive_requests=0,cache_roundtrip=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--authorize',required=True,choices=['LATEST_LISTING_ONLY']);p.parse_args()
    print(json.dumps(run(),sort_keys=True))
