"""Check supplied evidence against independent archive replay; no network required."""
import argparse, hashlib, json, sqlite3, tempfile
from pathlib import Path
from engine import connect
from acquire import process, coverage, diagnostics

def verify(folder):
    folder=Path(folder); report=json.loads((folder/'acquisition_report.json').read_text()); orig=sqlite3.connect((folder/'research_v02.sqlite').as_uri()+'?mode=ro',uri=True)
    assert orig.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not orig.execute('PRAGMA foreign_key_check').fetchall()
    slots=orig.execute('SELECT slot,sha256,bytes,md5 FROM verified_slots ORDER BY slot').fetchall()
    assert slots
    with tempfile.TemporaryDirectory() as d:
        db=connect(Path(d)/'replay.sqlite'); outcomes=[]
        for slot,sha,size,md5 in slots:
            p=folder/'raw'/f'{slot}.gkg.csv.zip'; assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
            item=dict(slot=slot,name=p.name,bytes=size,md5=md5)
            def no_network(*args): raise RuntimeError('unexpected download')
            first=process(db,item,folder/'raw',no_network); second=process(db,item,folder/'raw',no_network)
            assert second['status']=='verified previously'; outcomes.append({'first':first,'replay':second})
        for table in ('articles','evidence','batches'):
            assert orig.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall()==db.execute(f'SELECT * FROM {table} ORDER BY 1,2').fetchall(),table
        # Exact archived rows, topic diagnostics and expected coverage must match.
        assert json.loads(json.dumps(diagnostics(db)))==report['diagnostics']; assert coverage(db,[s[0] for s in slots])==report['coverage']
        return {'status':'passed','integrity_check':'ok','foreign_key_check':'ok','tables_match':['articles','evidence','batches'],'diagnostics_match':True,'coverage_match':True,'outcomes':outcomes,'limitation':'Local verification against the captured manifest checksum, not independent re-download; historical multi-slot acquisition remains untested.'}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder'); a=p.parse_args();print(json.dumps(verify(Path(a.folder).resolve()),indent=2))
