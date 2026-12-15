"""One manually authorized, ephemeral, aggregate-only GDELT acquisition smoke test."""
import argparse
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from .collector import collect
from .recovery import Policy, completeness
from .slots import stamp, fmt, latest_settled_slot, expected
from .store import Store
from .cloud_transport import GdeltTransport

def run(start,end,*,opener=None,now=None):
    now=now or datetime.now(timezone.utc)
    delta=stamp(end)-stamp(start)
    if not timedelta(minutes=15)<=delta<=timedelta(hours=1):
        raise ValueError('smoke range must be 1–4 consecutive slots')
    if stamp(end)>stamp(latest_settled_slot(now))+timedelta(minutes=15):
        raise ValueError('range not settled')
    if stamp(start)<now-timedelta(days=7):
        raise ValueError('smoke range older than seven days')
    n=len(list(expected(start,end)))
    net=opener or GdeltTransport()
    with TemporaryDirectory(prefix='fg_smoke_') as d:
        report=collect(d,now=now,opener=net,epoch=start,recover_range=(start,end),
                       policy=Policy(max_slots=n,reserve_recent=0),time_budget_s=180)
        coverage=completeness(Store(d),start,end)
        return dict(official=False,mode='ephemeral_metadata_smoke',start=start,end_exclusive=end,
                    expected=n,verified=coverage['verified'],complete=coverage['complete'],
                    status_counts=report['status_counts'],totals=report['totals'],network=report['network'],
                    seconds=report['seconds'],store_bytes_after=report['store_bytes_after'],
                    fatal=bool(report.get('fatal_error')),stopped_for_time_budget=bool(report.get('stopped_for_time_budget')))
def main():
    p=argparse.ArgumentParser();p.add_argument('start');p.add_argument('end')
    p.add_argument('--authorize',required=True,choices=['BOUNDED_METADATA_SMOKE'])
    a=p.parse_args()
    result=run(a.start,a.end);print(json.dumps(result,indent=2))
    return 0 if result['complete'] else 2
if __name__=='__main__':raise SystemExit(main())
