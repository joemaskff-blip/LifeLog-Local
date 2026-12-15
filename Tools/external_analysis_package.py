#!/usr/bin/env python3
"""Reviewed aggregate export to a local deterministic ZIP, with no network/send path."""
from __future__ import annotations
from collections import Counter
import argparse
import contextlib
import csv
import datetime as dt
import errno
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile

spec=importlib.util.spec_from_file_location('analysis_package_gate',Path(__file__).resolve().with_name('local_vault_read.py'))
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)

PLAN='external-analysis-plan.json'
GRANT='external-analysis-grant.json'
AUDIT='external-analysis-audit.ndjson'
PLAN_SCHEMA='lifelog.external-analysis-plan.v1'
GRANT_SCHEMA='lifelog.external-analysis-grant.v1'
DATA_SCHEMA='lifelog.external-analysis.v1'
MANIFEST_SCHEMA='lifelog.external-analysis-manifest.v1'
MAX_PACKAGE=128<<10
MAX_DAYS=7
AUDIENCE='review_before_manual_external_transfer'
FILES=('data-dictionary.json','observations.csv','observations.json','observations.jsonl','observations.md')
MANIFEST='manifest.json'
FIELDS=('day','category','record_count','archive_status')
FOREGROUND='observed_foreground_union_ms'
TIME_FIELDS=('day','category','observed_foreground_ms','coverage_status')


def need(ok):
    if not ok:raise ValueError('analysis package denied')


