"""Derived-row schema v1 and manifest record requirements (shared by store, derive and recovery)."""
ROW_SCHEMA = 1
ROW_KEYS = frozenset({'v', 'rid', 'seen', 'url', 'url_sha1', 'host', 'title', 'themes', 'locs', 'us_ref'})
VERIFIED_REQUIRED = ('provider_bytes', 'provider_md5', 'archive_sha256', 'derived_path', 'derived_sha256', 'derived_bytes', 'rows_written')


def row_problem(r) -> str | None:
    if not isinstance(r, dict) or set(r) != ROW_KEYS:
        return 'row keys differ from schema v1'
    if r['v'] != ROW_SCHEMA:
        return 'unknown row schema version'
    if not all(isinstance(r[k], str) and r[k] for k in ('rid', 'seen', 'url', 'url_sha1', 'host')):
        return 'required row text field empty or not text'
    if not isinstance(r['title'], str) or not isinstance(r['us_ref'], bool) or not isinstance(r['themes'], list):
        return 'row field type invalid'
    if not isinstance(r['locs'], dict) or 'country:US' in r['locs'] or any(
            not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) for x in v)) for v in r['locs'].values()):
        return 'row locs invalid'
    return None
