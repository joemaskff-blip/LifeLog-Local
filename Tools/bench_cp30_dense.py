#!/usr/bin/env python3
"""Dense synthetic offline benchmark. No real recordings or native power claims."""
import argparse
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import random
import resource
import struct
import tempfile
import time
import uuid
import zlib

root=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('_llcp30_base_bench',root/'bench_cp25_research.py')
bench=importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def add(con,n,sessions):
    key=(bench.BASE+dt.timedelta(days=n)).isoformat()
    first=bench.api.bounds(key)[0]+6*3_600_000
    rows=[]
    for j in range(sessions):
        start=first+j*28*60_000
        span=(6+(n+j)%20)*60_000
        for k,diff,body in [('open',0,''),('note',1000,('合成记录，保持原始表述与时间。'*120 if j%12==0 else '合成项目说明。')),('close',span,'')]:
            rows.append(dict(id=str(uuid.uuid5(uuid.NAMESPACE_OID,f'cp30:{key}:{j}:{k}')),
                             kind=k,app=('Xcode','Safari','Books','MT5')[j%4],at=start+diff,body=body))
    bench.api.maclog(con,rows)


def synthetic_png(side,rng):
    def part(name,data):
        return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    pixels=b''.join(b'\x00'+rng.randbytes(side) for _ in range(side))
    return b'\x89PNG\r\n\x1a\n'+part(b'IHDR',struct.pack('>2I5B',side,side,8,0,0,0,0))+part(b'IDAT',zlib.compress(pixels,3))+part(b'IEND',b'')


def media_lab(n):
    with tempfile.TemporaryDirectory(prefix='LifeLog-CP30-Synthetic-Media-') as tmp:
        home=Path(tmp)/'Vault'; inbox=Path(tmp)/'Inbox';inbox.mkdir(mode=0o700)
        rng=random.Random(3050)
        sizes=[64,128,256,512]
        total=0
        for i in range(n):
            p=inbox/f'IMG_{i+3000}.png'; data=synthetic_png(sizes[i%len(sizes)],rng)
            p.write_bytes(data);os.utime(p,(1_770_000_000+i,1_770_000_000+i));total+=len(data)
        with bench.api.database(home) as c:
            def scan():
                added=0
                for _ in range((n+99)//100+4):
                    done=bench.api.ingest(c,home,inbox,limit=100,automatic=True,review_media=False)
                    added+=done['added']
                    if not done['remaining']:return added
                raise RuntimeError('bounded scanner did not drain')
            count, t=bench.ms(scan)
            assert count==n
            out, b=bench.ms(lambda:bench.api.backup(c,home))
            dst=Path(tmp)/'IndependentRestore'
            restored,r=bench.ms(lambda:bench.api.restore(Path(out['output']),dst))
            assert restored['objects']==n and all(p.exists() for p in inbox.iterdir())
            again,u=bench.ms(scan);assert again==0
            print(json.dumps(dict(fixture='synthetic grayscale PNGs, no real OCR, voice or sleep',
                                  media=n,bytes=total,ingest_ms=t,backup_ms=b,restore_ms=r,
                                  unchanged_scan_ms=u,originals_retained=True,restored_objects=n)),flush=True)


def dense(sessions):
    with tempfile.TemporaryDirectory(prefix='LifeLog-CP30-Synthetic-Dense-') as tmp:
        home=Path(tmp)
        with bench.api.database(home) as c:
            done=0
            for n in bench.STEPS:
                _,t=bench.ms(lambda:[add(c,i,sessions) for i in range(done,n)])
                stop=(bench.BASE+dt.timedelta(days=n-1)).isoformat()
                req={'from':bench.BASE.isoformat(),'through':stop,'limit':24}
                q,qt=bench.ms(lambda:bench.stats.run(c,home,bench.api,dict(req,mode='dashboard')))
                r,rt=bench.ms(lambda:bench.stats.run(c,home,bench.api,dict(req,mode='report',period='custom',compare=False)))
                assert q['totals']==r['totals']
                if not q['truncated']:
                    assert q['totals']['events']==n*sessions*3
                print(json.dumps(dict(fixture='synthetic metadata with long notes; no model',days=n,events=n*sessions*3,
                                      ingest_increment_ms=t,query_ms=qt,report_ms=rt,truncated=q['truncated'],
                                      unknown_days=q['coverage']['days_unknown'],rows=q['quality']['rows_examined'],
                                      peak_linux_rss_kib=(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if os.uname().sysname=='Linux' else None),
                                      sqlite_bytes=(home/'LifeLog.sqlite3').stat().st_size)),flush=True)
                done=n


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sessions',type=int,choices=[8,16,24],default=24)
    p.add_argument('--images',type=int,choices=[0,32,64,128],default=64)
    args=p.parse_args()
    dense(args.sessions)
    if args.images:media_lab(args.images)
