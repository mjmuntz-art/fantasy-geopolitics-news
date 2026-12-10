"""Synthetic GKG archives and a fake GDELT file server for offline tests. No real publisher data."""
import hashlib
import io
import zipfile

BASE = 'https://data.gdeltproject.org/gdeltv2/'


def loc(kind, name, cc, adm='', off=10):
    return f'{kind}#{name}#{cc}#{adm}##0#0#id#{off}'


def gkg_row(i, url, locs, themes='ELECTION;GENERAL_GOVERNMENT', seen='20261210120000', title='Synthetic headline', web=True):
    cols = [''] * 27
    cols[0] = f'{seen}-{i}'
    cols[1] = seen
    cols[2] = '1' if web else '2'
    cols[3] = 'example'
    cols[4] = url
    cols[7] = themes
    cols[10] = ';'.join(locs)
    cols[26] = f'<PAGE_TITLE>{title}</PAGE_TITLE>'
    return '\t'.join(cols)


def archive(slot, rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo(f'{slot}.gkg.csv', date_time=(2026, 12, 10, 0, 0, 0))
        z.writestr(info, '\n'.join(rows) + '\n')
    return buf.getvalue()


def default_rows(slot, n=3, shared_url=None):
    rows = [gkg_row(i, f'https://news{i}.example.com/{slot}/story-{i}', [loc(1, 'Japan', 'JA', off=5 + i), loc(2, 'Illinois', 'US', 'USIL', 40), loc(1, 'United States', 'US', off=90)], seen=slot) for i in range(n)]
    if shared_url:
        rows.append(gkg_row(99, shared_url, [loc(1, 'Kenya', 'KE', off=3)], seen=slot))
    return rows


class FakeServer:
    """Serves masterfilelist.txt and archives; supports injected failures."""

    def __init__(self, archives: dict[str, bytes]):
        self.archives = dict(archives)
        self.listed = set(archives)
        self.corrupt_md5 = set()
        self.fail_listing = False
        self.serve_override = {}  # slot -> bytes served instead of the listed archive
        self.archive_requests = []
        self.listing_requests = 0

    def masterlist(self) -> bytes:
        lines = []
        for slot in sorted(self.listed):
            data = self.archives[slot]
            md5 = '0' * 32 if slot in self.corrupt_md5 else hashlib.md5(data).hexdigest()
            lines.append(f'{len(data)} {md5} {BASE}{slot}.gkg.csv.zip')
        return ('\n'.join(lines) + '\n').encode()

    def __call__(self, url, timeout=60):
        name = url.rsplit('/', 1)[-1]
        if name == 'masterfilelist.txt':
            self.listing_requests += 1
            if self.fail_listing:
                raise OSError('listing unavailable')
            return io.BytesIO(self.masterlist())
        slot = name.split('.')[0]
        self.archive_requests.append(slot)
        if slot not in self.archives:
            raise OSError('404')
        return io.BytesIO(self.serve_override.get(slot, self.archives[slot]))


def make_verified(store, slot, rows=None):
    """Record a genuinely verified slot (real archive -> derived payload -> manifest), as the collector does."""
    import hashlib as _h
    from fgnews.derive import derive_rows
    data = archive(slot, rows or default_rows(slot))
    out, stats = derive_rows(data)
    rel, dsha, dbytes = store.write_derived(slot, out)
    return store.record_attempt(slot, 'verified', provider_bytes=len(data), provider_md5=_h.md5(data).hexdigest(),
                                archive_sha256=_h.sha256(data).hexdigest(), derived_path=rel, derived_sha256=dsha,
                                derived_bytes=dbytes, **stats)
