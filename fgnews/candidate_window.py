"""Read-only provisional ledger from a complete collector snapshot."""
from datetime import timedelta
from .legacy_bridge import acquire
from .stories import HORIZON, cluster, summarize
from .screen import VERSION as SCREEN_VERSION
from .stories import VERSION as STORY_VERSION


def build(store, start, end, context_start):
    """Requires at least 48h context; uses shared collector lock for a consistent read.

    The epoch/long-term story boundary remains a research limitation. Never an official export.
    """
    from .collector import Lock
    from .recovery import completeness
    if acquire.stamp(start) >= acquire.stamp(end) or acquire.stamp(start)-acquire.stamp(context_start) < HORIZON:
        raise ValueError('invalid window or insufficient lookback')
    if acquire.stamp(end)-acquire.stamp(context_start) > timedelta(days=10):
        raise ValueError('research window exceeds bounded ten-day span')
    with Lock(store.root, 'candidate-window'):
        coverage = completeness(store, context_start, end)
        result = dict(start=start, end_exclusive=end, context_start=context_start, coverage=coverage,
                      screen_version=SCREEN_VERSION, story_version=STORY_VERSION, official=False,
                      status='incomplete' if not coverage['complete'] else 'provisional', pairs=[])
        if not coverage['complete']:
            return result
        slots = list(acquire.expected(context_start,end))
        stories = cluster((s,r) for s in slots for r in store.read_derived(s,verify=True))
        result['pairs'] = summarize(stories,start,end)
        result['stories'] = stories
        return result
