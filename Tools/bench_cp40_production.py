#!/usr/bin/env python3
"""Synthetic database scale, real read-only production worker calls; no model."""
import argparse
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
WORKER=ROOT/'Mac'/'WorkerSource'/'lifelog.py'
LOAD=importlib.util.spec_from_file_location('_lifelog_cp40_fixture',WORKER)
api=importlib.util.module_from_spec(LOAD)
LOAD.loader.exec_module(api)
DAY=dt.timedelta(days=1)
BASE=dt.date(2021,1,1)
M=60_000
APPS=('ChatGPT','Safari','Xcode','Books','Notes','Claude','MT5','Music')
INSERT="""INSERT INTO items (id,device,kind,app,at,first_seen,precision,origin,
          body,flags,source,original_time) VALUES (?,?,?,?,?,?,'ms','Mac 日志',?,?,?,'')"""
# Production worker's normal stdout is returned unchanged. A wrapping process
# probes its peak RSS; this does not change workers, inference or the clock.
SHELL="""import json,resource,runpy,sys
path=sys.argv[1]
sys.argv=sys.argv[1:]
try:
    runpy.run_path(path,run_name='__main__')
finally:
    print('__CP40_RSS__ '+str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),file=sys.stderr)
"""


def add_rows(home,days,count):
    profile={'pairs':0,'notes':0,'images_metadata':0,'voice_metadata':0,'gaps':0}
    base,rem=divmod(count,days)
    if base<12:raise ValueError('fixture density must leave room for multiple source types')
    index=0
    buf=[]
    integrity_tail=[]
    t=time.perf_counter()
    with api.database(home) as c:
        def add(device,kind,app,at,body='',flags=''):
            nonlocal index
            index+=1
            rid=str(uuid.UUID(int=index))
            buf.append((rid,device,kind,app,at,at,body,flags,'synthetic/'+rid))
            if index%4096==0:
                c.executemany(INSERT,buf);buf.clear()
            return rid
        for i in range(days):
            local=BASE+i*DAY
            start=api.bounds(local.isoformat())[0]
            n=base+(i<rem)
            facts=max(4,n//12)
            pairs=(n-facts)//2
            slots=(pairs+1)//2
            for j in range(pairs):
                slot=j//2; right=j%2
                # Intervals from different devices overlap intentionally.
                at=start+6*60*M+slot*(12*60*M)//slots+right*8_000
                name=APPS[(slot+i)%len(APPS)]
                device='iPhone' if right else 'Mac'
                a=add(device,'open',name,at)
                b=add(device,'close',name,at+48_000)
                if i==days-1 and not right:
                    integrity_tail=[a,b]
                profile['pairs']+=1
            for j in range(n-2*pairs):
                at=start+19*60*M+j*21_000
                ty=('note','image','voice','gap')[j%4]
                key={'note':'notes','image':'images_metadata','voice':'voice_metadata','gap':'gaps'}[ty]
                profile[key]+=1
                add('Mac',ty,'',at,f'合成样本 {i}/{j}，没有真实记录或媒体文件。' if ty=='note' else '')
        if buf:c.executemany(INSERT,buf)
    assert index==count
    return profile,integrity_tail,round((time.perf_counter()-t)*1000,3)


def query(home,payload):
    t=time.perf_counter()
    proc=subprocess.run([sys.executable,'-IB','-c',SHELL,str(WORKER),'statistics','--home',str(home)],
                        stdin=subprocess.DEVNULL if payload is None else None,
                        input=None if payload is None else json.dumps(payload).encode(),
                        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180)
    ms=round((time.perf_counter()-t)*1000,3)
    if proc.returncode:raise RuntimeError(proc.stderr.decode()[-1400:])
    result=json.loads(proc.stdout)
    v=next(l for l in proc.stderr.decode().splitlines() if l.startswith('__CP40_RSS__ '))
    peak=int(v.split()[-1])/(1024**2 if sys.platform=='darwin' else 1024)
    return result,dict(ms=ms,peak_mib=round(peak,3),payload_bytes=len(proc.stdout))


def metrics(out):
    return dict(coverage=out['coverage'],observed_ms=out['totals']['observed_ms'],
                observed_intervals=out['totals']['observed_intervals'],day_slots=len(out['days']),
                truncated=out['truncated'],evidence_rows=len(out['evidence']),
                evidence_truncated=out.get('evidence_truncated'),has_report='report' in out)


def run(workspace,days,count):
    with tempfile.TemporaryDirectory(prefix='cp40-synthetic-db-',dir=workspace) as tmp:
        home=Path(tmp)
        start,tail,load_ms=add_rows(home,days,count)
        last=BASE+(days-1)*DAY
        base_result={'synthetic_rows':count,'civil_days':days,'fixture':start,
            'media_bytes':0,'sqlite_bytes':(home/'LifeLog.sqlite3').stat().st_size,
            'load_ms':load_ms,'load_scope':'bulk SQLite fixture; not product import throughput',
            'worker_scope':'actual read-only statistics CLI; no OCR, ASR, inference, Mac or soak claim',
            'runtime':sys.platform,'arch':os.uname().machine}
        print(json.dumps(base_result,ensure_ascii=False),flush=True)
        for n in sorted(set(m for m in (30,90,365,days) if m<=days)):
            first=last-(n-1)*DAY
            req={'from':first.isoformat(),'through':last.isoformat(),'limit':24}
            seen,a=query(home,dict(req,mode='dashboard'))
            summary,b=query(home,dict(req,mode='report',period='custom',compare=False))
            assert len(seen['days'])==n and seen['totals']==summary['totals']
            assert len(seen['evidence'])<=24
            print(json.dumps({'fixture_rows':count,'query_days':n,'dashboard':a,'report':b,
                              'metrics':metrics(seen)},ensure_ascii=False),flush=True)
        q={'from':last.isoformat(),'through':last.isoformat(),'mode':'dashboard','limit':24}
        before,_=query(home,q)
        db=home/'LifeLog.sqlite3'
        with sqlite3.connect(db) as c:
            for rid in tail:
                assert c.execute('UPDATE items SET flags=? WHERE id=?',('待审核',rid)).rowcount==1
        after,delta=query(home,q)
        assert all(not set(row.get('refs',[])).intersection(tail) for row in after['evidence'])
        assert after['totals']['observed_intervals']==before['totals']['observed_intervals']-1
        assert after['totals']['observed_ms']<=before['totals']['observed_ms']
        print(json.dumps({'fixture_rows':count,'visibility_correction':delta,
                          'lost_interval_confirmed':True,'content_in_open_query':False},ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--workspace',type=Path,required=True,help='existing isolated workspace; never an installed vault')
    p.add_argument('--size',choices=('100k','1m','both'),default='both')
    a=p.parse_args()
    if a.size in ('100k','both'):run(a.workspace,365,100_000)
    if a.size in ('1m','both'):run(a.workspace,1826,1_000_000)
