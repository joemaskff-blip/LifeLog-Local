#!/usr/bin/env python3
"""Disposable synthetic data benchmark; no installed application or user vault."""
import argparse
import datetime as dt
import json
import platform
from pathlib import Path
import resource
import sys
import tempfile
import time
from types import SimpleNamespace
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Mac"/"WorkerSource"))
import analysis
import lifelog
import memory


def elapsed(func):
    start=time.perf_counter()
    cpu=time.process_time()
    value=func()
    return value,{"ms":round((time.perf_counter()-start)*1000,3),
                  "cpu_ms":round((time.process_time()-cpu)*1000,3)}


def benchmark(days,per_day):
    first=dt.date(2024,1,1)
    target=(first+dt.timedelta(days=days-1)).isoformat()
    settings=SimpleNamespace(day=None,restart=False,reserve_mib=0)
    seek=SimpleNamespace(day=target,item=None,reserve_mib=0,auto=False)
    with tempfile.TemporaryDirectory(prefix="LifeLog-Synthetic-Bench-") as folder:
        home=Path(folder)
        # Deliberately test the keyword-only fallback; never probe configured weights.
        memory.MODEL=home/"intentionally-absent-model"
        with lifelog.database(home) as con:
            def generate():
                return [dict(id=str(uuid.uuid5(uuid.NAMESPACE_DNS,f"lifelog-fixture:{d}:{i}")),
                             kind="note",app="SyntheticBench",
                             at=lifelog.bounds((first+dt.timedelta(days=d)).isoformat())[0]+i*1000,
                             body=f"合成记录星河进度第{d:04d}天第{i:03d}条，查阅开发指南后写下测试备注。")
                        for d in range(days) for i in range(per_day)]
            rows=generate()
            added,imported=elapsed(lambda:lifelog.maclog(con,rows))
            def archive():
                for n in range(days+4):
                    out=analysis.run(con,home,lifelog,settings)
                    if not out["remaining"]:
                        return n+1
                raise RuntimeError("incremental archive did not drain")
            runs,processed=elapsed(archive)
            readd,repeat_import=elapsed(lambda:lifelog.maclog(con,rows))
            _,repeat_archive=elapsed(lambda:analysis.run(con,home,lifelog,settings))
            term=f'“星河进度第{days-1:04d}天第000条”'
            hit,searched=elapsed(lambda:memory.run(con,home,lifelog,seek,{"q":term}))
            day_files=list((home/"Daily").glob("????-??-??.json"))
            verified=sum(bool(analysis.read_day(home/"Daily",f.stem)) for f in day_files)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            if (added,readd,verified,hit["count"])!=(len(rows),0,days,1):
                raise RuntimeError(f"incorrect pipeline result: {added}, {readd}, {verified}, {hit['count']}")
        rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return dict(scale_days=days,records=len(rows),archive_batches=runs,verified_days=verified,
                    duplicate_replay_new_records=readd,query_hits=hit["count"],
                    measurement_scope="synthetic worker; no models, GUI or native collector",
                    kernel=platform.system(),arch=platform.machine(),
                    peak_rss_bytes=rss if platform.system()=="Darwin" else rss*1024,
                    db_bytes=(home/"LifeLog.sqlite3").stat().st_size,
                    archive_bytes=sum(f.stat().st_size for f in (home/"Daily").iterdir() if f.suffix in (".md",".json")),
                    operations=dict(import_=imported,archive=processed,repeat_import=repeat_import,
                                    incremental_idle=repeat_archive,keyword_query=searched))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days",type=int,choices=(7,90,365),required=True)
    parser.add_argument("--events-per-day",type=int,choices=(12,24,48),default=24)
    args=parser.parse_args()
    print(json.dumps(benchmark(args.days,args.events_per_day),ensure_ascii=False,sort_keys=True))