def jbytes(x):
    return (json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode('utf8')


def sha(x):
    return gate.digest(x)


def parse_plan(raw):
    p=gate.strict_json(raw)
    need(isinstance(p,dict) and set(p) in ({'schema','from_day','through_day','categories','purpose'},
                      {'schema','from_day','through_day','categories','purpose','metric'})
         and p['schema']==PLAN_SCHEMA and p['purpose']==AUDIENCE)
    first,last=gate.date(p['from_day']),gate.date(p['through_day'])
    need(0<=(last-first).days<MAX_DAYS)
    allowed=frozenset(gate.kinds(p['categories']))
    if 'metric' in p:need(p['metric']==FOREGROUND and allowed=={'activity'})
    return first,last,allowed


def day_list(first,last):
    return [(first+dt.timedelta(days=i)).isoformat() for i in range((last-first).days+1)]


def time_projection(scope):
    return scope.get('metric')==FOREGROUND


def dictionary(scope):
    if time_projection(scope):
        return dict(schema='lifelog.external-analysis-dictionary.v1',timezone='UTC+08:00',
                    fields={
                        'day':'Beijing calendar day; ISO YYYY-MM-DD',
                        'category':'Explicitly consented fixed activity category',
                        'observed_foreground_ms':'Union of eligible observed foreground intervals across devices in milliseconds; null/blank/em dash means no reliable timed interval',
                        'coverage_status':'observed, partial, or unknown. None establishes complete day observation'},
                    notes=['Same interval and clock rules as the CP21 dashboard, with stricter external exclusions',
                           'No device/app labels or exact timestamp endpoints',
                           'No attention inference or time imputation'])
    return dict(schema='lifelog.external-analysis-dictionary.v1',timezone='UTC+08:00',
                fields={
                    'day': 'Beijing calendar day; ISO YYYY-MM-DD',
                    'category': 'One explicitly approved fixed LifeLog record category',
                    'record_count': 'Nonnegative count of eligible records in this committed local archive; null/blank/em dash means archive unavailable',
                    'archive_status': 'committed or unavailable; committed is not full-day observation and zero is not proof of no activity'},
                notes=['activity counts open/close records, not time, attention, or number of sessions',
                       'Current hidden, excluded, corrected and flagged records are omitted',
                       'No record excerpts, application labels, assets, identifiers, or destination credentials'])


def document(scope,rows):
    if time_projection(scope):
        observed=[r['observed_foreground_ms'] for r in rows if r['observed_foreground_ms'] is not None]
        states=Counter(r['coverage_status'] for r in rows)
        status='unknown' if states['unknown']==len(rows) else 'observed' if states['observed']==len(rows) else 'partial'
        return dict(schema=DATA_SCHEMA,scope=scope,observations=rows,
                    coverage=dict(status=status,days_total=len(rows),days_partial=states['partial'],
                                  days_unknown=states['unknown'],days_with_intervals=len(observed),
                                  observed_foreground_ms=sum(observed) if observed else None,
                                  unknown_minutes=None,complete_day_observation=False))
    all_days={r['day'] for r in rows}
    present={r['day'] for r in rows if r['archive_status']=='committed'}
    coverage='unknown' if not present else 'partial' if present!=all_days else 'committed_archives_available'
    return dict(schema=DATA_SCHEMA,scope=scope,
                coverage=dict(status=coverage,days_total=len(all_days),days_committed=len(present),
                              days_unavailable=len(all_days-present),observed_minutes=None,complete_day_observation=False),
                observations=rows)


def render(doc):
    rows=doc['observations'];scope=doc['scope']
    stream=io.StringIO(newline='')
    timed=time_projection(scope)
    writer=csv.DictWriter(stream,fieldnames=TIME_FIELDS if timed else FIELDS,lineterminator='\n')
    writer.writeheader();writer.writerows(rows)
    lines=['# LifeLog aggregate observations','',
           f"Period: {scope['from_day']} to {scope['through_day']} (UTC+08:00)."]
    if timed:
        lines+=['Observed foreground unions only; missing time is unknown, not a zero.','',
                '| Day | Category | Observed foreground (ms) | Coverage |','|---|---|---:|---|']
    else:
        lines+=['Approved archive counts only; missing archives are unknown. A zero is not full-day coverage.','',
                '| Day | Category | Eligible records | Archive |','|---|---|---:|---|']
    for row in rows:
        metric,status=('observed_foreground_ms','coverage_status') if timed else ('record_count','archive_status')
        n='—' if row[metric] is None else str(row[metric])
        lines.append(f"| {row['day']} | {row['category']} | {n} | {row[status]} |")
    return {'data-dictionary.json':jbytes(dictionary(scope)),'observations.csv':stream.getvalue().encode(),
            'observations.json':jbytes(doc),'observations.jsonl':b''.join(jbytes(row) for row in rows),
            'observations.md':('\n'.join(lines)+'\n').encode()}


def fingerprint(files,scope):
    return dict(schema=MANIFEST_SCHEMA,scope=scope,aggregate_only=True,transfer='none',
                files=[dict(name=n,bytes=len(files[n]),sha256=sha(files[n])) for n in FILES])


def pack(doc):
    files=render(doc)
    files[MANIFEST]=jbytes(fingerprint(files,doc['scope']))
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as archive:
        for name in [*FILES,MANIFEST]:
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=(stat.S_IFREG|0o600)<<16
            archive.writestr(info,files[name])
    raw=stream.getvalue();need(len(raw)<=MAX_PACKAGE)
    return raw


def verify_bytes(raw):
    need(len(raw)<=MAX_PACKAGE)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries=archive.infolist()
        need([x.filename for x in entries]==[*FILES,MANIFEST])
        need(all(x.compress_type==zipfile.ZIP_STORED and x.file_size==x.compress_size
                 and not x.flag_bits&1 and stat.S_ISREG(x.external_attr>>16)
                 for x in entries) and sum(i.file_size for i in entries)<=MAX_PACKAGE)
        # Never extract paths. Only these exact six bounded stored members exist.
        files={i.filename:archive.read(i) for i in entries}
    doc=gate.strict_json(files['observations.json'])
    need(isinstance(doc,dict) and set(doc)=={'schema','scope','coverage','observations'} and doc['schema']==DATA_SCHEMA)
    first,last,allowed=parse_plan(jbytes(doc['scope']))
    rows=doc['observations'];expected=[(d,k) for d in day_list(first,last) for k in sorted(allowed)]
    need(isinstance(rows,list) and len(rows)==len(expected))
    statuses={};timed=time_projection(doc['scope'])
    for row,(day,kind) in zip(rows,expected):
        need(isinstance(row,dict) and set(row)==set(TIME_FIELDS if timed else FIELDS)
             and row['day']==day and row['category']==kind)
        if timed:
            status,n=row['coverage_status'],row['observed_foreground_ms']
            need(status in ('unknown','partial','observed') and
                 ((n is None and status in ('unknown','partial')) or
                  (type(n) is int and 0<n<=86400000 and status in ('observed','partial'))))
        else:
            status,n=row['archive_status'],row['record_count']
            need((status=='unavailable' and n is None) or (status=='committed' and type(n) is int and 0<=n<=100_000))
        need(statuses.setdefault(day,status)==status)
    need(doc==document(doc['scope'],rows))
    need(files=={**render(doc),MANIFEST:jbytes(fingerprint(files,doc['scope']))})
    # Stable container bytes provide reproducible local SHA as well as member integrity.
    need(raw==pack(doc))
    return dict(schema=MANIFEST_SCHEMA,rows=len(rows),sha256=sha(raw),aggregate_only=True)


def phase_time(con,api,stats,day):
    # Reuse the dashboard's exact interval pairing, clock gate and union kernel
    # from this same snapshot, but never allow a point-only non-activity event or
    # a corrected/flagged row to affect an external result.
    rows,clipped=stats.rows_for(con,api,day)
    filtered=[r for r in rows if r['kind'] in ('open','close','gap') and not r['flags'] and not r['state']]
    view=stats.build_day(con,api,day,filtered,clipped)
    observed=stats.duration(api,view['sessions'])
    status='observed' if observed is not None else 'partial' if view['points'] or view['signals'] else 'unknown'
    if view['signals'] and status=='observed':status='partial'
    return dict(day=day,category='activity',observed_foreground_ms=observed,coverage_status=status)


class PackageGate:
    def __init__(self, access):
        self.access=access
        self.control=access.root

    def plan(self):
        self.access.check_control()
        raw=gate.read_private(self.control/PLAN)
        parse_plan(raw)
        return raw

    def base(self,token,raw):
        need(isinstance(token,str) and gate.TOKEN.fullmatch(token))
        first,last,allowed=parse_plan(raw)
        start,store,_=self.access.authorize((token,first,allowed))
        end,final,_=self.access.authorize((token,last,allowed))
        need(start==end and store==final)
        return start,store

    def authorize(self,token,plan_sha,ttl):
        self.access.check_control()
        raw=self.plan()
        need(isinstance(plan_sha,str) and re.fullmatch(r'[0-9a-f]{64}',plan_sha) and sha(raw)==plan_sha)
        base,_=self.base(token,raw)
        now=int(self.access.clock()*1000)
        need(type(ttl) is int and 1<=ttl<=120)
        expiry=min(now+ttl*1000,gate.strict_json(base)['expires_ms'])
        need(expiry>now)
        gate.atomic_policy(self.control/GRANT,dict(schema=GRANT_SCHEMA,purpose=AUDIENCE,enabled=True,
                    plan_sha256=plan_sha,local_grant_sha256=sha(base),expires_ms=expiry))

    def revoke(self):
        self.access.check_control()
        gate.atomic_policy(self.control/GRANT,dict(schema=GRANT_SCHEMA,enabled=False))

    def approved(self,token):
        self.access.check_control()
        receipt=gate.read_private(self.control/GRANT)
        p=gate.strict_json(receipt)
        raw=self.plan()
        need(p.get('schema')==GRANT_SCHEMA and p.get('purpose')==AUDIENCE and p.get('enabled') is True
             and p.get('plan_sha256')==sha(raw) and type(p.get('expires_ms')) is int
             and int(self.access.clock()*1000)<p['expires_ms'])
        base,store=self.base(token,raw)
        need(p['local_grant_sha256']==sha(base))
        return receipt,raw,base,store

    def read(self,raw,store):
        first,last,allowed=parse_plan(raw);scope=gate.strict_json(raw)
        # Normalize operator category order before publishing deterministic formats.
        scope['categories']=sorted(allowed)
        db=store/'LifeLog.sqlite3'
        meta=db.lstat()
        need(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.getuid() and meta.st_nlink==1 and not meta.st_mode&0o077)
        need(not any(os.path.lexists(store/x) for x in ('LifeLog.sqlite3-wal','LifeLog.sqlite3-shm')))
        worker=gate.load_worker('analysis')
        rows=[]
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=1)) as con:
            con.row_factory=sqlite3.Row
            con.execute('PRAGMA query_only=ON')
            con.execute('PRAGMA trusted_schema=OFF')
            con.execute('PRAGMA temp_store=MEMORY')
            need(con.execute('PRAGMA user_version').fetchone()[0]==3)
            need(con.execute('PRAGMA journal_mode').fetchone()[0]=='delete')
            con.execute('BEGIN')
            if time_projection(scope):
                api=gate.load_worker('lifelog')
                stats=gate.load_worker('statistics')
                rows=[phase_time(con,api,stats,d) for d in day_list(first,last)]
                return document(scope,rows)
            hidden={i for i, in con.execute("SELECT id FROM items WHERE flags<>'' LIMIT 100001")}
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ll_review'").fetchone():
                hidden.update(i for i, in con.execute("SELECT id FROM ll_review WHERE state<>'' LIMIT 100001"))
            need(len(hidden)<=100_000)
            for day in day_list(first,last):
                committed=worker.read_pair(store/'Daily',day,con)
                status='committed' if committed else 'unavailable'
                if committed:
                    visible=gate.typed_views().visible(committed[1],hidden)
                    counts=Counter(gate.EVENTS.get(x['kind']) for x in visible.values())
                rows.extend(dict(day=day,category=k,archive_status=status,record_count=counts[k] if committed else None)
                            for k in sorted(allowed))
        return document(scope,rows)

    def audit(self,result):
        self.access.check_control()
        entry=jbytes(dict(at=int(self.access.clock()),operation='external_aggregate_package',result=result))
        with os.fdopen(gate.private_fd(self.control/AUDIT,os.O_WRONLY|os.O_APPEND|os.O_CREAT),'wb',buffering=0) as f:
            need(os.fstat(f.fileno()).st_size+len(entry)<=gate.MAX_AUDIT)
            need(f.write(entry)==len(entry));os.fsync(f.fileno())

    def build(self,token,output):
        self.access.check_control()
        path=Path(output).absolute()
        need(path.suffix=='.zip' and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,119}\.zip',path.name))
        parent=gate.fixed_dir(path.parent)
        parent_meta=parent.stat()
        parent_id=(parent_meta.st_dev,parent_meta.st_ino)
        path=parent/path.name
        roots=(self.access.guard.root,self.control)
        need(all(parent!=p and p not in parent.parents and parent not in p.parents for p in roots))
        need(not os.path.lexists(path))
        # Share the rate and concurrency guard with regular local queries.
        with os.fdopen(gate.private_fd(self.control/'query.lock',os.O_RDWR|os.O_CREAT),'r+b',buffering=0) as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            previous=lock.read(25);now=int(self.access.clock()*1000)
            if previous:need(previous.isdigit() and len(previous)<25 and now-int(previous)>=gate.MIN_GAP_MS)
            lock.seek(0);lock.truncate()
            mark=str(now).encode('ascii');need(lock.write(mark)==len(mark));os.fsync(lock.fileno())
            try:
                grant,plan,local,store=self.approved(token)
                doc=self.read(plan,store)
                raw=pack(doc);proof=verify_bytes(raw)
                # Stage only the aggregate ZIP, never raw vault content into outside storage.
                with tempfile.NamedTemporaryFile(dir=parent,prefix='.aggregate-',delete=False) as f:
                    try:
                        f.write(raw);f.flush();os.fsync(f.fileno())
                        self.audit('staged_for_review')
                        need((grant,plan,local,store)==self.approved(token) and doc==self.read(plan,store))
                        need(grant==gate.read_private(self.control/GRANT) and plan==self.plan()
                             and local==gate.read_private(self.access.policy)
                             and int(self.access.clock()*1000)<gate.strict_json(grant)['expires_ms'])
                        # Link is an atomic no-overwrite publication within the private directory.
                        need(gate.fixed_dir(parent)==parent)
                        fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                        try:
                            loc=os.fstat(fd)
                            need((loc.st_dev,loc.st_ino)==parent_id and loc.st_uid==os.getuid() and not loc.st_mode&0o077)
                            # A lock or session swap during the final SQL read
                            # may leave both policy files unchanged. Bind again.
                            need((grant,plan,local,store)==self.approved(token))
                            os.link(Path(f.name).name,path.name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                            try:os.fsync(fd)
                            except OSError as exc:
                                # Same unsupported-directory-flush behavior as the vault worker.
                                if exc.errno not in (errno.EINVAL,errno.ENOTSUP):raise
                        finally:os.close(fd)
                    finally:
                        with contextlib.suppress(FileNotFoundError):os.unlink(f.name)
                return proof
            except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError,sqlite3.Error,
                    subprocess.SubprocessError,zipfile.BadZipFile):
                with contextlib.suppress(OSError,ValueError):self.audit('denied')
                raise ValueError('analysis package denied') from None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['authorize','revoke','build','verify'])
    p.add_argument('--control')
    p.add_argument('--vault-root')
    p.add_argument('--output')
    p.add_argument('--plan-sha256')
    p.add_argument('--ttl',type=int,default=120)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--synthetic',action='store_true')
    mode.add_argument('--live-app-pid',type=int)
    a=p.parse_args()
    try:
        if a.command=='verify':
            need(a.output is not None)
            out=verify_bytes(gate.read_private(Path(a.output).absolute(),MAX_PACKAGE))
        else:
            need(a.control and a.vault_root and (a.synthetic or a.live_app_pid is not None))
            access=gate.Gate(a.control,gate.VaultGuard(a.vault_root,'synthetic' if a.synthetic else 'live',a.live_app_pid))
            export=PackageGate(access)
            if a.command=='revoke':
                export.revoke();out={'enabled':False}
            else:
                token=sys.stdin.buffer.readline(45)
                need(43<=len(token)<=44)
                token=token.rstrip(b'\n').decode('ascii')
                if a.command=='authorize':
                    export.authorize(token,a.plan_sha256,a.ttl);out={'enabled':True}
                else:
                    need(a.output is not None)
                    out=export.build(token,a.output)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError,sqlite3.Error,
            subprocess.SubprocessError,zipfile.BadZipFile):
        print('{"error":"external_analysis_denied"}')
        return 1
    print(jbytes(out).decode().strip())
    return 0


if __name__=='__main__':
    raise SystemExit(main())
