#!/usr/bin/env python3
"""No real data, no model, no Apple idle/power claims. 105,120 synthetic notes."""
import datetime as dt
import json
from pathlib import Path
import resource
import tempfile
import uuid

from bench_cp25_research import api, load, ms, stats

u=load('understandings','_cp35r1_understandings')
q=load('understanding_queue','_cp35r1_understanding_queue')
FIRST=dt.date(2024,1,1)
DENSITY=288


def add(c,old,new):
    for d in range(old,new):
        day=FIRST+dt.timedelta(days=d)
        at=api.bounds(day.isoformat())[0]+60_000
        rows=[]
        for n in range(DENSITY):
            rows.append(dict(id=str(uuid.uuid5(uuid.NAMESPACE_OID,f'cp35r1:{day}:{n}')),at=at+n*10_000,kind='note',
                             body='项目：完全合成\n我不打算发布，除非通过独立核对。'))
        api.maclog(c,rows)


def run():
    with tempfile.TemporaryDirectory(prefix='LifeLog-CP35R1-Synthetic-') as tmp:
        home=Path(tmp)
        old=0
        for days in (30,90,365):
            through=str(FIRST+dt.timedelta(days=days-1))
            with api.database(home) as c:
                _,ingest=ms(lambda:add(c,old,days))
                dash,query=ms(lambda:stats.run(c,home,api,dict(mode='dashboard',**{'from':str(FIRST),'through':through},limit=0)))
                assert dash['totals']['events']==days*DENSITY
                before=c.execute(f"SELECT count(*) FROM {q.TABLE}").fetchone()[0] if u.exists(c,q.TABLE) else 0
            times=[];processed=0
            for _ in range(32):
                with api.database(home) as c:
                    r,t=ms(lambda:u.refresh(c,home,api,stats,dict(mode='knowledge_refresh',limit=16)))
                    times.append(t);processed+=r['scanned']
            with api.database(home) as c:
                assert c.execute("SELECT count(*) FROM items").fetchone()[0]==days*DENSITY
                heads=c.execute("SELECT count(*) FROM ll_understanding_heads_v1").fetchone()[0]
                pending=c.execute(f"SELECT count(*) FROM {q.TABLE}").fetchone()[0]
            assert processed==512
            print(json.dumps(dict(days=days,synthetic_records=days*DENSITY,ingest_ms=ingest,dashboard_ms=query,
                                  pending_before_ticks=before,pending_after_ticks=pending,ticks_with_restart=len(times),
                                  jobs_processed=processed,total_worker_ms=round(sum(times),2),max_tick_ms=max(times),
                                  versioned_heads=heads,sqlite_bytes=(home/'LifeLog.sqlite3').stat().st_size,
                                  linux_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),sort_keys=True),flush=True)
            old=days


if __name__=='__main__':run()
