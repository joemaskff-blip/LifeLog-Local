"""Pinned real CPU BGE on a manually authored Chinese fixture (Linux only).

python3 -B Mac/bench_cp27_bge.py --model-dir /isolated/bge --split held-out
No user vault, network sockets, or model download are used here.
"""
import argparse
import hashlib
import json
import resource
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from cp17_offline_linux import block_network

HELD_SHA = '60b6cb05fd7ac886bc92e1911a19f3e99e26087c1e7ef4f94b6d491b1c323bb7'
BASE = '7b4f462fefe070b205d45d4c174bd5b0292d7f8f'


def run(args):
    import bench_cp11 as b
    import bench_cp17 as c17
    fixture_dir = Path(__file__).resolve().parent/'fixtures'
    dataset_path = fixture_dir/('cp27_held_cn.json' if args.split == 'held-out' else 'cp27_dev_cn.json')
    raw = dataset_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if args.split == 'held-out' and digest != HELD_SHA:
        raise ValueError('sealed held-out fixture hash mismatch')
    dataset = json.loads(raw)
    records, cases, day = dataset['records'], dataset['cases'], dataset['clock_day']
    keys = {r[0] for r in records}
    if len(keys) != len(records) or len({r[1] for r in cases}) != len(cases) or any(
            set(r[2])-keys for r in cases):
        raise ValueError('missing, duplicate or invalid labels')
    uid = lambda name: b.uid('cp27/'+args.split, name)
    q = [dict(category=cat, query=text, relevant=[uid(n) for n in names]) for cat,text,names in cases]
    api,memory = b.api,b.memory
    clock = api.bounds(day)[0] + 21*3600000
    with tempfile.TemporaryDirectory(prefix='lifelog-cp27-bge-') as tmp:
        root = Path(tmp)
        b.attach(args.model_dir.resolve(),root)
        home = root/'synthetic-vault'
        source = {}
        with (patch.object(memory,'MODEL',root),patch.object(api,'now',return_value=clock),
              patch.object(b.base,'CLOCK',clock),api.database(home) as c):
            b.base.atlas.daily.schema(c)
            for name,kind,device,when,hour,body in records:
                ident=uid(name)
                media=kind in ('image','voice')
                api.maclog(c,[dict(id=ident,at=api.bounds(when)[0]+hour*3600000,
                                  kind='note' if media else kind,app='fixture.invalid' if kind=='article' else '',
                                  body='' if media else body)])
                blob=None
                if media:
                    blob=('SYNTHETIC '+name).encode()
                    sha=hashlib.sha256(blob).hexdigest()
                    ext='.png' if kind=='image' else '.m4a'
                    loc=api.raw_path(home,sha,ext);loc.parent.mkdir(parents=True,exist_ok=True);loc.write_bytes(blob)
                    with c:
                        c.execute('update items set kind=?,device=?,digest=?,ext=? where id=?',(kind,device,sha,ext,ident))
                        c.execute("insert into local_media values(?,?,'done',?,1,0)",(sha,kind,json.dumps({'text':body},ensure_ascii=False)))
                source[ident]=dict(text=body,device=device,blob=blob,day=when)
            native = memory.embed
            vecs,counts = c17.prepare(c,home,day,clock,q)
            def cached(texts):
                missing=list(dict.fromkeys(t for t in texts if t not in vecs))
                if missing:
                    vecs.update(zip(missing,native(missing),strict=True))
                return [vecs[t] for t in texts]
            with patch.object(memory,'embed',side_effect=cached):
                if args.baseline_only:
                    current = b.run_cases(c,home,source,q,.44,True,.42)
                    result=dict(exact_baseline=current)
                else:
                    with patch.object(memory,'RELEVANCE_POLICY',False):
                        baseline=b.run_cases(c,home,source,q,.44,True,.42)
                    current=b.run_cases(c,home,source,q,.44,True,.42)
                    result=dict(exact_baseline=baseline,candidate=current)
            production=b.run_cases(c,home,source,q[:5],.44,True,.42)['overall']
    return dict(platform='Linux x86_64 CPU',split=args.split,fixture_sha256=digest,label_count=len(q),
                model_revision=b.cpu.REVISION, base_commit=BASE, counts=counts,
                warm_index_real_helper_sample=production,
                peak_child_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,**result)


if __name__=='__main__':
    block_network()
    import bench140_bge_linux
    sys.addaudithook(bench140_bge_linux.forbid_network)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--model-dir',type=Path,required=True)
    cli.add_argument('--split',choices=('development','held-out'),required=True)
    cli.add_argument('--baseline-only',action='store_true',help='run on unmodified baseline source')
    print(json.dumps(run(cli.parse_args()),ensure_ascii=False,indent=2))
