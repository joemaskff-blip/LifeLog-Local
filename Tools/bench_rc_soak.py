#!/usr/bin/env python3
"""Small bounded Linux worker soak using synthetic PNG bytes; not a power test."""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import struct
import sys
import tempfile
import time
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Mac"/"WorkerSource"))
import analysis
import lifelog


def png(i):
    def chunk(tag,body):
        return struct.pack(">I",len(body))+tag+body+struct.pack(">I",zlib.crc32(tag+body))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(b"\0"+i.to_bytes(3,"big")))+chunk(b"IEND",b""))


def resident():
    try:
        return int(Path("/proc/self/statm").read_text().split()[1])*resource.getpagesize()
    except (OSError,IndexError,ValueError):
        return None


def measured(fn):
    t=time.monotonic(); cpu=time.process_time()
    value=fn()
    return value,dict(wall_ms=round((time.monotonic()-t)*1000,3),
                      cpu_ms=round((time.process_time()-cpu)*1000,3))


def soak(count, cycles):
    with tempfile.TemporaryDirectory(prefix="LifeLog-Media-Lab-") as d:
        root=Path(d);home=root/"vault";inbox=root/"inbox";inbox.mkdir()
        point=lifelog.bounds("2026-01-02")[0]/1000
        for i in range(count):
            p=inbox/f"IMG_{i:06}.png";p.write_bytes(png(i))
            os.utime(p,(point+i,point+i))
        opts=argparse.Namespace(day=None,restart=False,reserve_mib=0)
        calls=0
        def adapter(*_):
            nonlocal calls
            calls+=1
            return dict(text="合成识别文本：仅测试索引，不代表系统 OCR")
        def scan(con):
            new=0
            for _ in range(count//100+6):
                batch=lifelog.ingest(con,home,inbox,limit=100,automatic=True,review_media=False)
                new+=batch["added"]
                if not batch["remaining"]:
                    return new
            raise RuntimeError("media intake failed to drain")
        with lifelog.database(home) as con:
            added,ingest=measured(lambda:scan(con))
            analysis.schema(con)
            def extract():
                for _ in range(count+1):
                    analysis.extract(con,home,lifelog,adapter)
            _,index=measured(extract)
            analysis.run(con,home,lifelog,opts,adapter)
            times=[];rss=[]
            db_initial=(home/"LifeLog.sqlite3").stat().st_size
            cpu0=time.process_time()
            for _ in range(cycles):
                t=time.monotonic()
                if scan(con)!=0:
                    raise RuntimeError("unexpected duplicate audio/image event")
                out=analysis.run(con,home,lifelog,opts,adapter)
                if out["pending"] or out["remaining"]:
                    raise RuntimeError("unexpected analysis work in stable soak")
                times.append((time.monotonic()-t)*1000)
                value=resident()
                if value is not None:rss.append(value)
            idle_cpu_ms=round((time.process_time()-cpu0)*1000,3)
            expected=con.execute("SELECT count(*) FROM local_media WHERE state='done'").fetchone()[0]
            if (added,calls,expected)!=(count,count,count):
                raise RuntimeError("synthetic count mismatch")
            final_bytes=(home/"LifeLog.sqlite3").stat().st_size
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        warm=len(rss)//4
        return dict(media=count,cycles=cycles,fixture_engine=True,kernel=platform.system(),
                    ingest=ingest,index=index,idle_median_ms=round(statistics.median(times),3),
                    idle_p95_ms=round(sorted(times)[min(len(times)-1,(len(times)*95)//100)],3),
                    idle_cpu_ms=idle_cpu_ms,db_growth_idle_bytes=final_bytes-db_initial,
                    peak_rss_bytes=peak if sys.platform=="darwin" else peak*1024,
                    rss_observations=len(rss),steady_rss_min=min(rss[warm:]) if rss else None,
                    steady_rss_max=max(rss[warm:]) if rss else None,
                    duplicate_new_records=0,additional_engine_calls=0)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--media",type=int,choices=(256,1024,2048),default=1024)
    p.add_argument("--cycles",type=int,choices=(32,128,512),default=128)
    a=p.parse_args()
    print(json.dumps(soak(a.media,a.cycles),sort_keys=True))
