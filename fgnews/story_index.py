"""Stage 3D persistent, chronological research grouping; no scoring output."""
import hashlib
import json
import re
import sqlite3
from datetime import timedelta
from .legacy_bridge import acquire, engine, geo_audit
from .screen import normalize
from .classification import classify, ACTION, VERSION as CLASSIFIER
from .gazetteer import Gazetteer

VERSION = 'story-index-v1'
HORIZON = timedelta(hours=48)
NEG = {'not','no','never','without','denies','denied','false'}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def fingerprint(title):
    words = set(title.split())
    return (tuple(sorted(re.findall(r'\b\d+(?:[.,]\d+)?\b', title))),
            tuple(sorted(words & NEG)), tuple(sorted(ACTION.findall(title))))


class StoryIndex:
    """One trusted serialized writer, immutable slot order, explicit epoch.

    Each committed slot persists its canonical metadata digest. A changed or missing
    slot is not silently patched. Rebuild on a separate database for corrections.
    """
    def __init__(self, path, epoch, *, gazetteer=None):
        acquire.stamp(epoch)
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS slots (slot TEXT PRIMARY KEY, digest TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS stories (id TEXT PRIMARY KEY, slot TEXT NOT NULL, title TEXT NOT NULL, tags TEXT NOT NULL, url TEXT NOT NULL, slug TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS story_title ON stories(title,tags,slot);
        CREATE INDEX IF NOT EXISTS story_url ON stories(url,slot);
        CREATE INDEX IF NOT EXISTS story_slug ON stories(slug,tags,slot);
        CREATE TABLE IF NOT EXISTS tokens (token TEXT NOT NULL, story TEXT REFERENCES stories(id), PRIMARY KEY(token,story));
        CREATE TABLE IF NOT EXISTS members (slot TEXT NOT NULL,rid TEXT NOT NULL,url TEXT NOT NULL,story TEXT REFERENCES stories(id),basis TEXT NOT NULL,decision TEXT NOT NULL,PRIMARY KEY(slot,rid,url));
        CREATE INDEX IF NOT EXISTS member_story ON members(story,slot);
        CREATE TABLE IF NOT EXISTS links (story TEXT REFERENCES stories(id), prior TEXT REFERENCES stories(id), reason TEXT NOT NULL, similarity REAL NOT NULL, PRIMARY KEY(story,prior,reason));
        ''')
        self.geo = gazetteer if gazetteer is not None else Gazetteer()
        from .geonames_audit import index_digest
        cfg = dict(epoch=epoch,version=VERSION,classifier=CLASSIFIER,geo=index_digest(self.geo))
        with self.db:
            old = dict(self.db.execute('SELECT key,value FROM config'))
            if old and old != cfg: raise ValueError('index configuration mismatch')
            if not old: self.db.executemany('INSERT INTO config VALUES (?,?)',cfg.items())
        self.epoch = epoch

    def close(self): self.db.close()

    def ingest(self, slot, rows):
        ts = acquire.stamp(slot)
        rows = sorted(rows,key=lambda r:(r['seen'],r['rid'],r['url']))
        keys = [(r['rid'],r['url']) for r in rows]
        if len(set(keys)) != len(keys): raise ValueError('duplicate row identity')
        if any(engine.canonical_url(r['url']) != r['url'] for r in rows): raise ValueError('noncanonical URL')
        checksum = digest(rows)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            old = self.db.execute('SELECT digest FROM slots WHERE slot=?',(slot,)).fetchone()
            if old:
                if old[0] != checksum: raise ValueError('changed historical slot; rebuild required')
                self.db.commit(); return False
            last = self.db.execute('SELECT max(slot) FROM slots').fetchone()[0]
            expected = self.epoch if last is None else acquire.fmt(acquire.stamp(last)+timedelta(minutes=15))
            if slot != expected: raise ValueError('missing or out-of-order slot')
            lower = acquire.fmt(ts-HORIZON)
            for r in rows: self._add(slot,lower,r)
            self.db.execute('INSERT INTO slots VALUES (?,?)',(slot,checksum))
            self.db.commit();return True
        except BaseException:
            self.db.rollback();raise

    def _add(self,slot,lower,r):
        title=normalize(r['title']);tags=canonical(sorted(r['locs']));url=r['url'];slug=geo_audit.slug(url)
        decision=classify(r,self.geo)
        # Identical substantive titles with identical nonempty tags only. Changed URL titles
        # and short/generic headlines remain separate, even for a previously seen URL.
        match=None
        if len(title.split())>=6 and r['locs']:
            match=self.db.execute('SELECT id,url FROM stories WHERE title=? AND tags=? AND slot>=? ORDER BY slot,id LIMIT 1',(title,tags,lower)).fetchone()
        if match:
            sid,basis=match[0],'exact_url_title' if match[1]==url else 'exact_title'
        else:
            sid=digest([VERSION,self.epoch,slot,r['rid'],url]);basis='anchor'
            # Candidate links never merge/suppress. Compare directly with original anchors.
            prior={}
            for pid,pt in self.db.execute('SELECT id,title FROM stories WHERE url=? AND slot>=?',(url,lower)):
                prior[pid]=('same_url_possible_update',1.)
            if slug and r['locs']:
                for pid,pt in self.db.execute('SELECT id,title FROM stories WHERE slug=? AND tags=? AND slot>=?',(slug,tags,lower)):
                    if fingerprint(pt)==fingerprint(title):prior.setdefault(pid,('shared_slug',1.))
            words=set(title.split())
            if len(words)>=7 and r['locs']:
                marks=','.join('?' for _ in words)
                sql=f'SELECT s.id,s.title FROM tokens t JOIN stories s ON t.story=s.id WHERE t.token IN ({marks}) AND s.tags=? AND s.slot>=? GROUP BY s.id HAVING count(*)>=6'
                for pid,pt in self.db.execute(sql,(*sorted(words),tags,lower)):
                    other=set(pt.split());sim=len(words&other)/len(words|other)
                    if sim>=.8 and fingerprint(pt)==fingerprint(title):prior.setdefault(pid,('near_title',sim))
            self.db.execute('INSERT INTO stories VALUES (?,?,?,?,?,?)',(sid,slot,title,tags,url,slug))
            self.db.executemany('INSERT INTO tokens VALUES (?,?)',((w,sid) for w in sorted(words)))
            self.db.executemany('INSERT INTO links VALUES (?,?,?,?)',((sid,pid,reason,sim) for pid,(reason,sim) in sorted(prior.items())))
        self.db.execute('INSERT INTO members VALUES (?,?,?,?,?,?)',(slot,r['rid'],url,sid,basis,canonical(decision)))

    def review(self,start,end):
        """Complete indexed target slots only; one queue item per story/entity.
        Later copies can improve evidence but cannot move anchor into a new window.
        """
        if acquire.stamp(start)>=acquire.stamp(end):raise ValueError('invalid window')
        expected=list(acquire.expected(start,end))
        actual=[r[0] for r in self.db.execute('SELECT slot FROM slots WHERE slot>=? AND slot<? ORDER BY slot',(start,end))]
        if actual!=expected: return dict(status='incomplete',official=False,items=[])
        best={}; priority={'priority':0,'review':1}
        query='SELECT s.id,s.slot,m.slot,m.rid,m.url,m.decision FROM stories s JOIN members m ON m.story=s.id WHERE s.slot>=? AND s.slot<? AND m.slot<? ORDER BY m.slot,m.rid,m.url'
        for sid,anchor,slot,rid,url,raw in self.db.execute(query,(start,end,end)):
            for d in json.loads(raw)['decisions']:
                if d['route'] not in priority:continue
                key=(sid,d['entity']);rank=(priority[d['route']],slot,rid,url)
                if key not in best or rank<best[key][0]:
                    best[key]=(rank,dict(story_id=sid,anchor_slot=anchor,entity=d['entity'],route=d['route'],representative_url=url,record_id=rid,status='insufficient_evidence'))
        return dict(status='provisional',official=False,items=[v[1] for k,v in sorted(best.items())])

    def stats(self):
        return {k:self.db.execute(f'SELECT count(*) FROM {k}').fetchone()[0] for k in ('slots','stories','members','links')}
