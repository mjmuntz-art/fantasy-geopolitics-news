"""Private restart-safe request reservations and evidence metadata (no article bodies)."""
import json
import os
from pathlib import Path
import sqlite3
import time
from datetime import datetime,timezone
from hashlib import sha256

class Journal:
    def __init__(self,path,run_id):
        p=Path(path);p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        if p.is_symlink() or p.parent.is_symlink() or p.parent.stat().st_mode&0o077:raise ValueError('private directory required')
        if not p.exists():
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        if p.stat().st_mode&0o077:raise ValueError('private file required')
        self.db=sqlite3.connect(p);self.run_id=run_id
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY,run TEXT NOT NULL,url TEXT NOT NULL,host TEXT NOT NULL,kind TEXT NOT NULL,started REAL NOT NULL,charged INTEGER NOT NULL,outcome TEXT NOT NULL,http INTEGER, UNIQUE(run,url));
        CREATE TABLE IF NOT EXISTS evidence(run TEXT NOT NULL,rid TEXT NOT NULL,url TEXT NOT NULL,record TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(run,rid,url));
        ''')
    def close(self):self.db.close()
    def remaining_bytes(self,limit):
        return limit-self.db.execute('SELECT coalesce(sum(charged),0) FROM attempts WHERE run=?',(self.run_id,)).fetchone()[0]
    def last_host(self,host):
        return self.db.execute('SELECT max(started) FROM attempts WHERE host=?',(host,)).fetchone()[0]
    def reserve(self,url,host,kind,cap,limit,host_limit,byte_limit):
        from .publisher_transport import Refused
        self.db.execute('BEGIN IMMEDIATE')
        try:
            n,h=self.db.execute('SELECT count(*),coalesce(sum(host=?),0) FROM attempts WHERE run=?',(host,self.run_id)).fetchone()
            if n>=limit or h>=host_limit or cap>self.remaining_bytes(byte_limit):raise Refused('request_budget')
            if self.db.execute('SELECT 1 FROM attempts WHERE run=? AND url=?',(self.run_id,url)).fetchone():raise Refused('already_attempted')
            row=self.db.execute('INSERT INTO attempts(run,url,host,kind,started,charged,outcome) VALUES (?,?,?,?,?,?,?)',(self.run_id,url,host,kind,time.time(),cap,'reserved'))
            self.db.commit();return row.lastrowid
        except BaseException:self.db.rollback();raise
    def finish(self,attempt,outcome,http,charged):
        with self.db:
            self.db.execute('UPDATE attempts SET outcome=?,http=?,charged=? WHERE id=? AND run=? AND outcome=?',(outcome,http,charged,attempt,self.run_id,'reserved'))
    def record(self,r,source):
        # Only allowlisted metadata. Extract body is used transiently in memory.
        fields=('status','sha256','checked_at','freshness','extract_chars','html_sha256','policy_id','robots_sha256','extraction_method','extractor_version','paragraph_count','duplicate_paragraphs_removed','quality','strict_extract_status','strict_extract_chars')
        obj={k:source[k] for k in fields if k in source}
        obj.update(official=False,record_id=r['rid'],url=r['url'],slot=r['slot'])
        data=json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False)
        if len(data)>32768:raise ValueError('evidence metadata limit')
        with self.db:self.db.execute('INSERT OR IGNORE INTO evidence VALUES (?,?,?,?,?)',(self.run_id,r['rid'],r['url'],data,sha256(data.encode()).hexdigest()))
    def lookup(self,r):
        row=self.db.execute('SELECT record,digest FROM evidence WHERE run=? AND rid=? AND url=?',(self.run_id,r['rid'],r['url'])).fetchone()
        if row is None:return None
        if sha256(row[0].encode()).hexdigest()!=row[1]:raise ValueError('evidence digest mismatch')
        return json.loads(row[0])
    def stats(self):
        return dict(requests=self.db.execute('SELECT count(*) FROM attempts WHERE run=?',(self.run_id,)).fetchone()[0],
                    charged_bytes=self.db.execute('SELECT coalesce(sum(charged),0) FROM attempts WHERE run=?',(self.run_id,)).fetchone()[0],
                    request_outcomes=dict(self.db.execute('SELECT outcome,count(*) FROM attempts WHERE run=? GROUP BY outcome',(self.run_id,))),
                    evidence_records=self.db.execute('SELECT count(*) FROM evidence WHERE run=?',(self.run_id,)).fetchone()[0])
