#!/usr/bin/env python3
"""Offline synthetic report scale. Not a power, thermal or Mac idle measurement."""
import argparse
import datetime as dt
import json
import resource
from pathlib import Path
import tempfile
import uuid

from bench_cp25_research import api, load, ms, stats

p=load('period_reports','_cp30r1_period_reports')


def load_year(con, density):
    first=dt.date(2025,1,1)
    for d in range(365):
        date=first+dt.timedelta(days=d)
        base=api.bounds(date.isoformat())[0]+6*3_600_000
        events=[]
        for n in range(density):
            time=base+n*120_000
            for kind,offset in (('open',0),('close',60_000)):
                ref=str(uuid.uuid5(uuid.NAMESPACE_OID,f'cp30r1:{date}:{n}:{kind}'))
                events.append(dict(id=ref,kind=kind,app='Pages',at=time+offset))
        api.maclog(con,events)


def run(density):
    with tempfile.TemporaryDirectory(prefix='LifeLog-CP30-R1-reports-') as name:
        home=Path(name)
        with api.database(home) as con:
            _,seed=ms(lambda:load_year(con,density))
            for period,n in (('quarter',90),('year',365)):
                result,elapsed=ms(lambda:p.publish(con,stats,api,dict(mode='publish',period=period,anchor='2025-01-01')))
                ident=result['report_id']
                out=p.read_report(con,stats,dict(mode='report_read',report_id=ident))
                raw=con.execute('SELECT length(CAST(payload AS BLOB)) FROM ll_period_reports_v2 WHERE report_id=?',(ident,)).fetchone()[0]
                assert out['report']['totals']['observed_ms']==n*density*60_000
                status='partial' if n*density*4>p.MAX_REFS else 'complete'
                assert out['proof']['status']==status
                assert out['proof']['items']<=p.MAX_REFS and raw<=p.MAX_BODY
                refs=p.proof_page(con,stats,dict(mode='report_proof',report_id=ident,limit=200))
                assert refs['index_status']==status and refs['has_more']
                assert con.execute('SELECT count(*) FROM items').fetchone()[0]==365*density*2
                print(json.dumps(dict(period=period,density_per_day=density,source_events=365*density*2,seed_ms=seed,
                    report_ms=elapsed,proof=out['proof'],body_bytes=raw,
                    process_peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),sort_keys=True),flush=True)
            with p.transaction(con,True):
                p.prepare(con)
                p.seed(con,api.bounds('2026-01-01')[0],stats)
                p.queue_dirty(con,stats,api.bounds('2026-01-01')[0])
            counts=p.counts(con)
            assert 0<counts['pending']<=p.MAX_SEED*len(p.PERIODS)
            print(json.dumps(dict(backfill_first_tick_seed_cap=p.MAX_SEED,queue_counts=counts)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--density',type=int,choices=(8,24,64),required=True)
    run(parser.parse_args().density)
