"""Real pinned BGE, original frozen metrics, separately authored challenge.
Do not compare to a baseline built by disabling unrelated feature flags.
Run this identical evaluator against each source tree using --tree.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import tempfile
import time
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
CP27='60b6cb05fd7ac886bc92e1911a19f3e99e26087c1e7ef4f94b6d491b1c323bb7'
CP40='58f3ab40806aab76b260bd3e8d4736523e2a6fe315b62fd6b9aadaed40a87bd0'


def run(args):
    # Import the real worker and original fixture metric functions exclusively
    # from the source tree under test, not the release target by accident.
    sys.path.insert(0,str(args.tree.resolve()/'Mac'))
    from cp17_offline_linux import block_network
    import bench140_bge_linux as cpu
    mac=sys.platform=='darwin'
    if not mac:block_network()
    sys.addaudithook(cpu.forbid_network)
    import bench_cp11 as b
    import bench_cp17 as s17
    if not mac:cpu.runtime()
    api,memory=b.api,b.memory
    if args.suite in ('cp17','dev'):
        held=args.suite=='cp17'
        day,old,projects,missing=(('2026-11-19','2026-11-17',s17.HELD,s17.HELD_MISSING) if held
                                 else ('2026-06-16','2026-06-14',s17.DEV,s17.DEV_MISSING))
        cases=s17.make_labels(projects,day,old,missing)
        dev=s17.make_labels(s17.DEV,'2026-06-16','2026-06-14',s17.DEV_MISSING)
        held=s17.make_labels(s17.HELD,'2026-11-19','2026-11-17',s17.HELD_MISSING)
        fixture_sha=hashlib.sha256(json.dumps(dev+held,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        def corpus(c,home):return s17.make_corpus(c,home,projects,day,old)
    else:
        path=HERE/'fixtures'/('cp27_held_cn.json' if args.suite=='cp27' else 'cp40r1_independent_cn.json')
        raw=path.read_bytes();fixture_sha=hashlib.sha256(raw).hexdigest()
        if fixture_sha!=(CP27 if args.suite=='cp27' else CP40):raise ValueError('sealed fixture hash mismatch')
        data=json.loads(raw);day=data['clock_day']
        ident=lambda name:b.uid('cp27/held-out' if args.suite=='cp27' else 'cp40r1/independent',name)
        cases=[dict(category=cat,query=text,relevant=[ident(n) for n in ns]) for cat,text,ns in data['cases']]
        assert len({r['query'] for r in cases})==len(cases)
        assert {x for r in cases for x in r['relevant']}<={ident(x[0]) for x in data['records']}
        def corpus(c,home):
            materials={}
            b.base.atlas.daily.schema(c)
            for name,kind,device,date,hour,body in data['records']:
                rid=ident(name);media=kind in ('image','voice')
                api.maclog(c,[dict(id=rid,at=api.bounds(date)[0]+hour*3_600_000,kind='note' if media else kind,
                    app='fixture.invalid' if kind=='article' else '',body='' if media else body)])
                blob=None
                if media:
                    blob=('SYNTHETIC '+name).encode()
                    sha=hashlib.sha256(blob).hexdigest()
                    ext='.png' if kind=='image' else '.m4a'
                    p=api.raw_path(home,sha,ext);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(blob)
                    with c:
                        c.execute('UPDATE items SET kind=?,device=?,digest=?,ext=? WHERE id=?',(kind,device,sha,ext,rid))
                        c.execute("INSERT INTO local_media VALUES(?,?,'done',?,1,0)",(sha,kind,json.dumps({'text':body},ensure_ascii=False)))
                materials[rid]=dict(text=body,device=device,blob=blob,day=date)
            return materials

    clock=api.bounds(day)[0]+21*3_600_000
    with tempfile.TemporaryDirectory(prefix='lifelog-cp40r1-real-bge-') as p:
        root=Path(p)
        if mac:
            for name,expected in cpu.HASHES.items():
                if cpu.sha(args.model_dir/name)!=expected:raise ValueError(name)
            target=args.model_dir.resolve()
        else:
            b.attach(args.model_dir.resolve(),root)
            target=root
        home=root/'isolated-synthetic'
        with (patch.object(memory,'MODEL',target),patch.object(api,'now',return_value=clock),
              patch.object(b.base,'CLOCK',clock),api.database(home) as c):
            materials=corpus(c,home)
            # Generate the real vectors once, in bounded Linux helper calls.
            # Identical float32 and normalized pooling across runs; the cached
            # scoring time is distinct from actual per-query helper latency.
            native=memory.embed
            warm={}
            start=time.perf_counter()
            def cached(texts):
                miss=list(dict.fromkeys(x for x in texts if x not in warm))
                for lo in range(0,len(miss),32):
                    batch=miss[lo:lo+32]
                    warm.update(zip(batch,native(batch),strict=True))
                return [warm[x] for x in texts]
            with patch.object(memory,'embed',side_effect=cached):
                v,counts=s17.prepare(c,home,day,clock,cases)
                result=b.run_cases(c,home,materials,cases,.44,True,.42)
            elapsed=(time.perf_counter()-start)*1000
            # Always the same cases, no hard case dropped from quality metrics.
            sample=[x for x in cases if not x['query'].startswith('“')][:5]
            e2e=b.run_cases(c,home,materials,sample,.44,True,.42)['overall']
    return dict(suite=args.suite,version=b.cpu.REVISION,fixture_sha256=fixture_sha,
                source_sha256=hashlib.sha256(Path(memory.__file__).read_bytes()).hexdigest(),
                platform='macOS native Embed' if mac else 'x86_64 Linux seccomp CPU only; macOS native helper not measured',
                model_sha256=cpu.HASHES,elapsed_ms=round(elapsed,2),corpus=counts,vectors=len(warm),
                helper_peak_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss//(1024 if mac else 1),
                e2e_sample=e2e,**result)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--tree',type=Path,required=True)
    p.add_argument('--model-dir',type=Path,required=True)
    p.add_argument('--suite',choices=('dev','cp17','cp27','independent'),required=True)
    print(json.dumps(run(p.parse_args()),ensure_ascii=False,indent=2))
