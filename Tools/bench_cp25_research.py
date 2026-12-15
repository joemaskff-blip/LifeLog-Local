#!/usr/bin/env python3
"""Deterministic scale benchmark: synthetic event metadata only, never a native Mac soak."""
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import resource
import sys
import tempfile
import time
import uuid

STEPS=(7,30,90,365,1096,1826)
LIMIT=24
BASE=dt.date(2020,1,1)
WORKER=Path(__file__).resolve().parents[1]/'Mac'/'WorkerSource'


def load(name,as_name):
    spec=importlib.util.spec_from_file_location(as_name,WORKER/(name+'.py'))
    mod=importlib.util.module_from_spec(spec)
    sys.modules[as_name]=mod
    spec.loader.exec_module(mod)
    return mod


api=load('lifelog','_cp25_scale_lifelog')
stats=load('statistics','_cp25_scale_stats')


def ms(call):
    start=time.perf_counter()
    result=call()
    return result,round(1000*(time.perf_counter()-start),2)


def add(con,n):
    day=BASE+dt.timedelta(days=n)
    start=api.bounds(day.isoformat())[0]
    rows=[]
    for i in range(8):
        t=start+(7*60+i*50)*60_000
        minutes=15+(i+n)%30
        for j,kind in enumerate(('open','close','note')):
            ident=str(uuid.uuid5(uuid.NAMESPACE_OID,f'llcp25:{n}:{i}:{kind}'))
            at=[t,t+minutes*60_000,t+1][j]
            rows.append(dict(id=ident,kind=kind,app=('Xcode','Safari','Books','MT5')[i%4],at=at,
                             body='合成阅读与项目元数据，不是真实资料。'*16 if kind=='note' else ''))
    api.maclog(con,rows)


def run():
    with tempfile.TemporaryDirectory(prefix='lifelog-cp25-synthetic-scale-') as d:
        home=Path(d)
        def request(mode,begin,end,con,**fields):
            return stats.run(con,home,api,dict(mode=mode,**{'from':begin.isoformat()},
                                             through=end.isoformat(),limit=LIMIT,**fields))
        with api.database(home) as con:
            done=0
            for length in STEPS:
                day=BASE+dt.timedelta(days=length-1)
                _,ingest=ms(lambda:[add(con,n) for n in range(done,length)])
                truth,query=ms(lambda:request('dashboard',BASE,day,con))
                report,reporting=ms(lambda:request('report',BASE,day,con,period='custom',compare=False))
                chunk_start=max(BASE,day-dt.timedelta(days=6))
                _,rebuild=ms(lambda:request('refresh',chunk_start,day,con))
                repeat,noop=ms(lambda:request('refresh',chunk_start,day,con))
                assert len(truth['days'])==length and truth['totals']==report['totals']
                assert truth['totals']['observed_intervals']==length*8 and truth['coverage']['days_unknown']==0
                warm,query_warm=ms(lambda:request('dashboard',BASE,day,con))
                assert warm['totals']==truth['totals']
                rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                print(json.dumps(dict(days=length,records=length*24,new_records=(length-done)*24,
                                      append_ms=ingest,query_ms=query,warm_query_ms=query_warm,report_ms=reporting,
                                      seven_day_refresh_ms=rebuild,repeat_refresh_ms=noop,
                                      output_bytes=len(json.dumps(report,ensure_ascii=False).encode()),
                                      sqlite_bytes=(home/'LifeLog.sqlite3').stat().st_size,
                                      peak_mib=round(rss/(1024*1024 if sys.platform=='darwin' else 1024),2),
                                      warm_cached_days=warm['quality']['cache_hits'],
                                      noop_cached_days=repeat['quality']['cache_hits'],
                                      fixture='metadata only; media bytes 0; no model, native GUI or power measurement'),
                                 ensure_ascii=False,sort_keys=True),flush=True)
                done=length


if __name__=='__main__':
    run()
