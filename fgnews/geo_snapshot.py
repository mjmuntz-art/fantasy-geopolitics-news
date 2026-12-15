"""Restore one approved, byte-pinned GeoNames snapshot into a research gazetteer."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory
from .geonames_audit import FILES, download, unpack, index_digest
from .gazetteer import Gazetteer

def read_pinned(root,pin):
    if pin.get('official') is not False or set(pin['datasets'])!=set(FILES):raise ValueError('invalid geographic snapshot manifest')
    result={}
    for name,cap in FILES.items():
        p=Path(root)/name;item=pin['datasets'][name]
        if p.is_symlink() or p.stat().st_size>cap or p.stat().st_size!=item['bytes']:raise ValueError('geographic file size mismatch')
        data=p.read_bytes()
        if sha256(data).hexdigest()!=item['sha256']:raise ValueError('geographic snapshot digest mismatch')
        result[name]=data
    return result

def load(root,pin):
    files=read_pinned(root,pin);cities=unpack(files['cities1000.zip'])
    if sha256(cities).hexdigest()!=pin['city_text_sha256']:raise ValueError('extracted snapshot mismatch')
    g=Gazetteer()
    with TemporaryDirectory() as d:
        for name,data,kind in [('cities1000.txt',cities,'cities'),('admin1CodesASCII.txt',files['admin1CodesASCII.txt'],'admin1')]:
            p=Path(d)/name;p.write_bytes(data);g.import_geonames(p,kind,sha256(data).hexdigest())
    if index_digest(g)!=pin['index_sha256']:raise ValueError('geographic index mismatch')
    return g

def fetch_snapshot(root,pin):
    root=Path(root)
    if root.exists():raise ValueError('new snapshot directory required')
    root.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=root.parent) as d:
        stage=Path(d)/'snapshot';stage.mkdir()
        deadline=time.monotonic()+180
        for name in FILES:(stage/name).write_bytes(download(name,deadline))
        g=load(stage,pin)
        (stage/'ATTRIBUTION.txt').write_text('GeoNames geographical data: https://www.geonames.org/ and https://download.geonames.org/export/dump/\\nCC BY 4.0: https://creativecommons.org/licenses/by/4.0/\\nSource files unmodified; normalized entity index built separately by Fantasy Geopolitics.\\n',encoding='utf8')
        stage.rename(root)
    return g

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--pin',default='geonames_snapshot.json');p.add_argument('--download',action='store_true');a=p.parse_args()
    pin=json.loads(Path(a.pin).read_text())
    g=fetch_snapshot(a.directory,pin) if a.download else load(a.directory,pin)
    print(json.dumps(dict(official=False,aliases=len(g.index),index_sha256=index_digest(g),external_loaded=True)))
