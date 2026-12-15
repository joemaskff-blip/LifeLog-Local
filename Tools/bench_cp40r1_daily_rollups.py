"""Same million-row CP40 fixture and same stats CLI before/after on Linux."""
import argparse, datetime as dt, hashlib, importlib.util, json, resource, sqlite3, time
from pathlib import Path
import tempfile

import bench_cp40_production as b

def dump(**x):
    print(json.dumps(x,ensure_ascii=False),flush=True)

def dispatch(home):
    # Production dispatch with an isolated synthetic DB handle. No simulated
    # vault authorization is represented as Apple encrypted-vault acceptance.
    with b.api.database(home) as c:
        return b.api.statistics_value(c,b.api.research_worker('statistics'),home,b.api,None,{'mode':'stats_tick'})

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument('--baseline',required=True,type=Path)
    pa.add_argument('--workspace',required=True,type=Path)
    pa.add_argument('--count',type=int,default=1_000_000)
    a=pa.parse_args()
    baseline=a.baseline.resolve()/'Mac'/'WorkerSource'/'lifelog.py'
    proposed=b.WORKER
    with tempfile.TemporaryDirectory(prefix='cp40r1-rollup-bench-',dir=a.workspace) as tmp:
        home=Path(tmp)
        days=1826
        profile,tail,load_ms=b.add_rows(home,days,a.count)
        db=home/'LifeLog.sqlite3'
        start_bytes=db.stat().st_size
        dump(phase='seed',days=days,rows=a.count,profile=profile,bytes=start_bytes,load_ms=load_ms,
             media_bytes=0,baseline_sha256=hashlib.sha256(baseline.read_bytes()).hexdigest())
        before={}
        for label,worker in [('baseline',baseline),('cold',proposed),('warm',proposed)]:
            if label=='warm':
                slices=loaded=0
                t=time.perf_counter();ticks=[]
                while True:
                    state=dispatch(home)
                    ticks.append(state['stat_rows'])
                    if not state['stat_pending']:break
                    if len(ticks)>300:raise ValueError('unexpected history backfill stall')
                dump(phase='backfill',ms=round((time.perf_counter()-t)*1000,3),ticks=len(ticks),
                     max_rows_single_tick=max(ticks),rows_read_total=sum(ticks),db_growth=db.stat().st_size-start_bytes,
                     build_process_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            b.WORKER=worker
            for n in (30,90,365,days):
                first=b.BASE+(days-n)*b.DAY;last=b.BASE+(days-1)*b.DAY
                for m in ('dashboard','report'):
                    q=dict(mode=m,**{'from':str(first)},through=str(last),limit=24)
                    q.update(distribution=True) if m=='dashboard' else q.update(period='custom',compare=False)
                    out,probe=b.query(home,q)
                    data={k:v for k,v in out.items() if k not in ('quality','_privacy','_content')}
                    if label=='baseline':before[n,m]=data
                    if n<days:assert data==before[n,m],(label,n,m)
                    if label=='warm':
                        assert out['coverage']['days_unknown']==0
                        # Independent arithmetic oracle for this overlapping
                        # fixture: two 48s spans offset by 8s form 56s.
                        base,rem=divmod(a.count,days)
                        counts=[(density-max(4,density//12))//2 for i in range(days-n,days)
                                for density in (base+(i<rem),)]
                        assert out['totals']['observed_intervals']==sum(counts)
                        assert out['totals']['observed_ms']==sum((p//2)*56_000+(p%2)*48_000 for p in counts)
                    dump(phase=label,days=n,mode=m,**probe,metrics=b.metrics(out),rows_examined=out['quality']['rows_examined'],
                         cache_hits=out['quality']['cache_hits'])
        q=dict(mode='dashboard',**{'from':str(last)},through=str(last),limit=24,distribution=True)
        original,_=b.query(home,q)
        with sqlite3.connect(db) as c:
            for rid in tail:c.execute("UPDATE items SET flags='待审核' WHERE id=?",(rid,))
        hidden,cost=b.query(home,q)
        assert all(rid not in str(hidden) for rid in tail)
        assert hidden['totals']['observed_intervals']==original['totals']['observed_intervals']-1
        t=time.perf_counter();new=dispatch(home);ms=round((time.perf_counter()-t)*1000,3)
        repaired,_=b.query(home,q)
        assert all(repaired[k]==hidden[k] for k in ('days','totals','evidence','distribution'))
        dump(phase='invalidated_last_day',**cost,repair_ms=ms,repair_tick=new,cache_hits=repaired['quality']['cache_hits'])

if __name__=='__main__':
    main()
