"""Derived-row schema v1 and manifest record requirements (shared by store, derive and recovery)."""
from datetime import datetime
import hashlib
from urllib.parse import urlsplit
from .legacy_bridge import engine, optional_entities

ROW_SCHEMA = 1
ROW_KEYS = frozenset({'v', 'rid', 'seen', 'url', 'url_sha1', 'host', 'title', 'themes', 'locs', 'us_ref'})
VERIFIED_REQUIRED = ('provider_bytes', 'provider_md5', 'archive_sha256', 'derived_path', 'derived_sha256', 'derived_bytes', 'rows_written')
ELIGIBLE = frozenset(r['entity_id'] for r in optional_entities.draft_pool(optional_entities.OPTIONAL))


def row_problem(r) -> str | None:
    if not isinstance(r, dict) or set(r) != ROW_KEYS:
        return 'row keys differ from schema v1'
    if type(r['v']) is not int or r['v'] != ROW_SCHEMA:
        return 'unknown row schema version'
    if not all(isinstance(r[k], str) and r[k] for k in ('rid', 'seen', 'url', 'url_sha1', 'host')):
        return 'required row text field empty or not text'
    if not isinstance(r['title'], str) or type(r['us_ref']) is not bool or not isinstance(r['themes'], list) or any(not isinstance(t,str) or not t for t in r['themes']):
        return 'row field type invalid'
    if not isinstance(r['locs'], dict) or not set(r['locs']) <= ELIGIBLE or any(
            not (isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v) and v[0]>0 and v[1]>=-1) for v in r['locs'].values()):
        return 'row locs invalid'
    try:
        t=datetime.fromisoformat(r['seen'])
        if t.tzinfo is None or t.utcoffset() is None or engine.canonical_url(r['url'])!=r['url']:
            return 'invalid timestamp or canonical URL'
        if urlsplit(r['url']).hostname.removeprefix('www.')!=r['host'] or hashlib.sha1(r['url'].encode()).hexdigest()!=r['url_sha1']:
            return 'URL identity mismatch'
    except (ValueError,TypeError,AttributeError,UnicodeError):
        return 'invalid URL or timestamp'
    return None
